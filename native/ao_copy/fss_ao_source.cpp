// fss_ao_source: To Master from a source (see fss_ao_copy.h, interface version 15; bake panel journal, hand-off 3c):
// the texel work that fss_blender_tools/ao_bake_source.py did in numpy until 0.192.0. Each texel of a window takes
// its sources at its centre (the corner values interpolated with its barycentric weights, a texture read bilinearly
// with Repeat, the component picked, the sRGB encode of a vertex colour), quantized into the master's images; and
// Blend with Master's four methods per texel.
//
// Every formula is the Python code's, with the same float64 operations in the same order (/fp:precise, no FMA), so the
// masters are byte for byte 0.192.0's: np.einsum('nk,nkd->nd') is (p0 + p1) + p2 (README, Rules), np.power is the
// process's C runtime pow (ucrtbase.dll, loaded for the call as fss_ao_occlusion does), np.round is round half to
// even. Threads split rows or texels, never one value, so the results do not depend on the thread count.

#include "fss_ao_copy.h"

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include <algorithm>
#include <atomic>
#include <cfloat>
#include <cmath>
#include <new>
#include <thread>
#include <vector>

namespace {

const int64_t WINDOW_ROWS = 4;      // window rows per job
const int64_t BLEND_PER = 1 << 16;  // texels per job of a blend

typedef double (*pow_fn)(double, double);

// numpy's np.power on float64: the C runtime's pow of the process (ucrtbase.dll); the static runtime's can differ in
// the last bit (fss_ao_copy.cpp, CrtPow)
struct CrtPow {
    HMODULE lib = nullptr;
    pow_fn fn = nullptr;
    CrtPow() {
        lib = LoadLibraryExW(L"ucrtbase.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (lib) fn = reinterpret_cast<pow_fn>(reinterpret_cast<void *>(GetProcAddress(lib, "pow")));
    }
    ~CrtPow() {
        if (lib) FreeLibrary(lib);
    }
    CrtPow(const CrtPow &) = delete;
    CrtPow &operator=(const CrtPow &) = delete;
};

// numpy 2.3's np.clip(x, 0, 1) on float64: NaN propagates, a value equal to a bound kept
inline double np_max(double a, double b) { return (a != a) ? a : (a >= b ? a : b); }
inline double np_min(double a, double b) { return (a != a) ? a : (a <= b ? a : b); }
// (strict comparisons: a value equal to a bound, -0.0 too, is returned as it is, as numpy keeps it)
inline double clip01(double x) {
    if (x != x) return x;
    if (x < 0.0) return 0.0;
    if (x > 1.0) return 1.0;
    return x;
}

// ao_bake_core.quantize16: np.round(np.clip(x, 0, 1) * 65535).astype(np.uint16); NaN gives 0 (the x86-64 cast)
inline uint16_t quantize16(double x) {
    const double r = std::nearbyint(clip01(x) * 65535.0);
    if (r != r) return 0;
    return (uint16_t)(int32_t)r;
}

// ao_bake_core.srgb_encode and srgb_decode of one value
inline double srgb_encode(double v, pow_fn cpow) {
    const double x = clip01(v);
    return x <= 0.0031308 ? x * 12.92 : 1.055 * cpow(x, 1.0 / 2.4) - 0.055;
}
inline double srgb_decode(double v, pow_fn cpow) {
    const double x = clip01(v);
    return x <= 0.04045 ? x / 12.92 : cpow((x + 0.055) / 1.055, 2.4);
}

// np.nan_to_num of float64: NaN 0, +-inf the largest finite doubles
inline double nan_to_num(double x) {
    if (x != x) return 0.0;
    if (x == HUGE_VAL) return DBL_MAX;
    if (x == -HUGE_VAL) return -DBL_MAX;
    return x;
}

// numpy's float64 -> int64 cast on x86-64 (cvttsd2si): truncation, NaN and out-of-range values give INT64_MIN
inline int64_t to_i64(double x) {
    if (!(x >= -9223372036854775808.0 && x < 9223372036854775808.0)) return INT64_MIN;
    return (int64_t)x;
}

// np.mod of int64 by a positive int64: the result in 0..n-1
inline int64_t mod_n(int64_t a, int64_t n) {
    int64_t r = a % n;
    return r < 0 ? r + n : r;
}

// ao_bake_core.barycentric_many of one point in the triangle uv (3 x 2)
inline void barycentric(double px, double py, const double *uv, double wts[3]) {
    const double ax = uv[0], ay = uv[1];
    const double v0x = uv[2] - ax, v0y = uv[3] - ay;
    const double v1x = uv[4] - ax, v1y = uv[5] - ay;
    const double d = v0x * v1y - v0y * v1x;
    const double wx = px - ax, wy = py - ay;
    const double l1 = (wx * v1y - wy * v1x) / d;
    const double l2 = (v0x * wy - v0y * wx) / d;
    wts[0] = 1.0 - l1 - l2;
    wts[1] = l1;
    wts[2] = l2;
}

// A texture's component c of texel (x, y) in float64, as read_texture gives it
inline double texel(const fss_ao_texture &t, int64_t y, int64_t x, int64_t c) {
    const int64_t i = (y * t.W + x) * t.stride + t.map[c];
    if (t.type == 0) return (double)static_cast<const uint16_t *>(t.pixels)[i] / t.divisor;
    return (double)static_cast<const float *>(t.pixels)[i];
}

// ao_bake_source.sample of the components want[0..n) at one UV (bilinear, texel centres at (i + 0.5) / size, Repeat)
inline void sample(const fss_ao_texture &t, double u, double v, const int64_t *want, int64_t n, double *out) {
    const double x = u * (double)t.W - 0.5;
    const double y = v * (double)t.H - 0.5;
    const double fx0 = std::floor(x), fy0 = std::floor(y);
    const double fx = x - fx0, fy = y - fy0;
    const int64_t x0 = to_i64(fx0), y0 = to_i64(fy0);
    const int64_t xa = mod_n(x0, t.W), xb = mod_n(x0 + 1, t.W);
    const int64_t ya = mod_n(y0, t.H), yb = mod_n(y0 + 1, t.H);
    const double w00 = (1 - fx) * (1 - fy), w01 = fx * (1 - fy), w10 = (1 - fx) * fy, w11 = fx * fy;
    for (int64_t k = 0; k < n; k++) {
        const int64_t c = want[k];
        out[k] = ((w00 * texel(t, ya, xa, c) + w01 * texel(t, ya, xb, c)) + w10 * texel(t, yb, xa, c)) +
                 w11 * texel(t, yb, xb, c);
    }
}

// ao_bake_source.pick: which of C components a layer takes (n_out of them; -1: the value 1, a missing alpha)
inline void pick(int64_t C, int64_t comp, int64_t n_out, int64_t want[3]) {
    if (comp < 0) {  // a colour layer: RGB, a grey texture's grey three times
        for (int64_t k = 0; k < n_out; k++) want[k] = C >= 3 ? k : 0;
        return;
    }
    if (comp == 3)
        want[0] = (C == 2 || C == 4) ? C - 1 : -1;
    else
        want[0] = C <= 2 ? 0 : comp;
}

// One source's values (n_out) at a master triangle tri with the corner weights wts (NaN already replaced)
inline void source_values(const fss_ao_source &s, int64_t tri, const double wts[3], pow_fn cpow, double out[3]) {
    if (s.kind == 0) {
        for (int64_t k = 0; k < s.n_out; k++) out[k] = s.value[k];
        return;
    }
    const double *c = s.corners + tri * 3 * s.D;
    double v[4] = {0.0, 0.0, 0.0, 0.0};
    for (int64_t d = 0; d < s.D && d < 4; d++)  // np.einsum('nk,nkd->nd'): (p0 + p1) + p2
        v[d] = (wts[0] * c[d] + wts[1] * c[s.D + d]) + wts[2] * c[2 * s.D + d];
    int64_t want[3];
    if (s.kind == 1) {
        pick(s.D, s.comp, s.n_out, want);
        for (int64_t k = 0; k < s.n_out; k++) {
            const double x = want[k] < 0 ? 1.0 : v[want[k]];
            out[k] = s.srgb ? srgb_encode(x, cpow) : clip01(x);
        }
        return;
    }
    const fss_ao_texture &t = s.tex[s.tex_of[tri]];
    pick(t.C, s.comp, s.n_out, want);
    int64_t read[3], nr = 0;
    for (int64_t k = 0; k < s.n_out; k++)
        if (want[k] >= 0) read[nr++] = want[k];
    double got[3] = {0.0, 0.0, 0.0};
    sample(t, v[0], v[1], read, nr, got);
    for (int64_t k = 0, r = 0; k < s.n_out; k++) out[k] = clip01(want[k] < 0 ? 1.0 : got[r++]);
}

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

bool source_ok(const fss_ao_source &s) {
    if (s.n_out != 1 && s.n_out != 3) return false;
    if (s.n_out == 1 ? (s.comp < 0 || s.comp > 3) : s.comp != -1) return false;
    if (s.kind == 0) return s.value != nullptr;
    if (s.kind != 1 && s.kind != 2) return false;
    if (!s.corners || s.n_tris < 0 || s.D < 1 || s.D > 4) return false;
    if (s.kind == 1) return true;
    if (s.D < 2 || !s.tex || s.n_tex < 1 || !s.tex_of) return false;
    for (int64_t i = 0; i < s.n_tex; i++) {
        const fss_ao_texture &t = s.tex[i];
        if (!t.pixels || (t.type != 0 && t.type != 1) || t.W < 1 || t.H < 1 || t.C < 1 || t.C > 4 || t.stride < 1)
            return false;
        if (t.type == 0 && !(t.divisor > 0.0)) return false;
        for (int64_t c = 0; c < t.C; c++)
            if (t.map[c] < 0 || t.map[c] >= t.stride) return false;
    }
    for (int64_t i = 0; i < s.n_tris; i++)
        if (s.tex_of[i] < 0 || s.tex_of[i] >= s.n_tex) return false;
    return true;
}

}  // namespace

extern "C" {

FSS_AO_COPY_API int32_t fss_ao_source_window(const fss_ao_source *sources, int64_t n_sources, int64_t x0, int64_t y0,
                                             int64_t w, int64_t h, const int64_t *core_own, const int64_t *core_sel,
                                             const double *core_uv, const int64_t *core_tri, int64_t n_core,
                                             const int64_t *skirt_own, const int64_t *skirt_sel,
                                             const double *skirt_uv, const int64_t *skirt_src, const double *skirt_w,
                                             int64_t n_skirt, const uint8_t *skirt_ok, uint16_t *const *values,
                                             uint8_t *const *baked, int64_t stride, int64_t threads, int64_t *counts) {
    if (n_sources < 1 || !sources || w < 0 || h < 0 || stride < w || threads < 1 || threads > 1024 || !values ||
        !baked)
        return FSS_AO_COPY_E_ARGS;
    if (core_own && (!core_sel || !core_uv || !core_tri || n_core < 0)) return FSS_AO_COPY_E_ARGS;
    if (skirt_own && (!skirt_sel || !skirt_uv || !skirt_src || !skirt_w || !skirt_ok || n_skirt < 0))
        return FSS_AO_COPY_E_ARGS;
    int64_t n_out = 0;
    for (int64_t i = 0; i < n_sources; i++) {
        if (!source_ok(sources[i])) return FSS_AO_COPY_E_ARGS;
        n_out += sources[i].n_out;
    }
    for (int64_t j = 0; j < n_out; j++)
        if (!values[j] || !baked[j]) return FSS_AO_COPY_E_ARGS;
    if (counts) counts[0] = counts[1] = 0;
    if (w == 0 || h == 0) return FSS_AO_COPY_OK;
    try {
        const CrtPow crt;
        if (!crt.fn) return FSS_AO_COPY_E_LIBRARY;
        const pow_fn cpow = crt.fn;
        std::atomic<int64_t> n_core_px(0), n_skirt_px(0);
        // a texel's triangle out of range of a source's corners: an argument error, found before anything is written
        std::atomic<int32_t> bad(0);
        const int32_t rc = parallel_jobs(h, WINDOW_ROWS, threads, [&](int64_t r0, int64_t r1) {
            int64_t nc = 0, ns = 0;
            double wts[3] = {0.0, 0.0, 0.0}, vals[3] = {0.0, 0.0, 0.0};
            for (int64_t iy = r0; iy < r1; iy++) {
                for (int64_t ix = 0; ix < w; ix++) {
                    const int64_t i = iy * w + ix;
                    int64_t tri = -1;
                    const double px = (double)(ix + x0) + 0.5, py = (double)(iy + y0) + 0.5;
                    const int64_t oc = core_own ? core_own[i] : -1;
                    if (oc >= 0) {
                        const int64_t t = core_sel[oc];
                        if (t < 0 || t >= n_core) {
                            bad.store(1);
                            continue;
                        }
                        barycentric(px, py, core_uv + 6 * t, wts);
                        tri = core_tri[t];
                        nc++;
                    } else if (skirt_own && skirt_own[i] >= 0 && skirt_ok[i]) {
                        const int64_t s = skirt_sel[skirt_own[i]];
                        if (s < 0 || s >= n_skirt) {
                            bad.store(1);
                            continue;
                        }
                        double b[3];
                        barycentric(px, py, skirt_uv + 6 * s, b);
                        const double *B = skirt_w + 9 * s;
                        for (int j = 0; j < 3; j++)  // np.einsum('nk,nkj->nj'): (p0 + p1) + p2
                            wts[j] = (b[0] * B[j] + b[1] * B[3 + j]) + b[2] * B[6 + j];
                        tri = skirt_src[s];
                        ns++;
                    } else {
                        continue;
                    }
                    for (int j = 0; j < 3; j++) wts[j] = nan_to_num(wts[j]);
                    int64_t j = 0;
                    for (int64_t k = 0; k < n_sources; k++) {
                        const fss_ao_source &s = sources[k];
                        if (s.kind != 0 && (tri < 0 || tri >= s.n_tris)) {
                            bad.store(1);
                            j += s.n_out;
                            continue;
                        }
                        source_values(s, tri, wts, cpow, vals);
                        for (int64_t c = 0; c < s.n_out; c++, j++) {
                            values[j][iy * stride + ix] = quantize16(vals[c]);
                            baked[j][iy * stride + ix] = 1;
                        }
                    }
                }
            }
            n_core_px += nc;
            n_skirt_px += ns;
        });
        if (rc != FSS_AO_COPY_OK) return rc;
        if (bad.load()) return FSS_AO_COPY_E_ARGS;
        if (counts) {
            counts[0] = n_core_px.load();
            counts[1] = n_skirt_px.load();
        }
        return FSS_AO_COPY_OK;
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
}

FSS_AO_COPY_API int32_t fss_ao_source_blend(const uint16_t *old, const uint16_t *src, const int32_t *code, int64_t n,
                                            int64_t mode, double weight, int64_t srgb, int64_t threads,
                                            uint16_t *out) {
    if (n < 0 || mode < 0 || mode > 3 || threads < 1 || threads > 1024) return FSS_AO_COPY_E_ARGS;
    if (n == 0) return FSS_AO_COPY_OK;
    if (!old || !src || !code || !out) return FSS_AO_COPY_E_ARGS;
    try {
        const CrtPow crt;
        if (!crt.fn) return FSS_AO_COPY_E_LIBRARY;
        const pow_fn cpow = crt.fn;
        const double keep = 1.0 - weight;
        const bool lin = srgb != 0 && mode >= 2;
        return parallel_jobs(n, BLEND_PER, threads, [&](int64_t b0, int64_t b1) {
            for (int64_t i = b0; i < b1; i++) {
                const uint16_t o = old[i];
                if ((code[i] & 1) == 0) {
                    out[i] = o;
                    continue;
                }
                double a = (double)o / 65535.0, b = (double)src[i] / 65535.0, r;
                if (mode == 0) {
                    r = np_max(a, b);
                } else if (mode == 1) {
                    r = np_min(a, b);
                } else {
                    if (lin) {
                        a = srgb_decode(a, cpow);
                        b = srgb_decode(b, cpow);
                    }
                    r = mode == 2 ? a * b : a * keep + b * weight;
                    if (lin) r = srgb_encode(r, cpow);
                }
                out[i] = quantize16(r);
            }
        });
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
}

FSS_AO_COPY_API int32_t fss_ao_source_srgb(const double *in, int64_t n, int64_t direction, double *out) {
    if (n < 0 || (n > 0 && (!in || !out)) || (direction != 0 && direction != 1)) return FSS_AO_COPY_E_ARGS;
    const CrtPow crt;
    if (!crt.fn) return FSS_AO_COPY_E_LIBRARY;
    for (int64_t i = 0; i < n; i++) out[i] = direction == 0 ? srgb_encode(in[i], crt.fn) : srgb_decode(in[i], crt.fn);
    return FSS_AO_COPY_OK;
}

}  // extern "C"
