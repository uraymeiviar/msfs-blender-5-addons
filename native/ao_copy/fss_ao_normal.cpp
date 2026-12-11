// fss_ao_normal: the Normal layer's image work (see fss_ao_copy.h, interface version 16; bake panel journal, hand-off
// 6, decisions 42, 43 and 61). The add-on's Python plans, reads Blender's data (UVs, corner normals, MikkTSpace
// tangents) and keeps the records; every per-texel step is here:
// - the master's file: object-space normals as float32 RGB in a lossless JPEG XL (libjxl, loaded from the add-on's
//   lib/jxl folder as fss_ao_open.cpp loads it), written and read whole;
// - To Master: each texel of the master's map takes its face's normal at the texel's centre (the face's barycentric
//   weights, clamped onto the face outside it): the corner normals interpolated (Mesh), or a normal map read
//   bilinearly with Repeat through the face's UVs and turned into object space with the face's tangent frame (tangent
//   space, DirectX: green down, as Cycles' Normal Map node turns it: sign x cross(N, T) the bitangent) or as it is
//   (object space); the texels a Cycles bake gave (Material) grown into the rest of the map's texels;
// - From Master: the texels of a texture set's target owned by its objects' triangles (the last covering a texel's
//   centre; the padding grown from them), each reading its master bilinearly at the texel's point on its face, turned
//   into the target UV map's tangent space (the inverse of the tangent frame, as Blender's tangent-space bake) or kept
//   in object space, encoded 0.5 + 0.5 n (DirectX: green 0.5 - 0.5 n.y) and quantized to the target's depth.
// Threads split rows; each texel's value is computed by one thread from data no other thread writes, so the results do
// not depend on the thread count.

#include "fss_ao_copy.h"

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <mutex>
#include <new>
#include <string>
#include <thread>
#include <vector>

namespace {

const int64_t ROWS_PER_JOB = 8;

// Runs body(begin, end) over jobs of `per` items of n on up to `threads` threads; returns an error code.
template <class Body>
int32_t parallel_jobs(int64_t n, int64_t per, int64_t threads, Body body) {
    if (n <= 0) return FSS_AO_COPY_OK;
    const int64_t jobs = (n + per - 1) / per;
    const int64_t nt = std::max<int64_t>(1, std::min<int64_t>(threads, jobs));
    std::atomic<int64_t> next(0);
    std::atomic<int32_t> err(FSS_AO_COPY_OK);
    auto work = [&]() {
        try {
            for (;;) {
                int64_t j = next.fetch_add(1);
                if (j >= jobs || err.load() != FSS_AO_COPY_OK) break;
                body(j * per, std::min(n, (j + 1) * per));
            }
        } catch (const std::bad_alloc &) {
            err.store(FSS_AO_COPY_E_MEMORY);
        } catch (...) {
            err.store(FSS_AO_COPY_E_INTERNAL);
        }
    };
    if (nt == 1) {
        work();
        return err.load();
    }
    std::vector<std::thread> pool;
    try {
        pool.reserve((size_t)nt - 1);
        for (int64_t i = 1; i < nt; i++) pool.emplace_back(work);
    } catch (...) {
        err.store(FSS_AO_COPY_E_INTERNAL);
    }
    work();
    for (auto &th : pool) th.join();
    return err.load();
}

struct V3 {
    double x, y, z;
};
inline V3 v3(const double *p) { return V3{p[0], p[1], p[2]}; }
inline V3 operator+(V3 a, V3 b) { return V3{a.x + b.x, a.y + b.y, a.z + b.z}; }
inline V3 operator*(double s, V3 a) { return V3{s * a.x, s * a.y, s * a.z}; }
inline double dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline V3 cross(V3 a, V3 b) { return V3{a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline bool normalize(V3 &a) {
    const double l = std::sqrt(dot(a, a));
    if (!(l > 1e-30)) return false;
    a = (1.0 / l) * a;
    return true;
}

// The corner values (3 x D at c) interpolated with the weights w
inline V3 interp3(const double *c, const double w[3]) {
    return V3{w[0] * c[0] + w[1] * c[3] + w[2] * c[6], w[0] * c[1] + w[1] * c[4] + w[2] * c[7],
              w[0] * c[2] + w[1] * c[5] + w[2] * c[8]};
}

// Barycentric weights of (px, py) in the 2D triangle t (3 x 2); false for a triangle without area
inline bool barycentric(double px, double py, const double *t, double w[3]) {
    const double ax = t[0], ay = t[1];
    const double v0x = t[2] - ax, v0y = t[3] - ay, v1x = t[4] - ax, v1y = t[5] - ay;
    const double d = v0x * v1y - v0y * v1x;
    if (!(std::fabs(d) > 1e-300)) return false;
    const double wx = px - ax, wy = py - ay;
    const double l1 = (wx * v1y - wy * v1x) / d;
    const double l2 = (v0x * wy - v0y * wx) / d;
    w[0] = 1.0 - l1 - l2;
    w[1] = l1;
    w[2] = l2;
    return true;
}

// The weights of the point of the 2D triangle t nearest (px, py): the point's own inside, else the nearest point of
// its nearest edge
inline bool clamped_barycentric(double px, double py, const double *t, double w[3]) {
    if (!barycentric(px, py, t, w)) return false;
    if (w[0] >= 0.0 && w[1] >= 0.0 && w[2] >= 0.0) return true;
    double best = HUGE_VAL;
    double out[3] = {1.0, 0.0, 0.0};
    for (int e = 0; e < 3; e++) {
        const int a = e, b = (e + 1) % 3;
        const double ax = t[2 * a], ay = t[2 * a + 1], bx = t[2 * b], by = t[2 * b + 1];
        const double ex = bx - ax, ey = by - ay;
        const double len2 = ex * ex + ey * ey;
        double s = len2 > 0.0 ? ((px - ax) * ex + (py - ay) * ey) / len2 : 0.0;
        s = std::min(1.0, std::max(0.0, s));
        const double qx = ax + s * ex - px, qy = ay + s * ey - py;
        const double d2 = qx * qx + qy * qy;
        if (d2 < best) {
            best = d2;
            out[0] = out[1] = out[2] = 0.0;
            out[a] = 1.0 - s;
            out[b] = s;
        }
    }
    w[0] = out[0];
    w[1] = out[1];
    w[2] = out[2];
    return true;
}

// A texture's component c of texel (x, y) in float64 (fss_ao_source.cpp's texel)
inline double texel(const fss_ao_texture &t, int64_t y, int64_t x, int64_t c) {
    const int64_t i = (y * t.W + x) * t.stride + t.map[c];
    if (t.type == 0) return (double)static_cast<const uint16_t *>(t.pixels)[i] / t.divisor;
    return (double)static_cast<const float *>(t.pixels)[i];
}

inline int64_t mod_n(int64_t a, int64_t n) {
    const int64_t r = a % n;
    return r < 0 ? r + n : r;
}

// The texture's RGB at a UV: bilinear, texel centres at (i + 0.5) / size, repeated outside 0..1 (as fss_ao_source's
// sample and Cycles' Linear interpolation with Repeat)
inline V3 sample_rgb(const fss_ao_texture &t, double u, double v) {
    const double x = u * (double)t.W - 0.5, y = v * (double)t.H - 0.5;
    const double fx0 = std::floor(x), fy0 = std::floor(y);
    const double fx = x - fx0, fy = y - fy0;
    const int64_t x0 = (int64_t)fx0, y0 = (int64_t)fy0;
    const int64_t xa = mod_n(x0, t.W), xb = mod_n(x0 + 1, t.W), ya = mod_n(y0, t.H), yb = mod_n(y0 + 1, t.H);
    const double w00 = (1 - fx) * (1 - fy), w01 = fx * (1 - fy), w10 = (1 - fx) * fy, w11 = fx * fy;
    double c[3];
    for (int k = 0; k < 3; k++)
        c[k] = w00 * texel(t, ya, xa, k) + w01 * texel(t, ya, xb, k) + w10 * texel(t, yb, xa, k) +
               w11 * texel(t, yb, xb, k);
    return V3{c[0], c[1], c[2]};
}

bool source_ok(const fss_ao_normal_source &s) {
    if (s.n_tris < 0 || !s.normal || (s.kind != 0 && s.kind != 1)) return false;
    if (s.kind == 0) return true;
    if (s.space != 0 && s.space != 1) return false;
    if (!s.uv || !s.tex || s.n_tex < 1 || !s.tex_of) return false;
    if (s.space == 0 && (!s.tangent || !s.sign)) return false;
    for (int64_t i = 0; i < s.n_tex; i++) {
        const fss_ao_texture &t = s.tex[i];
        if (!t.pixels || (t.type != 0 && t.type != 1) || t.W < 1 || t.H < 1 || t.C < 3 || t.C > 4 || t.stride < 1)
            return false;
        if (t.type == 0 && !(t.divisor > 0.0)) return false;
        for (int64_t c = 0; c < t.C; c++)
            if (t.map[c] < 0 || t.map[c] >= t.stride) return false;
    }
    for (int64_t i = 0; i < s.n_tris; i++)
        if (s.tex_of[i] < 0 || s.tex_of[i] >= s.n_tex) return false;
    return true;
}

// The source's object-space normal on triangle f at the weights w (unit length; false when it has none)
inline bool source_normal(const fss_ao_normal_source &s, int64_t f, const double w[3], V3 &out) {
    V3 N = interp3(s.normal + 9 * f, w);
    if (s.kind == 0) {
        out = N;
        return normalize(out);
    }
    const double *uv = s.uv + 6 * f;
    const double u = w[0] * uv[0] + w[1] * uv[2] + w[2] * uv[4];
    const double v = w[0] * uv[1] + w[1] * uv[3] + w[2] * uv[5];
    const V3 c = sample_rgb(s.tex[s.tex_of[f]], u, v);
    V3 m{2.0 * c.x - 1.0, 2.0 * c.y - 1.0, 2.0 * c.z - 1.0};
    if (s.space == 1) {  // object space: the map's direction as it is
        out = m;
        return normalize(out);
    }
    m.y = -m.y;  // DirectX: green down (the MSFS rule), the exporter's Invert Y before Blender's Normal Map node
    const V3 T = interp3(s.tangent + 9 * f, w);
    const double *sg = s.sign + 3 * f;
    const double sgn = (w[0] * sg[0] + w[1] * sg[1] + w[2] * sg[2]) < 0.0 ? -1.0 : 1.0;
    const V3 B = sgn * cross(N, T);
    out = m.x * T + m.y * B + m.z * N;
    if (normalize(out)) return true;
    out = N;
    return normalize(out);
}

// ---------------------------------------------------------------------------------------------------------------------
// libjxl 0.12's C API, the part used here (encode.h, decode.h, codestream_header.h, color_encoding.h, types.h,
// thread_parallel_runner.h); declared by hand as fss_ao_open.cpp and ao_bake_jxl.py declare it
// ---------------------------------------------------------------------------------------------------------------------

const int JXL_ENC_SUCCESS = 0, JXL_ENC_NEED_MORE_OUTPUT = 2;
const int JXL_DEC_SUCCESS = 0, JXL_DEC_ERROR = 1, JXL_DEC_NEED_MORE_INPUT = 2, JXL_DEC_NEED_IMAGE_OUT_BUFFER = 5;
const int JXL_DEC_BASIC_INFO = 0x40, JXL_DEC_FULL_IMAGE = 0x1000;
const int JXL_TYPE_FLOAT = 0, JXL_LITTLE_ENDIAN = 1;
const int JXL_ENC_FRAME_SETTING_EFFORT = 0, JXL_ENC_FRAME_SETTING_MODULAR_PREDICTOR = 27;
// libjxl 0.12's lossless float32 encoder fails (JxlEncoderProcessOutput, encoder error 1) on many images of negative
// and positive values: its default predictors (gradient, weighted: sums of three neighbours' bit patterns) overflow
// int32 on float bits up to 0x3F800000. Select (4) predicts from one neighbour; effort 1 to 3 ignore the predictor
// option and fail too, so the effort is at least 4 (bake panel journal Session 30: 0 failures of 100 images at efforts
// 4 to 8, every effort-7 file of the default failing)
const int NORMAL_PREDICTOR = 4, NORMAL_MIN_EFFORT = 4;

struct JxlPixelFormat {
    uint32_t num_channels;
    int data_type;
    int endianness;
    size_t align;
};

struct JxlBasicInfo {
    int have_container;
    uint32_t xsize, ysize, bits_per_sample, exponent_bits_per_sample;
    float intensity_target, min_nits;
    int relative_to_max_display;
    float linear_below;
    int uses_original_profile, have_preview, have_animation, orientation;
    uint32_t num_color_channels, num_extra_channels, alpha_bits, alpha_exponent_bits;
    int alpha_premultiplied;
    uint32_t preview_xsize, preview_ysize;
    uint32_t tps_numerator, tps_denominator, num_loops;
    int have_timecodes;
    uint32_t intrinsic_xsize, intrinsic_ysize;
    uint8_t padding[100];
};

struct JxlColorEncoding {
    int color_space, white_point;
    double white_point_xy[2];
    int primaries;
    double primaries_red_xy[2], primaries_green_xy[2], primaries_blue_xy[2];
    int transfer_function;
    double gamma;
    int rendering_intent;
};

struct JxlEncoderOutputProcessor {
    void *opaque;
    void *(*get_buffer)(void *opaque, size_t *size);
    void (*release_buffer)(void *opaque, size_t written_bytes);
    void (*seek)(void *opaque, uint64_t position);
    void (*set_finalized_position)(void *opaque, uint64_t finalized_position);
};

struct JxlChunkedFrameInputSource {
    void *opaque;
    void (*get_color_channels_pixel_format)(void *opaque, JxlPixelFormat *pixel_format);
    const void *(*get_color_channel_data_at)(void *opaque, size_t xpos, size_t ypos, size_t xsize, size_t ysize,
                                             size_t *row_offset);
    void (*get_extra_channel_pixel_format)(void *opaque, size_t ec_index, JxlPixelFormat *pixel_format);
    const void *(*get_extra_channel_data_at)(void *opaque, size_t ec_index, size_t xpos, size_t ypos, size_t xsize,
                                             size_t ysize, size_t *row_offset);
    void (*release_buffer)(void *opaque, const void *buf);
};

struct JxlLib {
    HMODULE jxl = nullptr, threads = nullptr;
    void *(*EncoderCreate)(const void *) = nullptr;
    void (*EncoderDestroy)(void *) = nullptr;
    int (*EncoderSetParallelRunner)(void *, void *, void *) = nullptr;
    void (*EncoderInitBasicInfo)(JxlBasicInfo *) = nullptr;
    int (*EncoderSetBasicInfo)(void *, const JxlBasicInfo *) = nullptr;
    void (*ColorEncodingSetToLinearSRGB)(JxlColorEncoding *, int) = nullptr;
    int (*EncoderSetColorEncoding)(void *, const JxlColorEncoding *) = nullptr;
    void *(*EncoderFrameSettingsCreate)(void *, const void *) = nullptr;
    int (*EncoderSetFrameLossless)(void *, int) = nullptr;
    int (*EncoderFrameSettingsSetOption)(void *, int, int64_t) = nullptr;
    int (*EncoderAddImageFrame)(const void *, const JxlPixelFormat *, const void *, size_t) = nullptr;
    void (*EncoderCloseInput)(void *) = nullptr;
    int (*EncoderProcessOutput)(void *, uint8_t **, size_t *) = nullptr;
    int (*EncoderGetError)(void *) = nullptr;
    int (*EncoderSetOutputProcessor)(void *, JxlEncoderOutputProcessor) = nullptr;  // interface 18: optional
    int (*EncoderAddChunkedFrame)(const void *, int, JxlChunkedFrameInputSource) = nullptr;
    void *(*DecoderCreate)(const void *) = nullptr;
    void (*DecoderDestroy)(void *) = nullptr;
    int (*DecoderSetParallelRunner)(void *, void *, void *) = nullptr;
    int (*DecoderSubscribeEvents)(void *, int) = nullptr;
    int (*DecoderSetInput)(void *, const uint8_t *, size_t) = nullptr;
    void (*DecoderCloseInput)(void *) = nullptr;
    int (*DecoderProcessInput)(void *) = nullptr;
    int (*DecoderGetBasicInfo)(const void *, JxlBasicInfo *) = nullptr;
    int (*DecoderSetImageOutBuffer)(void *, const JxlPixelFormat *, void *, size_t) = nullptr;
    void *ParallelRunner = nullptr;
    void *(*RunnerCreate)(const void *, size_t) = nullptr;
    void (*RunnerDestroy)(void *) = nullptr;

    ~JxlLib() {
        if (jxl) FreeLibrary(jxl);
        if (threads) FreeLibrary(threads);
    }
};

template <class F>
bool sym(HMODULE h, const char *name, F &fn) {
    FARPROC p = GetProcAddress(h, name);
    if (!p) return false;
    fn = reinterpret_cast<F>(reinterpret_cast<void *>(p));
    return true;
}

std::string utf8(const std::wstring &w) {
    if (w.empty()) return std::string();
    int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), nullptr, 0, nullptr, nullptr);
    std::string s((size_t)std::max(n, 0), '\0');
    if (n > 0) WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), &s[0], n, nullptr, nullptr);
    return s;
}

void say(char *message, int64_t size, const std::string &text) {
    if (!message || size <= 0) return;
    const size_t n = std::min((size_t)(size - 1), text.size());
    std::memcpy(message, text.data(), n);
    message[n] = 0;
}

bool load_jxl(const wchar_t *dir, JxlLib &L, std::string &why) {
    std::wstring d(dir);
    if (!d.empty() && d.back() != L'\\' && d.back() != L'/') d += L'\\';
    const std::wstring pj = d + L"jxl.dll", pt = d + L"jxl_threads.dll";
    L.jxl = LoadLibraryExW(pj.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!L.jxl) {
        why = utf8(pj) + ": not loaded";
        return false;
    }
    L.threads = LoadLibraryExW(pt.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!L.threads) {
        why = utf8(pt) + ": not loaded";
        return false;
    }
    bool ok = sym(L.jxl, "JxlEncoderCreate", L.EncoderCreate) && sym(L.jxl, "JxlEncoderDestroy", L.EncoderDestroy) &&
              sym(L.jxl, "JxlEncoderSetParallelRunner", L.EncoderSetParallelRunner) &&
              sym(L.jxl, "JxlEncoderInitBasicInfo", L.EncoderInitBasicInfo) &&
              sym(L.jxl, "JxlEncoderSetBasicInfo", L.EncoderSetBasicInfo) &&
              sym(L.jxl, "JxlColorEncodingSetToLinearSRGB", L.ColorEncodingSetToLinearSRGB) &&
              sym(L.jxl, "JxlEncoderSetColorEncoding", L.EncoderSetColorEncoding) &&
              sym(L.jxl, "JxlEncoderFrameSettingsCreate", L.EncoderFrameSettingsCreate) &&
              sym(L.jxl, "JxlEncoderSetFrameLossless", L.EncoderSetFrameLossless) &&
              sym(L.jxl, "JxlEncoderFrameSettingsSetOption", L.EncoderFrameSettingsSetOption) &&
              sym(L.jxl, "JxlEncoderAddImageFrame", L.EncoderAddImageFrame) &&
              sym(L.jxl, "JxlEncoderCloseInput", L.EncoderCloseInput) &&
              sym(L.jxl, "JxlEncoderProcessOutput", L.EncoderProcessOutput) &&
              sym(L.jxl, "JxlEncoderGetError", L.EncoderGetError) &&
              sym(L.jxl, "JxlDecoderCreate", L.DecoderCreate) && sym(L.jxl, "JxlDecoderDestroy", L.DecoderDestroy) &&
              sym(L.jxl, "JxlDecoderSetParallelRunner", L.DecoderSetParallelRunner) &&
              sym(L.jxl, "JxlDecoderSubscribeEvents", L.DecoderSubscribeEvents) &&
              sym(L.jxl, "JxlDecoderSetInput", L.DecoderSetInput) &&
              sym(L.jxl, "JxlDecoderCloseInput", L.DecoderCloseInput) &&
              sym(L.jxl, "JxlDecoderProcessInput", L.DecoderProcessInput) &&
              sym(L.jxl, "JxlDecoderGetBasicInfo", L.DecoderGetBasicInfo) &&
              sym(L.jxl, "JxlDecoderSetImageOutBuffer", L.DecoderSetImageOutBuffer) &&
              sym(L.threads, "JxlThreadParallelRunnerCreate", L.RunnerCreate) &&
              sym(L.threads, "JxlThreadParallelRunnerDestroy", L.RunnerDestroy);
    sym(L.jxl, "JxlEncoderSetOutputProcessor", L.EncoderSetOutputProcessor);
    sym(L.jxl, "JxlEncoderAddChunkedFrame", L.EncoderAddChunkedFrame);
    FARPROC runner = GetProcAddress(L.threads, "JxlThreadParallelRunner");
    L.ParallelRunner = reinterpret_cast<void *>(runner);
    if (!ok || !runner) {
        why = utf8(pj) + ": a function of libjxl 0.12 is missing";
        return false;
    }
    return true;
}

bool read_file(const wchar_t *path, std::vector<uint8_t> &data, std::string &why) {
    HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (f == INVALID_HANDLE_VALUE) {
        why = utf8(path) + ": not opened";
        return false;
    }
    LARGE_INTEGER size;
    bool ok = GetFileSizeEx(f, &size) != 0 && size.QuadPart >= 0;
    if (ok) {
        data.resize((size_t)size.QuadPart);
        size_t got = 0;
        while (ok && got < data.size()) {
            DWORD n = 0;
            const DWORD want = (DWORD)std::min<size_t>(data.size() - got, (size_t)1 << 30);
            ok = ReadFile(f, data.data() + got, want, &n, nullptr) != 0 && n > 0;
            got += n;
        }
    }
    CloseHandle(f);
    if (!ok) why = utf8(path) + ": not read";
    return ok;
}

bool write_file(const wchar_t *path, const uint8_t *data, size_t n, std::string &why) {
    HANDLE f = CreateFileW(path, GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (f == INVALID_HANDLE_VALUE) {
        why = utf8(path) + ": not created";
        return false;
    }
    size_t done = 0;
    bool ok = true;
    while (ok && done < n) {
        DWORD w = 0;
        const DWORD want = (DWORD)std::min<size_t>(n - done, (size_t)1 << 30);
        ok = WriteFile(f, data + done, want, &w, nullptr) != 0 && w == want;
        done += w;
    }
    ok = ok && FlushFileBuffers(f) != 0;
    CloseHandle(f);
    if (!ok) {
        DeleteFileW(path);
        why = utf8(path) + ": not written (a full disk?)";
    }
    return ok;
}

struct Runner {
    JxlLib &L;
    void *r = nullptr;
    Runner(JxlLib &lib, int64_t threads) : L(lib) {
        if (threads > 1) r = L.RunnerCreate(nullptr, (size_t)threads);
    }
    ~Runner() {
        if (r) L.RunnerDestroy(r);
    }
    Runner(const Runner &) = delete;
    Runner &operator=(const Runner &) = delete;
};

// The master's bilinear read at (mx, my) master px (texel centres at i + 0.5), its texels without a normal (zero
// length: outside the map) left out and the others' weights renormalized; false when none has one. Interface version
// 18: tile > 0, the master in square tiles of tile px (fss_ao_normal_open's page file), tile (ty, tx) at ty * tiles_x
// + tx, its texels row-major
inline bool master_read(const float *m, int64_t mW, int64_t mH, int64_t tile, int64_t tiles_x, double mx, double my,
                        V3 &out) {
    const double x = mx - 0.5, y = my - 0.5;
    const double fx0 = std::floor(x), fy0 = std::floor(y);
    const double fx = x - fx0, fy = y - fy0;
    const int64_t x0 = (int64_t)fx0, y0 = (int64_t)fy0;
    const int64_t xs[2] = {std::min(mW - 1, std::max<int64_t>(0, x0)), std::min(mW - 1, std::max<int64_t>(0, x0 + 1))};
    const int64_t ys[2] = {std::min(mH - 1, std::max<int64_t>(0, y0)), std::min(mH - 1, std::max<int64_t>(0, y0 + 1))};
    const double wx[2] = {1.0 - fx, fx}, wy[2] = {1.0 - fy, fy};
    V3 acc{0.0, 0.0, 0.0};
    double wsum = 0.0;
    for (int j = 0; j < 2; j++)
        for (int i = 0; i < 2; i++) {
            const double wt = wx[i] * wy[j];
            if (!(wt > 0.0)) continue;
            const int64_t at = tile > 0 ? ((ys[j] / tile) * tiles_x + xs[i] / tile) * tile * tile +
                                              (ys[j] % tile) * tile + xs[i] % tile
                                        : ys[j] * mW + xs[i];
            const float *p = m + 3 * at;
            if (p[0] == 0.0f && p[1] == 0.0f && p[2] == 0.0f) continue;
            acc = acc + wt * V3{(double)p[0], (double)p[1], (double)p[2]};
            wsum += wt;
        }
    if (!(wsum > 0.0)) return false;
    out = acc;
    return normalize(out);
}

inline uint16_t quantize(double c, double maxv) {
    if (!(c >= 0.0)) c = 0.0;  // NaN too
    if (c > 1.0) c = 1.0;
    return (uint16_t)(int32_t)std::nearbyint(c * maxv);
}

}  // namespace


// ---------------------------------------------------------------------------------------------------------------------
// Interface version 18 (bake panel journal Session 30, review): the normal master written in tiles. libjxl's chunked
// frame input asks for rectangles of the image (each group's), copied from the caller's rows (row 0 the bottom, any
// memory: a mapped file) flipped into a buffer of that rectangle alone. Streamed (stream 1: libjxl's buffering 2), the
// output (seek-based) goes to the file as it comes and the encoder holds groups, not the image; without it the same
// bytes as fss_ao_normal_write, libjxl holding the frame's channels
// ---------------------------------------------------------------------------------------------------------------------

namespace {

const int JXL_ENC_FRAME_SETTING_BUFFERING = 34, JXL_ENC_FRAME_SETTING_OUTPUT_MODE = 40;

struct TileSource {
    const float *rgb = nullptr;
    int64_t W = 0, H = 0;
    std::mutex lock;
    std::map<const void *, std::pair<std::unique_ptr<float[]>, size_t>> held;
    size_t held_bytes = 0, most_held = 0, regions = 0;
    bool failed = false;
};

void ts_format(void *, JxlPixelFormat *fmt) { *fmt = JxlPixelFormat{3, JXL_TYPE_FLOAT, JXL_LITTLE_ENDIAN, 0}; }

const void *ts_data(void *opaque, size_t xpos, size_t ypos, size_t xsize, size_t ysize, size_t *row_offset) {
    TileSource &s = *static_cast<TileSource *>(opaque);
    xsize = std::max<size_t>(xsize, 1);
    ysize = std::max<size_t>(ysize, 1);
    std::unique_ptr<float[]> buf;
    try {
        buf.reset(new float[xsize * ysize * 3]);
    } catch (...) {
        std::lock_guard<std::mutex> g(s.lock);
        s.failed = true;
        static float zero[3] = {0.0f, 0.0f, 0.0f};
        *row_offset = 0;
        return zero;
    }
    const size_t row = (size_t)s.W * 3;
    for (size_t r = 0; r < ysize; r++) {  // the file's row ypos + r from the top: the caller's row H - 1 - (ypos + r)
        const int64_t src_y = s.H - 1 - (int64_t)(ypos + r);
        if (src_y < 0 || xpos >= (size_t)s.W) {
            std::memset(buf.get() + r * xsize * 3, 0, xsize * 3 * sizeof(float));
            continue;
        }
        const size_t n = std::min(xsize, (size_t)s.W - xpos);
        std::memcpy(buf.get() + r * xsize * 3, s.rgb + (size_t)src_y * row + xpos * 3, n * 3 * sizeof(float));
        if (n < xsize) std::memset(buf.get() + (r * xsize + n) * 3, 0, (xsize - n) * 3 * sizeof(float));
    }
    *row_offset = xsize * 3 * sizeof(float);
    const void *p = buf.get();
    std::lock_guard<std::mutex> g(s.lock);
    s.held_bytes += xsize * ysize * 3 * sizeof(float);
    s.most_held = std::max(s.most_held, s.held_bytes);
    s.regions++;
    s.held.emplace(p, std::make_pair(std::move(buf), xsize * ysize * 3 * sizeof(float)));
    return p;
}

void ts_ec_format(void *opaque, size_t, JxlPixelFormat *fmt) { ts_format(opaque, fmt); }

const void *ts_ec_data(void *opaque, size_t, size_t, size_t, size_t, size_t, size_t *row_offset) {
    TileSource &s = *static_cast<TileSource *>(opaque);
    std::lock_guard<std::mutex> g(s.lock);
    s.failed = true;  // no extra channel
    static float zero[3] = {0.0f, 0.0f, 0.0f};
    *row_offset = 0;
    return zero;
}

void ts_release(void *opaque, const void *buf) {
    TileSource &s = *static_cast<TileSource *>(opaque);
    std::lock_guard<std::mutex> g(s.lock);
    auto it = s.held.find(buf);
    if (it == s.held.end()) return;
    s.held_bytes -= it->second.second;
    s.held.erase(it);
}

struct FileSink {
    HANDLE f = INVALID_HANDLE_VALUE;
    std::vector<uint8_t> buf;
    uint64_t pos = 0, end = 0;
    bool failed = false;
};

void *fs_get(void *opaque, size_t *size) {
    FileSink &s = *static_cast<FileSink *>(opaque);
    const size_t n = std::max<size_t>(*size, (size_t)1 << 16);
    if (s.buf.size() < n) s.buf.resize(n);
    *size = s.buf.size();
    return s.buf.data();
}

void fs_release(void *opaque, size_t written) {
    FileSink &s = *static_cast<FileSink *>(opaque);
    if (!written || s.failed) return;
    LARGE_INTEGER at;
    at.QuadPart = (LONGLONG)s.pos;
    size_t done = 0;
    bool ok = SetFilePointerEx(s.f, at, nullptr, FILE_BEGIN) != 0;
    while (ok && done < written) {
        DWORD w = 0;
        const DWORD want = (DWORD)std::min<size_t>(written - done, (size_t)1 << 30);
        ok = WriteFile(s.f, s.buf.data() + done, want, &w, nullptr) != 0 && w == want;
        done += w;
    }
    if (!ok) s.failed = true;
    s.pos += written;
    s.end = std::max(s.end, s.pos);
}

void fs_seek(void *opaque, uint64_t position) { static_cast<FileSink *>(opaque)->pos = position; }

void fs_final(void *, uint64_t) {}

}  // namespace

extern "C" {

FSS_AO_COPY_API int32_t fss_ao_normal_master(const fss_ao_normal_source *src, const double *muv, const int32_t *codes,
                                             int64_t W, int64_t H, uint8_t *have, int64_t threads, float *out,
                                             int64_t *counts) {
    if (!src || !muv || !codes || !out || W < 0 || H < 0 || threads < 1 || threads > 1024) return FSS_AO_COPY_E_ARGS;
    if (!source_ok(*src)) return FSS_AO_COPY_E_ARGS;
    if (counts) counts[0] = counts[1] = counts[2] = 0;
    std::atomic<int64_t> n_filled(0), n_written(0), n_noface(0);
    const fss_ao_normal_source &s = *src;
    const int32_t rc = parallel_jobs(H, ROWS_PER_JOB, threads, [&](int64_t r0, int64_t r1) {
        int64_t nf = 0, nw = 0, nn = 0;
        for (int64_t y = r0; y < r1; y++)
            for (int64_t x = 0; x < W; x++) {
                const int64_t i = y * W + x;
                const int32_t code = codes[i];
                float *o = out + 3 * i;
                if ((code & 1) == 0) {  // not a texel of the map: no normal
                    o[0] = o[1] = o[2] = 0.0f;
                    if (have) have[i] = 0;
                    continue;
                }
                nf++;
                if (have && have[i]) continue;
                const int64_t f = (int64_t)(code >> 1) - 1;
                double w[3] = {1.0, 0.0, 0.0};
                V3 n{0.0, 0.0, 1.0};
                if (f < 0 || f >= s.n_tris ||
                    !clamped_barycentric((double)x + 0.5, (double)y + 0.5, muv + 6 * f, w) ||
                    !source_normal(s, f, w, n)) {
                    o[0] = o[1] = o[2] = 0.0f;
                    nn++;
                    continue;
                }
                o[0] = (float)n.x;
                o[1] = (float)n.y;
                o[2] = (float)n.z;
                if (have) have[i] = 1;
                nw++;
            }
        n_filled += nf;
        n_written += nw;
        n_noface += nn;
    });
    if (rc != FSS_AO_COPY_OK) return rc;
    if (counts) {
        counts[0] = n_filled.load();
        counts[1] = n_written.load();
        counts[2] = n_noface.load();
    }
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API int32_t fss_ao_normal_tile(const float *core, const float *skirt, const uint8_t *skirt_ok, int64_t w,
                                           int64_t h, int64_t x0, int64_t y0, int64_t W, int64_t H, float *vals,
                                           uint8_t *have, uint8_t *baked, int64_t baked_stride, int64_t threads,
                                           int64_t *counts) {
    if (w < 0 || h < 0 || x0 < 0 || y0 < 0 || x0 + w > W || y0 + h > H || !vals || !have || threads < 1 ||
        threads > 1024 || (baked && baked_stride < w) || (skirt && !skirt_ok))
        return FSS_AO_COPY_E_ARGS;
    if (counts) counts[0] = counts[1] = 0;
    std::atomic<int64_t> n_core(0), n_skirt(0);
    const int32_t rc = parallel_jobs(h, ROWS_PER_JOB, threads, [&](int64_t r0, int64_t r1) {
        int64_t nc = 0, ns = 0;
        for (int64_t y = r0; y < r1; y++)
            for (int64_t x = 0; x < w; x++) {
                const int64_t k = y * w + x;
                const float *p = nullptr;
                if (core && core[4 * k] >= 0.0f) {
                    p = core + 4 * k;
                    nc++;
                } else if (skirt && skirt[4 * k] >= 0.0f && skirt_ok[k]) {
                    p = skirt + 4 * k;
                    ns++;
                } else {
                    continue;
                }
                V3 n{2.0 * (double)p[0] - 1.0, 2.0 * (double)p[1] - 1.0, 2.0 * (double)p[2] - 1.0};
                if (!normalize(n)) continue;
                const int64_t i = (y0 + y) * W + (x0 + x);
                vals[3 * i] = (float)n.x;
                vals[3 * i + 1] = (float)n.y;
                vals[3 * i + 2] = (float)n.z;
                have[i] = 1;
                if (baked) baked[y * baked_stride + x] = 1;
            }
        n_core += nc;
        n_skirt += ns;
    });
    if (rc != FSS_AO_COPY_OK) return rc;
    if (counts) {
        counts[0] = n_core.load();
        counts[1] = n_skirt.load();
    }
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API int32_t fss_ao_normal_grow(const int32_t *codes, int64_t W, int64_t H, float *vals, uint8_t *have,
                                           int64_t steps, int64_t threads, int64_t *counts) {
    if (!codes || !vals || !have || W < 0 || H < 0 || steps < 0 || threads < 1 || threads > 1024)
        return FSS_AO_COPY_E_ARGS;
    if (counts) counts[0] = counts[1] = 0;
    try {
        // step[i]: 0 a texel with a value at the start, s the step that gave it one, -1 none yet
        std::vector<int32_t> step((size_t)(W * H));
        for (int64_t i = 0; i < W * H; i++) step[(size_t)i] = have[i] ? 0 : -1;
        int64_t grown = 0;
        for (int32_t s = 1; s <= steps; s++) {
            std::atomic<int64_t> got(0);
            const int32_t rc = parallel_jobs(H, ROWS_PER_JOB, threads, [&](int64_t r0, int64_t r1) {
                int64_t g = 0;
                for (int64_t y = r0; y < r1; y++)
                    for (int64_t x = 0; x < W; x++) {
                        const int64_t i = y * W + x;
                        if (step[(size_t)i] >= 0 || (codes[i] & 1) == 0) continue;
                        V3 acc{0.0, 0.0, 0.0};
                        int n = 0;
                        for (int dy = -1; dy <= 1; dy++)
                            for (int dx = -1; dx <= 1; dx++) {
                                const int64_t xx = x + dx, yy = y + dy;
                                if ((dx == 0 && dy == 0) || xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
                                const int32_t st = step[(size_t)(yy * W + xx)];
                                if (st < 0 || st >= s) continue;  // a texel given a value in this step: not read
                                const float *p = vals + 3 * (yy * W + xx);
                                acc = acc + V3{(double)p[0], (double)p[1], (double)p[2]};
                                n++;
                            }
                        if (!n || !normalize(acc)) continue;
                        float *o = vals + 3 * i;
                        o[0] = (float)acc.x;
                        o[1] = (float)acc.y;
                        o[2] = (float)acc.z;
                        step[(size_t)i] = s;
                        g++;
                    }
                got += g;
            });
            if (rc != FSS_AO_COPY_OK) return rc;
            grown += got.load();
            if (!got.load()) break;
        }
        int64_t left = 0;
        for (int64_t i = 0; i < W * H; i++) {
            have[i] = step[(size_t)i] >= 0 ? 1 : 0;
            if ((codes[i] & 1) && !have[i]) left++;
        }
        if (counts) {
            counts[0] = grown;
            counts[1] = left;
        }
        return FSS_AO_COPY_OK;
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
}

FSS_AO_COPY_API int32_t fss_ao_normal_write(const wchar_t *jxl_dir, const wchar_t *path, int64_t W, int64_t H,
                                            const float *rgb, int64_t effort, int64_t threads, int64_t *bytes,
                                            char *message, int64_t message_size) {
    say(message, message_size, "");
    if (bytes) *bytes = 0;
    if (!jxl_dir || !path || !rgb || W < 1 || H < 1 || W > (1 << 30) || H > (1 << 30) || effort < 1 || effort > 10 ||
        threads < 1 || threads > 1024)
        return FSS_AO_COPY_E_ARGS;
    try {
        JxlLib L;
        std::string why;
        if (!load_jxl(jxl_dir, L, why)) {
            say(message, message_size, why);
            return FSS_AO_COPY_E_LIBRARY;
        }
        // the rows from the top, as the file holds them (the caller's row 0 is the bottom)
        const size_t row = (size_t)W * 3;
        std::vector<float> top((size_t)H * row);
        for (int64_t y = 0; y < H; y++)
            std::memcpy(top.data() + (size_t)y * row, rgb + (size_t)(H - 1 - y) * row, row * sizeof(float));
        Runner run(L, threads);
        void *enc = L.EncoderCreate(nullptr);
        if (!enc) return FSS_AO_COPY_E_MEMORY;
        int32_t rc = FSS_AO_COPY_OK;
        std::vector<uint8_t> out;
        auto fail = [&](const char *what) {
            char buf[256];
            std::snprintf(buf, sizeof(buf), "%s: %s failed (encoder error %d)", utf8(path).c_str(), what,
                          L.EncoderGetError(enc));
            say(message, message_size, buf);
            rc = FSS_AO_COPY_E_INTERNAL;
        };
        do {
            if (run.r && L.EncoderSetParallelRunner(enc, L.ParallelRunner, run.r) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderSetParallelRunner");
                break;
            }
            JxlBasicInfo info;
            L.EncoderInitBasicInfo(&info);
            info.xsize = (uint32_t)W;
            info.ysize = (uint32_t)H;
            info.bits_per_sample = 32;
            info.exponent_bits_per_sample = 8;
            info.num_color_channels = 3;
            info.num_extra_channels = 0;
            info.alpha_bits = 0;
            info.uses_original_profile = 1;  // lossless: no XYB
            if (L.EncoderSetBasicInfo(enc, &info) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderSetBasicInfo");
                break;
            }
            JxlColorEncoding ce;
            std::memset(&ce, 0, sizeof(ce));
            L.ColorEncodingSetToLinearSRGB(&ce, 0);  // linear: the values as they are
            if (L.EncoderSetColorEncoding(enc, &ce) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderSetColorEncoding");
                break;
            }
            void *fs = L.EncoderFrameSettingsCreate(enc, nullptr);
            if (!fs || L.EncoderSetFrameLossless(fs, 1) != JXL_ENC_SUCCESS ||
                L.EncoderFrameSettingsSetOption(fs, JXL_ENC_FRAME_SETTING_EFFORT,
                                                effort < NORMAL_MIN_EFFORT ? NORMAL_MIN_EFFORT : effort) !=
                    JXL_ENC_SUCCESS ||
                L.EncoderFrameSettingsSetOption(fs, JXL_ENC_FRAME_SETTING_MODULAR_PREDICTOR, NORMAL_PREDICTOR) !=
                    JXL_ENC_SUCCESS) {
                fail("the frame settings");
                break;
            }
            const JxlPixelFormat fmt{3, JXL_TYPE_FLOAT, JXL_LITTLE_ENDIAN, 0};
            if (L.EncoderAddImageFrame(fs, &fmt, top.data(), top.size() * sizeof(float)) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderAddImageFrame");
                break;
            }
            L.EncoderCloseInput(enc);
            out.resize((size_t)1 << 20);
            size_t used = 0;
            for (;;) {
                uint8_t *next = out.data() + used;
                size_t avail = out.size() - used;
                const int st = L.EncoderProcessOutput(enc, &next, &avail);
                used = (size_t)(next - out.data());
                if (st == JXL_ENC_NEED_MORE_OUTPUT) {
                    out.resize(out.size() * 2);
                    continue;
                }
                if (st != JXL_ENC_SUCCESS) fail("JxlEncoderProcessOutput");
                break;
            }
            out.resize(used);
        } while (false);
        L.EncoderDestroy(enc);
        if (rc != FSS_AO_COPY_OK) return rc;
        std::vector<float>().swap(top);
        if (!write_file(path, out.data(), out.size(), why)) {
            say(message, message_size, why);
            return FSS_AO_COPY_E_IO;
        }
        if (bytes) *bytes = (int64_t)out.size();
        return FSS_AO_COPY_OK;
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
}

FSS_AO_COPY_API int32_t fss_ao_normal_read(const wchar_t *jxl_dir, const wchar_t *path, int64_t *W, int64_t *H,
                                           float *rgb, int64_t capacity, int64_t threads, char *message,
                                           int64_t message_size) {
    say(message, message_size, "");
    if (!jxl_dir || !path || !W || !H || capacity < 0 || (capacity > 0 && !rgb) || threads < 1 || threads > 1024)
        return FSS_AO_COPY_E_ARGS;
    try {
        JxlLib L;
        std::string why;
        if (!load_jxl(jxl_dir, L, why)) {
            say(message, message_size, why);
            return FSS_AO_COPY_E_LIBRARY;
        }
        std::vector<uint8_t> data;
        if (!read_file(path, data, why)) {
            say(message, message_size, why);
            return FSS_AO_COPY_E_IO;
        }
        Runner run(L, threads);
        void *dec = L.DecoderCreate(nullptr);
        if (!dec) return FSS_AO_COPY_E_MEMORY;
        int32_t rc = FSS_AO_COPY_OK;
        std::vector<float> top;
        const std::string name = utf8(path);
        do {
            if (run.r && L.DecoderSetParallelRunner(dec, L.ParallelRunner, run.r) != JXL_DEC_SUCCESS) {
                rc = FSS_AO_COPY_E_INTERNAL;
                say(message, message_size, name + ": JxlDecoderSetParallelRunner failed");
                break;
            }
            if (L.DecoderSubscribeEvents(dec, JXL_DEC_BASIC_INFO | JXL_DEC_FULL_IMAGE) != JXL_DEC_SUCCESS ||
                L.DecoderSetInput(dec, data.data(), data.size()) != JXL_DEC_SUCCESS) {
                rc = FSS_AO_COPY_E_INTERNAL;
                say(message, message_size, name + ": the decoder could not start");
                break;
            }
            L.DecoderCloseInput(dec);
            const JxlPixelFormat fmt{3, JXL_TYPE_FLOAT, JXL_LITTLE_ENDIAN, 0};
            bool done = false;
            while (!done && rc == FSS_AO_COPY_OK) {
                const int st = L.DecoderProcessInput(dec);
                if (st == JXL_DEC_BASIC_INFO) {
                    JxlBasicInfo info;
                    if (L.DecoderGetBasicInfo(dec, &info) != JXL_DEC_SUCCESS) {
                        rc = FSS_AO_COPY_E_FORMAT;
                        say(message, message_size, name + ": no basic info");
                        break;
                    }
                    if (info.num_color_channels != 3 || info.bits_per_sample != 32 ||
                        info.exponent_bits_per_sample != 8) {
                        rc = FSS_AO_COPY_E_FORMAT;
                        say(message, message_size, name + ": not a float32 RGB normal master");
                        break;
                    }
                    *W = (int64_t)info.xsize;
                    *H = (int64_t)info.ysize;
                    if (*W * *H * 3 > capacity) {  // the size asked for: no pixels decoded
                        rc = FSS_AO_COPY_E_SPACE;
                        break;
                    }
                    top.resize((size_t)(*W * *H * 3));
                } else if (st == JXL_DEC_NEED_IMAGE_OUT_BUFFER) {
                    if (L.DecoderSetImageOutBuffer(dec, &fmt, top.data(), top.size() * sizeof(float)) !=
                        JXL_DEC_SUCCESS) {
                        rc = FSS_AO_COPY_E_INTERNAL;
                        say(message, message_size, name + ": JxlDecoderSetImageOutBuffer failed");
                    }
                } else if (st == JXL_DEC_FULL_IMAGE) {
                    continue;
                } else if (st == JXL_DEC_SUCCESS) {
                    done = true;
                } else if (st == JXL_DEC_NEED_MORE_INPUT) {
                    rc = FSS_AO_COPY_E_FORMAT;
                    say(message, message_size, name + ": the file ends before the image");
                } else {
                    rc = FSS_AO_COPY_E_FORMAT;
                    say(message, message_size, name + ": not decoded (decoder error)");
                }
            }
        } while (false);
        L.DecoderDestroy(dec);
        if (rc != FSS_AO_COPY_OK) return rc;
        const size_t row = (size_t)*W * 3;
        for (int64_t y = 0; y < *H; y++)  // row 0 the bottom
            std::memcpy(rgb + (size_t)y * row, top.data() + (size_t)(*H - 1 - y) * row, row * sizeof(float));
        return FSS_AO_COPY_OK;
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
}

FSS_AO_COPY_API int32_t fss_ao_normal_apply(const fss_ao_normal_target *target, const fss_ao_normal_part *parts,
                                            int64_t n_parts, int64_t threads, int64_t *counts) {
    if (!target || (n_parts > 0 && !parts) || n_parts < 0 || threads < 1 || threads > 1024) return FSS_AO_COPY_E_ARGS;
    const fss_ao_normal_target &t = *target;
    if (t.W < 1 || t.H < 1 || (t.C != 3 && t.C != 4) || !t.pixels || !(t.maxv == 255 || t.maxv == 65535) ||
        t.padding < 0 || (t.space != 0 && t.space != 1))
        return FSS_AO_COPY_E_ARGS;
    for (int64_t p = 0; p < n_parts; p++) {
        const fss_ao_normal_part &q = parts[p];
        if (q.n_tris < 0 || (q.n_tris > 0 && (!q.uv || !q.normal))) return FSS_AO_COPY_E_ARGS;
        if (q.write && q.master && (!q.muv || q.mW < 1 || q.mH < 1)) return FSS_AO_COPY_E_ARGS;
        if (q.master && (q.tile < 0 || (q.tile > 0 && q.tiles_x * q.tile < q.mW))) return FSS_AO_COPY_E_ARGS;
        if (q.write && q.master && t.space == 0 && q.n_tris > 0 && (!q.tangent || !q.sign)) return FSS_AO_COPY_E_ARGS;
    }
    if (counts) std::memset(counts, 0, 4 * sizeof(int64_t));
    try {
        const int64_t W = t.W, H = t.H;
        // every triangle of every part, in order: its part, its index in the part, its target px and box
        std::vector<int64_t> part_of, tri_of;
        std::vector<double> px;
        std::vector<int64_t> box;  // x0, y0, x1, y1 (texel centres tested)
        for (int64_t p = 0; p < n_parts; p++)
            for (int64_t k = 0; k < parts[p].n_tris; k++) {
                const double *uv = parts[p].uv + 6 * k;
                double q[6];
                bool finite = true;
                for (int c = 0; c < 3; c++) {
                    q[2 * c] = uv[2 * c] * (double)W;
                    q[2 * c + 1] = uv[2 * c + 1] * (double)H;
                    finite = finite && std::isfinite(q[2 * c]) && std::isfinite(q[2 * c + 1]);
                }
                part_of.push_back(p);
                tri_of.push_back(k);
                px.insert(px.end(), q, q + 6);
                if (!finite) {
                    box.insert(box.end(), {1, 1, 0, 0});
                    continue;
                }
                const double lx = std::min({q[0], q[2], q[4]}), hx = std::max({q[0], q[2], q[4]});
                const double ly = std::min({q[1], q[3], q[5]}), hy = std::max({q[1], q[3], q[5]});
                const int64_t bx0 = std::max<int64_t>(0, (int64_t)std::floor(lx - 0.5) - 1);
                const int64_t by0 = std::max<int64_t>(0, (int64_t)std::floor(ly - 0.5) - 1);
                const int64_t bx1 = std::min<int64_t>(W - 1, (int64_t)std::ceil(hx - 0.5) + 1);
                const int64_t by1 = std::min<int64_t>(H - 1, (int64_t)std::ceil(hy - 0.5) + 1);
                box.insert(box.end(), {bx0, by0, bx1, by1});
            }
        const int64_t n = (int64_t)part_of.size();
        // the raster: each texel's owner, the last triangle whose barycentric weights at its centre are all >= -1e-9
        std::vector<int32_t> owner((size_t)(W * H), -1), dist((size_t)(W * H), -1);
        int32_t rc = parallel_jobs(H, ROWS_PER_JOB, threads, [&](int64_t r0, int64_t r1) {
            for (int64_t g = 0; g < n; g++) {
                const int64_t *b = &box[(size_t)(4 * g)];
                const int64_t y0 = std::max(b[1], r0), y1 = std::min(b[3], r1 - 1);
                for (int64_t y = y0; y <= y1; y++)
                    for (int64_t x = b[0]; x <= b[2]; x++) {
                        double w[3] = {1.0, 0.0, 0.0};
                        if (!barycentric((double)x + 0.5, (double)y + 0.5, &px[(size_t)(6 * g)], w)) break;
                        if (w[0] >= -1e-9 && w[1] >= -1e-9 && w[2] >= -1e-9) {
                            owner[(size_t)(y * W + x)] = (int32_t)g;
                            dist[(size_t)(y * W + x)] = 0;
                        }
                    }
            }
        });
        if (rc != FSS_AO_COPY_OK) return rc;
        // the padding: owners grown one texel ring per step, a texel taking the first of its eight neighbours (in
        // this order) that had an owner before the step
        static const int DX[8] = {-1, 1, 0, 0, -1, 1, -1, 1}, DY[8] = {0, 0, -1, 1, -1, -1, 1, 1};
        for (int32_t s = 1; s <= t.padding; s++) {
            std::atomic<int64_t> got(0);
            rc = parallel_jobs(H, ROWS_PER_JOB, threads, [&](int64_t r0, int64_t r1) {
                int64_t g = 0;
                for (int64_t y = r0; y < r1; y++)
                    for (int64_t x = 0; x < W; x++) {
                        const size_t i = (size_t)(y * W + x);
                        if (dist[i] >= 0) continue;
                        for (int d = 0; d < 8; d++) {
                            const int64_t xx = x + DX[d], yy = y + DY[d];
                            if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
                            const size_t j = (size_t)(yy * W + xx);
                            const int32_t dj = dist[j];
                            if (dj < 0 || dj >= s) continue;
                            owner[i] = owner[j];
                            dist[i] = s;
                            g++;
                            break;
                        }
                    }
                got += g;
            });
            if (rc != FSS_AO_COPY_OK) return rc;
            if (!got.load()) break;
        }
        // the values
        const double maxv = (double)t.maxv;
        std::atomic<int64_t> n_in(0), n_pad(0), n_miss(0), n_kept(0);
        rc = parallel_jobs(H, ROWS_PER_JOB, threads, [&](int64_t r0, int64_t r1) {
            int64_t ci = 0, cp = 0, cm = 0, ck = 0;
            for (int64_t y = r0; y < r1; y++)
                for (int64_t x = 0; x < W; x++) {
                    const size_t i = (size_t)(y * W + x);
                    const int32_t g = owner[i];
                    if (g < 0) continue;
                    const fss_ao_normal_part &q = parts[part_of[(size_t)g]];
                    const int64_t k = tri_of[(size_t)g];
                    if (!q.write) {
                        ck++;
                        continue;
                    }
                    const double *mu = q.muv ? q.muv + 6 * k : nullptr;
                    double w[3] = {1.0, 0.0, 0.0};
                    V3 nm{0.0, 0.0, 1.0};
                    bool ok = q.master && mu && std::isfinite(mu[0]) &&
                              clamped_barycentric((double)x + 0.5, (double)y + 0.5, &px[(size_t)(6 * g)], w);
                    if (ok) {
                        const double mx = w[0] * mu[0] + w[1] * mu[2] + w[2] * mu[4];
                        const double my = w[0] * mu[1] + w[1] * mu[3] + w[2] * mu[5];
                        if (!master_read(q.master, q.mW, q.mH, q.tile, q.tiles_x, mx, my, nm)) {  // no texel of it there: the mesh's
                            nm = interp3(q.normal + 9 * k, w);
                            ok = normalize(nm);
                        }
                    }
                    if (!ok) {  // no master of the part, or of this face: marked, its pixels kept
                        if (t.missing) t.missing[i] = 1;
                        if (t.owner) t.owner[i] = (uint16_t)q.label;
                        cm++;
                        continue;
                    }
                    V3 e = nm;
                    if (t.space == 0) {  // into the target UV map's tangent space (Blender's bake: inverse of T B N)
                        const V3 T = interp3(q.tangent + 9 * k, w), N = interp3(q.normal + 9 * k, w);
                        const double *sg = q.sign + 3 * k;
                        const double sgn = (w[0] * sg[0] + w[1] * sg[1] + w[2] * sg[2]) < 0.0 ? -1.0 : 1.0;
                        const V3 B = sgn * cross(N, T);
                        const V3 bn = cross(B, N), nt = cross(N, T), tb = cross(T, B);
                        const double det = dot(T, bn);
                        e = std::fabs(det) > 1e-300 ? (1.0 / det) * V3{dot(nm, bn), dot(nm, nt), dot(nm, tb)}
                                                    : V3{0.0, 0.0, 1.0};
                        if (!normalize(e)) e = V3{0.0, 0.0, 1.0};
                        e.y = -e.y;  // DirectX: green down
                    }
                    uint16_t *o = t.pixels + (size_t)t.C * i;
                    o[0] = quantize(0.5 + 0.5 * e.x, maxv);
                    o[1] = quantize(0.5 + 0.5 * e.y, maxv);
                    o[2] = quantize(0.5 + 0.5 * e.z, maxv);
                    if (t.written) t.written[i] = 1;
                    if (t.owner) t.owner[i] = (uint16_t)q.label;
                    if (dist[i] == 0)
                        ci++;
                    else
                        cp++;
                }
            n_in += ci;
            n_pad += cp;
            n_miss += cm;
            n_kept += ck;
        });
        if (rc != FSS_AO_COPY_OK) return rc;
        if (counts) {
            counts[0] = n_in.load();
            counts[1] = n_pad.load();
            counts[2] = n_miss.load();
            counts[3] = n_kept.load();
        }
        return FSS_AO_COPY_OK;
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
}

FSS_AO_COPY_API int32_t fss_ao_normal_write_tiles(const wchar_t *jxl_dir, const wchar_t *path, int64_t W, int64_t H,
                                                  const float *rgb, int64_t effort, int64_t threads, int64_t stream,
                                                  int64_t *bytes, int64_t *stats, char *message,
                                                  int64_t message_size) {
    say(message, message_size, "");
    if (bytes) *bytes = 0;
    if (stats) stats[0] = stats[1] = 0;
    if (!jxl_dir || !path || !rgb || W < 1 || H < 1 || W > (1 << 30) || H > (1 << 30) || effort < 1 || effort > 10 ||
        threads < 1 || threads > 1024 || stream < 0 || stream > 1)
        return FSS_AO_COPY_E_ARGS;
    try {
        JxlLib L;
        std::string why;
        if (!load_jxl(jxl_dir, L, why) || !L.EncoderSetOutputProcessor || !L.EncoderAddChunkedFrame) {
            say(message, message_size, why.empty() ? utf8(jxl_dir) + ": libjxl's chunked encoder missing" : why);
            return FSS_AO_COPY_E_LIBRARY;
        }
        FileSink sink;
        sink.f = CreateFileW(path, GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
        if (sink.f == INVALID_HANDLE_VALUE) {
            say(message, message_size, utf8(path) + ": not created");
            return FSS_AO_COPY_E_IO;
        }
        TileSource src;
        src.rgb = rgb;
        src.W = W;
        src.H = H;
        Runner run(L, threads);
        void *enc = L.EncoderCreate(nullptr);
        if (!enc) {
            CloseHandle(sink.f);
            DeleteFileW(path);
            return FSS_AO_COPY_E_MEMORY;
        }
        int32_t rc = FSS_AO_COPY_OK;
        auto fail = [&](const char *what) {
            char buf[256];
            std::snprintf(buf, sizeof(buf), "%s: %s failed (encoder error %d)", utf8(path).c_str(), what,
                          L.EncoderGetError(enc));
            say(message, message_size, buf);
            rc = FSS_AO_COPY_E_INTERNAL;
        };
        do {
            if (run.r && L.EncoderSetParallelRunner(enc, L.ParallelRunner, run.r) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderSetParallelRunner");
                break;
            }
            JxlBasicInfo info;
            L.EncoderInitBasicInfo(&info);
            info.xsize = (uint32_t)W;
            info.ysize = (uint32_t)H;
            info.bits_per_sample = 32;
            info.exponent_bits_per_sample = 8;
            info.num_color_channels = 3;
            info.num_extra_channels = 0;
            info.alpha_bits = 0;
            info.uses_original_profile = 1;
            if (L.EncoderSetBasicInfo(enc, &info) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderSetBasicInfo");
                break;
            }
            JxlColorEncoding ce;
            std::memset(&ce, 0, sizeof(ce));
            L.ColorEncodingSetToLinearSRGB(&ce, 0);
            if (L.EncoderSetColorEncoding(enc, &ce) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderSetColorEncoding");
                break;
            }
            void *fs = L.EncoderFrameSettingsCreate(enc, nullptr);
            if (!fs || L.EncoderSetFrameLossless(fs, 1) != JXL_ENC_SUCCESS ||
                L.EncoderFrameSettingsSetOption(fs, JXL_ENC_FRAME_SETTING_EFFORT,
                                                effort < NORMAL_MIN_EFFORT ? NORMAL_MIN_EFFORT : effort) !=
                    JXL_ENC_SUCCESS ||
                L.EncoderFrameSettingsSetOption(fs, JXL_ENC_FRAME_SETTING_MODULAR_PREDICTOR, NORMAL_PREDICTOR) !=
                    JXL_ENC_SUCCESS ||
                (stream &&
                 (L.EncoderFrameSettingsSetOption(fs, JXL_ENC_FRAME_SETTING_BUFFERING, 2) != JXL_ENC_SUCCESS ||
                  L.EncoderFrameSettingsSetOption(fs, JXL_ENC_FRAME_SETTING_OUTPUT_MODE, 1) != JXL_ENC_SUCCESS))) {
                fail("the frame settings");
                break;
            }
            JxlEncoderOutputProcessor proc{&sink, fs_get, fs_release, fs_seek, fs_final};
            if (L.EncoderSetOutputProcessor(enc, proc) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderSetOutputProcessor");
                break;
            }
            JxlChunkedFrameInputSource in{&src, ts_format, ts_data, ts_ec_format, ts_ec_data, ts_release};
            if (L.EncoderAddChunkedFrame(fs, 1, in) != JXL_ENC_SUCCESS) {
                fail("JxlEncoderAddChunkedFrame");
                break;
            }
            if (src.failed) {
                say(message, message_size, utf8(path) + ": a region could not be given to the encoder (memory)");
                rc = FSS_AO_COPY_E_MEMORY;
                break;
            }
        } while (false);
        L.EncoderDestroy(enc);
        bool ok = rc == FSS_AO_COPY_OK && !sink.failed;
        if (ok) {
            LARGE_INTEGER at;
            at.QuadPart = (LONGLONG)sink.end;
            ok = SetFilePointerEx(sink.f, at, nullptr, FILE_BEGIN) != 0 && SetEndOfFile(sink.f) != 0 &&
                 FlushFileBuffers(sink.f) != 0;
        }
        CloseHandle(sink.f);
        if (!ok) {
            DeleteFileW(path);
            if (rc == FSS_AO_COPY_OK) {
                say(message, message_size, utf8(path) + ": not written (a full disk?)");
                rc = FSS_AO_COPY_E_IO;
            }
            return rc;
        }
        if (bytes) *bytes = (int64_t)sink.end;
        if (stats) {
            stats[0] = (int64_t)src.regions;
            stats[1] = (int64_t)src.most_held;
        }
        return FSS_AO_COPY_OK;
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
}

}  // extern "C"
