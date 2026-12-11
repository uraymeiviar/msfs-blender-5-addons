// fss_dither_package: the occlusion dither's test package for MSFS (occlusion-dither journal, hand-off 2, step 3), and
// the dither measured in the model (finish lines 2 to 4).
//
//   fss_dither_package.exe <out folder> <the E2 overhead ORM png (read only)>
//
// Writes into <out folder>\texture (each PNG 16-bit RGB with a .png.xml of the METAL_ROUGH_AO slot, the overhead's
// flags):
// - FSS_DITHER_SYNTH_ORM.png: a synthetic ORM of 1024 x 1024, eight bands of 128 rows: the occlusion's ramps at 2, 4,
//   7 (the overhead's median) and 16 texels per 8-bit step (triangles between levels 150 and 250, each its own
//   phase), a ramp of 64 texels per step (levels 170 to 186), a radial fall-off of 7 per step, a step edge between two
//   ramps of 32 per step (24 levels high), and checkers of 4 x 4 texel cells (left: levels 200 and 201 exactly,
//   right: 200.2 and 200.45, one level); the roughness (green) a ramp along x, the metal (blue) along y.
// - FSS_DITHER_SYNTH_DITHERED_ORM.png: the same, its occlusion dithered by fss_ao_dither (every texel valid).
// - FSS_DITHER_OVHD_DITHERED_ORM.png: the E2 overhead ORM, its occlusion dithered (every texel valid).
// and <out folder>\report.txt: the model's mips 0 to 2 of each, dithered against raw (fss_ao_dither_model), the
// checks of finish lines 3 and 4. Images are processed here and in the DLL's sources only (journal decision 3).

#include "../fss_ao_copy.h"

#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

namespace {

FILE *g_report = nullptr;

void say(const char *f, ...) {
    va_list a;
    va_start(a, f);
    vprintf(f, a);
    va_end(a);
    if (g_report) {
        va_start(a, f);
        vfprintf(g_report, f, a);
        va_end(a);
    }
}

uint32_t be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

// An image of W x H texels of C uint16 values, row 0 the top (the file's order).
struct Image {
    int64_t W = 0, H = 0, C = 0;
    std::vector<uint16_t> px;
};

bool read_png(const std::wstring &path, Image &img, std::string &err) {
    FILE *f = _wfopen(path.c_str(), L"rb");
    if (!f) {
        err = "cannot open the PNG";
        return false;
    }
    uint8_t h[33];
    const size_t got = fread(h, 1, sizeof(h), f);
    fclose(f);
    if (got != sizeof(h) || std::memcmp(h + 12, "IHDR", 4) != 0) {
        err = "not a PNG";
        return false;
    }
    img.W = be32(h + 16);
    img.H = be32(h + 20);
    const int bits = h[24], ct = h[25];
    img.C = ct == 0 ? 1 : ct == 4 ? 2 : ct == 2 ? 3 : ct == 6 ? 4 : 0;
    if (!img.C || bits != 16) {
        err = "not a 16-bit grey, grey + alpha, RGB or RGBA PNG";
        return false;
    }
    std::vector<uint16_t> rows((size_t)(img.W * img.H * img.C));
    char msg[1024];
    const int32_t r = fss_ao_png_read(path.c_str(), img.W, img.H, img.C, 16, rows.data(), 4, nullptr, msg, sizeof(msg));
    if (r != FSS_AO_COPY_OK) {
        err = msg;
        return false;
    }
    const size_t per_row = (size_t)(img.W * img.C);  // the reader's row 0 is the bottom
    img.px.resize(rows.size());
    for (int64_t y = 0; y < img.H; y++)
        std::memcpy(img.px.data() + (size_t)y * per_row, rows.data() + (size_t)(img.H - 1 - y) * per_row, per_row * 2);
    return true;
}

bool write_png(const std::wstring &path, const Image &img, std::string &err) {
    fss_ao_png_writer *w = nullptr;
    char msg[1024];
    if (fss_ao_png_open(path.c_str(), img.W, img.H, 16, img.C, 4, &w, msg, sizeof(msg)) != FSS_AO_COPY_OK) {
        err = msg;
        return false;
    }
    if (fss_ao_png_write(w, img.px.data(), img.H, msg, sizeof(msg)) != FSS_AO_COPY_OK) {
        fss_ao_png_abort(w);
        err = msg;
        return false;
    }
    if (fss_ao_png_close(w, nullptr, msg, sizeof(msg)) != FSS_AO_COPY_OK) {
        err = msg;
        return false;
    }
    return true;
}

bool write_xml(const std::wstring &path) {
    FILE *f = _wfopen(path.c_str(), L"wb");
    if (!f) return false;
    // the overhead ORM's own configuration (E2's MAT_STD_COCKPIT_OVHD_ORM.png.xml)
    fputs("<BitmapConfiguration><BitmapSlot>MTL_BITMAP_METAL_ROUGH_AO</BitmapSlot><UserFlags Type=\"_DEFAULT\">"
          "+QUALITYHIGH+NOREDUCE+ANISOTROPIC=16</UserFlags><ForceNoAlpha>true</ForceNoAlpha></BitmapConfiguration>",
          f);
    return fclose(f) == 0;
}

inline uint16_t value_of_level(double c) {  // the 16-bit value of a continuous level under the model's curve
    c = std::min(255.0, std::max(0.0, c)) / 255.0;
    return (uint16_t)std::nearbyint(65535.0 * c * c);
}

double triangle(int64_t x, double s, double lo, double hi) {  // lo..hi..lo, s texels per level
    const double span = (hi - lo) * s;
    const double p = std::fmod((double)x, 2 * span);
    return lo + (p < span ? p : 2 * span - p) / s;
}

const int64_t SYN = 1024, BAND = 128;
const char *REGION[8] = {"ramp 2 px/step", "ramp 4 px/step", "ramp 7 px/step", "ramp 16 px/step",
                         "ramp 64 px/step", "radial 7 px/step", "step edge", "checkers"};

Image synth() {
    Image img;
    img.W = img.H = SYN;
    img.C = 3;
    img.px.resize((size_t)(SYN * SYN * 3));
    for (int64_t y = 0; y < SYN; y++)
        for (int64_t x = 0; x < SYN; x++) {
            const int64_t r = y / BAND, ry = y % BAND;
            double c = 0;
            switch (r) {
                case 0: c = triangle(x + 37, 2, 150, 250); break;
                case 1: c = triangle(x + 131, 4, 150, 250); break;
                case 2: c = triangle(x + 263, 7, 150, 250); break;
                case 3: c = triangle(x + 509, 16, 150, 250); break;
                case 4: c = 170 + x / 64.0; break;
                case 5: {
                    const double dx = (double)x - 512, dy = (double)ry - 64;
                    c = std::max(150.0, 250 - std::sqrt(dx * dx + dy * dy) / 7);
                    break;
                }
                case 6: c = x < 512 ? 190 + x / 32.0 : 230 + (x - 512) / 32.0; break;
                default: {
                    const bool odd = ((x / 4) + (ry / 4)) & 1;
                    c = x < 512 ? (odd ? 201.0 : 200.0) : (odd ? 200.45 : 200.2);
                }
            }
            uint16_t *p = &img.px[(size_t)((y * SYN + x) * 3)];
            p[0] = value_of_level(c);
            p[1] = (uint16_t)std::nearbyint(x * 65535.0 / (SYN - 1));
            p[2] = (uint16_t)std::nearbyint(y * 65535.0 / (SYN - 1));
        }
    return img;
}

bool dither(Image &img, int64_t threads, int64_t *counts) {
    return fss_ao_dither(img.px.data(), img.W, img.H, img.C, nullptr, 0, threads, counts) == FSS_AO_COPY_OK;
}

// Rows y0..y1 of an image as an image of their own.
Image rows_of(const Image &img, int64_t y0, int64_t y1) {
    Image r;
    r.W = img.W;
    r.H = y1 - y0;
    r.C = img.C;
    r.px.assign(img.px.begin() + y0 * img.W * img.C, img.px.begin() + y1 * img.W * img.C);
    return r;
}

const int NS = FSS_AO_DITHER_STATS, NM = FSS_AO_DITHER_MIPS + 1;

// The model's comparison; returns whether every dithered figure of finish line 2 is lower and line 3 holds.
bool model(const char *name, const Image &raw, const Image &dit, bool judge2, bool judge3, bool *fl2, bool *fl3) {
    std::vector<double> s((size_t)(NM * NS + 2));
    if (fss_ao_dither_model(raw.px.data(), dit.px.data(), raw.W, raw.H, raw.C, 0, nullptr, 0, 4, s.data()) !=
        FSS_AO_COPY_OK) {
        say("  %s: the model failed\n", name);
        return false;
    }
    say("  %s (%lld x %lld)\n", name, (long long)raw.W, (long long)raw.H);
    say("    mip  longest band raw / dithered   local mean error raw / dithered (mean; max)   levels moved (most)\n");
    bool two = true;
    int lower = 0;
    for (int k = 0; k < NM; k++) {
        const double *m = &s[(size_t)(k * NS)];
        say("    %d    %6.0f / %-6.0f                    %.4f / %.4f  (%.4f / %.4f)          %9.0f (%.0f)\n", k, m[1],
            m[2], m[3], m[4], m[5], m[6], m[9], m[7]);
        lower += (m[2] < m[1]) + (m[4] < m[3]);
        if (!(m[2] < m[1] && m[4] < m[3])) two = false;
    }
    say("    dithered lower in %d of %d figures (longest band, mean error of the local mean, mips 0 to 2)\n", lower,
        2 * NM);
    const bool three = s[0 * NS + 7] <= 1 && s[(size_t)(NM * NS)] == 0;
    say("    other channels' values that differ: %.0f; mip 0 levels moved by more than one: %s\n", s[(size_t)(NM * NS)],
        s[0 * NS + 7] <= 1 ? "none" : "SOME");
    if (judge2) *fl2 = *fl2 && two;
    if (judge3) *fl3 = *fl3 && three;
    return true;
}

}  // namespace

int wmain(int argc, wchar_t **wargv) {
    if (argc != 3) {
        fprintf(stderr, "usage: fss_dither_package <out folder> <overhead ORM png>\n");
        return 2;
    }
    const std::wstring out = wargv[1], ovhd_path = wargv[2];
    const std::wstring tex = out + L"\\texture";
    _wmkdir(out.c_str());
    _wmkdir(tex.c_str());
    g_report = _wfopen((out + L"\\report.txt").c_str(), L"w");
    if (!g_report) {
        fprintf(stderr, "cannot write the report\n");
        return 1;
    }
    std::string err;
    bool ok = true, fl2 = true, fl3 = true, fl4 = true;
    const int64_t all = (int64_t)std::max(1u, std::thread::hardware_concurrency());
    say("fss_dither_package: interface %d, threads 1, 12 and %lld\n\n", FSS_AO_COPY_VERSION, (long long)all);

    // the synthetic ORM
    const Image raw = synth();
    Image dit = raw;
    int64_t cnt[4];
    if (!dither(dit, 12, cnt)) {
        say("the dither failed\n");
        return 1;
    }
    say("synthetic ORM: %lld texels, %lld in a band, %lld values changed, %lld levels changed\n", (long long)cnt[0],
        (long long)cnt[1], (long long)cnt[2], (long long)cnt[3]);
    // finish line 4: the same at 1, 12 and all threads, and again
    for (int64_t t : {int64_t(1), int64_t(12), all, int64_t(12)}) {
        Image again = raw;
        int64_t c2[4];
        const bool same = dither(again, t, c2) && again.px == dit.px && std::equal(c2, c2 + 4, cnt);
        say("  dithered at %lld thread(s): %s\n", (long long)t, same ? "byte for byte the same" : "DIFFERENT");
        fl4 = fl4 && same;
    }
    // the step edge: the texels next to x = 512 within one level of their raw level on each side; the integral checker
    {
        int64_t edge_bad = 0, checker_moved = 0, half_moved = 0;
        auto lev = [](uint16_t v) { return (int)std::floor(255.0 * std::sqrt(v / 65535.0) + 0.5); };
        for (int64_t y = 6 * BAND; y < 7 * BAND; y++)
            for (int64_t x = 508; x < 516; x++) {
                const size_t i = (size_t)((y * SYN + x) * 3);
                if (std::abs(lev(dit.px[i]) - lev(raw.px[i])) > 1) edge_bad++;
            }
        for (int64_t y = 7 * BAND; y < 8 * BAND; y++)
            for (int64_t x = 0; x < SYN; x++) {
                const size_t i = (size_t)((y * SYN + x) * 3);
                if (dit.px[i] != raw.px[i]) (x < 512 ? checker_moved : half_moved)++;
            }
        say("  step edge (columns 508 to 515): %lld texels more than one level from their raw level\n",
            (long long)edge_bad);
        say("  checker of levels 200 and 201: %lld values changed; checker of 200.2 and 200.45: %lld changed\n\n",
            (long long)checker_moved, (long long)half_moved);
        fl3 = fl3 && edge_bad == 0;  // the checkers are shown, not judged
    }
    ok = model("synthetic ORM, all", raw, dit, false, true, &fl2, &fl3) && ok;
    // finish line 2 judged on each ramp (bands 0 to 5) and on the overhead
    for (int r = 0; r < 8; r++)
        ok = model(REGION[r], rows_of(raw, r * BAND, (r + 1) * BAND), rows_of(dit, r * BAND, (r + 1) * BAND), r < 6,
                   false, &fl2, &fl3) && ok;
    if (!write_png(tex + L"\\FSS_DITHER_SYNTH_ORM.png", raw, err) ||
        !write_png(tex + L"\\FSS_DITHER_SYNTH_DITHERED_ORM.png", dit, err)) {
        say("cannot write: %s\n", err.c_str());
        return 1;
    }

    // the E2 overhead ORM
    Image ovhd;
    if (!read_png(ovhd_path, ovhd, err)) {
        say("the overhead ORM: %s\n", err.c_str());
        return 1;
    }
    Image odit = ovhd;
    if (fss_ao_dither(odit.px.data(), odit.W, odit.H, odit.C, nullptr, 0, 12, cnt) != FSS_AO_COPY_OK) {
        say("the dither failed\n");
        return 1;
    }
    say("\noverhead ORM: %lld texels, %lld in a band, %lld values changed, %lld levels changed\n", (long long)cnt[0],
        (long long)cnt[1], (long long)cnt[2], (long long)cnt[3]);
    for (int64_t t : {int64_t(1), all}) {
        Image again = ovhd;
        const bool same = fss_ao_dither(again.px.data(), again.W, again.H, again.C, nullptr, 0, t, nullptr) ==
                              FSS_AO_COPY_OK && again.px == odit.px;
        say("  dithered at %lld thread(s): %s\n", (long long)t, same ? "byte for byte the same" : "DIFFERENT");
        fl4 = fl4 && same;
    }
    ok = model("overhead ORM", ovhd, odit, true, true, &fl2, &fl3) && ok;
    if (!write_png(tex + L"\\FSS_DITHER_OVHD_DITHERED_ORM.png", odit, err)) {
        say("cannot write: %s\n", err.c_str());
        return 1;
    }
    for (const wchar_t *n :
         {L"FSS_DITHER_SYNTH_ORM", L"FSS_DITHER_SYNTH_DITHERED_ORM", L"FSS_DITHER_OVHD_DITHERED_ORM"})
        if (!write_xml(tex + L"\\" + n + L".png.xml")) {
            say("cannot write the XML\n");
            return 1;
        }
    say("\nfinish line 2 (each dithered figure lower, each synthetic ramp and the overhead): %s\n",
        fl2 ? "MET" : "NOT MET");
    say("finish line 3 (within one level, other channels, step edge): %s\n", fl3 ? "MET" : "NOT MET");
    say("finish line 4 (1, 12, all threads, a second run): %s\n", fl4 ? "MET" : "NOT MET");
    fclose(g_report);
    return ok ? 0 : 1;
}
