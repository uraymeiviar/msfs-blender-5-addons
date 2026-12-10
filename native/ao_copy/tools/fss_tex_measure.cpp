// fss_tex_measure: MSFS 2024's texture conversion measured from 16-bit PNGs and the KTX2 files its package build made
// of them (occlusion-dither journal, hand-off 1, steps 2 and 3; finish lines 2, 3 and 4).
//
//   fss_tex_measure.exe <out folder> <curve csv> <name> <kind> <png> <ktx2> [<name> <kind> <png> <ktx2> ...]
//
// kind: the slot's channels, ORM (MTL_BITMAP_METAL_ROUGH_AO: occlusion, roughness, metal) or ALBEDO (a colour slot).
// Writes <out folder>/report.txt, <out folder>/<name>_levels.csv (per channel and mip level, each range of 16-bit input
// values against the 8-bit levels it came out as) and the curve table <curve csv> (per kind and channel, every 8-bit
// level with the 16-bit inputs that came out as it and the input value of its step).
//
// The method:
// - Each KTX2 is decoded with fss_ao_bc7 (checked against the GPU by fss_bc7_d3d_check), its mips 0 to 4.
// - The curve of a kind and channel: the monotone (non-decreasing) map from 16-bit input to 8-bit level that gives
//   the most texels of mip 0 exactly (an exact dynamic programme over the input values present), pooled over the pairs
//   of that kind. A step's input lies between the last input present below it and the first at or above it.
// - Named curves (linear, sRGB, a power) are tested against those steps: a curve fits a step when its own step lies
//   inside the measured bracket. A pair's shares are also given under the curve pooled from the OTHER pairs of its kind
//   (leave one out), so they are not judged by a curve made from themselves.
// - The named curve of a kind and channel: the one of linear, sRGB, square root and a fitted power that gives the most
//   texels of mip 0 exactly (a later one only when it gives 0.05 % more); for it, the misses by the position in the
//   step and, for inputs of few values, each value with the levels it came out as.
// - Mips 1 to 4 against models of how they were made from the 16-bit input (box averages before or after the curve, an
//   8-bit chain, a [1 3 3 1] filter, averages in sRGB-linear space, the chain of the compressed mip 0), and against
//   filters (box, triangle, Kaiser, Lanczos, Mitchell, Catmull-Rom; clamped or wrapped) applied level by level to the
//   16-bit input, then the named curve; split into flat texels (the box model's levels within one level over 3 x 3)
//   and the others, mip 0 split the same way.
// - The occlusion's steps on ORM textures: the curve's step size in linear occlusion from 0.5 to 1.0, and the widths
//   of the bands (runs of one 8-bit level between two one-level steps on smooth surfaces) in texels.
// Single-threaded on purpose (other jobs share the PC).

#include "../fss_ao_bc7.h"
#include "../fss_ao_copy.h"
#include "../fss_ao_ktx2.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <vector>

using namespace fss_tex;

namespace {

const int MAX_MIP = 4;  // mips measured: 0 to 4
const int SMOOTH = 512;  // a neighbour step of at most this (16-bit units, 0.78 %) lies on a smooth surface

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

struct Image16 {
    int W = 0, H = 0, C = 0, bits = 0;
    std::vector<uint16_t> px;  // the top row first
    uint16_t at(int x, int y, int c) const { return px[((size_t)y * W + x) * C + c]; }
};

bool read_png(const std::wstring &path, Image16 &img, std::string &err) {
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
    img.W = (int)be32(h + 16);
    img.H = (int)be32(h + 20);
    img.bits = h[24];
    const int ct = h[25];
    img.C = ct == 0 ? 1 : ct == 4 ? 2 : ct == 2 ? 3 : ct == 6 ? 4 : 0;
    if (!img.C) {
        err = "PNG colour type not read here";
        return false;
    }
    std::vector<uint16_t> rows((size_t)img.W * img.H * img.C);
    char msg[1024];
    const int32_t r = fss_ao_png_read(path.c_str(), img.W, img.H, img.C, img.bits, rows.data(), 1, nullptr, msg,
                                      sizeof(msg));
    if (r != FSS_AO_COPY_OK) {
        err = msg;
        return false;
    }
    // fss_ao_png_read puts row 0 at the bottom; here the top row comes first, as in the KTX2
    const size_t per_row = (size_t)img.W * img.C;
    img.px.resize(rows.size());
    for (int y = 0; y < img.H; y++)
        std::memcpy(img.px.data() + (size_t)y * per_row, rows.data() + (size_t)(img.H - 1 - y) * per_row,
                    per_row * 2);
    if (img.bits == 8)
        for (auto &v : img.px) v = (uint16_t)(v * 257);
    return true;
}

struct Pair {
    std::string name, kind;
    std::wstring png, ktx;
    std::string png_a, ktx_a;
};

struct Loaded {
    Image16 in;
    Ktx2 ktx;
    int mips = 0;                                  // decoded levels
    std::vector<std::vector<uint8_t>> rgba;        // per level, w x h x 4, the top row first
    std::vector<std::array<uint64_t, 9>> modes;    // per level, blocks of each BC7 mode
    double flip_err = 0, keep_err = 0;             // mean |decoded - linear(input)| of channel 0 per orientation
};

bool load(const Pair &p, Loaded &L, std::string &err) {
    if (!read_png(p.png, L.in, err)) return false;
    if (!ktx2_read(p.ktx, L.ktx, err)) return false;
    if (L.ktx.vk_format != 145 && L.ktx.vk_format != 146) {
        err = "KTX2 not BC7 (vkFormat " + std::to_string(L.ktx.vk_format) + ")";
        return false;
    }
    if (L.ktx.supercompression != 0) {
        err = "KTX2 supercompressed";
        return false;
    }
    if ((int)L.ktx.width != L.in.W || (int)L.ktx.height != L.in.H) {
        err = "KTX2 size differs from the PNG's";
        return false;
    }
    L.mips = std::min<int>(MAX_MIP + 1, (int)L.ktx.levels.size());
    for (int k = 0; k < L.mips; k++) {
        const Ktx2Level &lv = L.ktx.levels[k];
        if (lv.length != bc7_level_bytes(lv.width, lv.height)) {
            err = "KTX2 level " + std::to_string(k) + " is not one BC7 image of its size";
            return false;
        }
        std::vector<uint8_t> img((size_t)lv.width * lv.height * 4);
        std::array<uint64_t, 9> m{};
        bc7_decode_image(L.ktx.level_data(k), lv.width, lv.height, img.data(), m.data());
        L.rgba.push_back(std::move(img));
        L.modes.push_back(m);
    }
    // orientation: the PNG's top row should be the KTX2's top row; checked by the mean difference under a linear map
    const auto &m0 = L.rgba[0];
    double keep = 0, flip = 0;
    for (int y = 0; y < L.in.H; y++)
        for (int x = 0; x < L.in.W; x++) {
            const double d = m0[((size_t)y * L.in.W + x) * 4];
            keep += std::fabs(d - L.in.at(x, y, 0) / 257.0);
            flip += std::fabs(d - L.in.at(x, L.in.H - 1 - y, 0) / 257.0);
        }
    const double n = (double)L.in.W * L.in.H;
    L.keep_err = keep / n;
    L.flip_err = flip / n;
    if (L.flip_err < L.keep_err) {
        err = "the KTX2 is upside down against the PNG (not expected; not handled)";
        return false;
    }
    return true;
}

// ---- the joint histogram of mip 0 and the curve ------------------------------------------------------------------

struct Entry {
    uint16_t v;
    uint8_t level;
    uint32_t n;
};
typedef std::vector<Entry> Sparse;  // sorted by v, then level

Sparse histogram(const Loaded &L, int c) {
    std::vector<uint32_t> dense((size_t)65536 * 256, 0);
    const auto &m0 = L.rgba[0];
    for (int y = 0; y < L.in.H; y++)
        for (int x = 0; x < L.in.W; x++)
            dense[(size_t)L.in.at(x, y, c) * 256 + m0[((size_t)y * L.in.W + x) * 4 + c]]++;
    Sparse s;
    for (size_t i = 0; i < dense.size(); i++)
        if (dense[i]) s.push_back({(uint16_t)(i >> 8), (uint8_t)(i & 255), dense[i]});
    return s;
}

struct Table {
    bool valid = false;
    int pairs = 0;
    uint64_t texels = 0, exact = 0;  // texels pooled, of them given exactly by the table
    int64_t cost_down = 0;           // texels missed by the best non-increasing map (should be far worse)
    std::vector<int16_t> level_of;   // per input value present, its level (-1: not present)
    // per level L (1..255): the step into L lies in (lo, hi]: lo the last input present below L, hi the first at or
    // above it (-1 / 65536: none)
    std::array<int, 256> lo{}, hi{};
    std::array<int, 256> first{}, last{};  // inputs present at the level (-1: none)
    std::array<uint64_t, 256> count{}, count_exact{};
    std::vector<std::pair<double, double>> knots;  // (step input mid, L - 0.5) of the known steps, ascending
    bool known(int L) const { return L >= 1 && L <= 255 && lo[L] >= 0 && hi[L] <= 65535; }
    double mid(int L) const { return 0.5 * (lo[L] + hi[L]); }
};

Table build_table(const std::vector<const Sparse *> &parts) {
    Table t;
    t.pairs = (int)parts.size();
    // pooled counts per input value
    std::map<uint16_t, std::array<uint32_t, 256>> pooled;
    for (const Sparse *s : parts)
        for (const Entry &e : *s) {
            auto it = pooled.find(e.v);
            if (it == pooled.end()) it = pooled.emplace(e.v, std::array<uint32_t, 256>{}).first;
            it->second[e.level] += e.n;
        }
    if (pooled.empty()) return t;
    std::vector<uint16_t> V;
    std::vector<const std::array<uint32_t, 256> *> cnt;
    std::vector<uint64_t> tot;
    for (auto &kv : pooled) {
        V.push_back(kv.first);
        cnt.push_back(&kv.second);
        uint64_t s = 0;
        for (uint32_t n : kv.second) s += n;
        tot.push_back(s);
        t.texels += s;
    }
    const size_t N = V.size();
    // the monotone map with the fewest texels missed: best[L] over the inputs so far, the choice kept for the
    // backtrack; once non-decreasing, once non-increasing (the latter only as a check of the direction)
    std::vector<uint8_t> choice(N * 256);
    int64_t cost_dir[2];
    std::vector<int16_t> levels_dir[2];
    for (int dir = 0; dir < 2; dir++) {
        std::vector<int64_t> best(256), nb(256);
        for (int L = 0; L < 256; L++) best[L] = (int64_t)tot[0] - (*cnt[0])[L];
        for (size_t i = 1; i < N; i++) {
            int64_t pm = INT64_MAX;
            int arg = 0;
            if (dir == 0) {
                for (int L = 0; L < 256; L++) {
                    if (best[L] < pm) pm = best[L], arg = L;
                    nb[L] = pm + (int64_t)tot[i] - (*cnt[i])[L];
                    choice[i * 256 + L] = (uint8_t)arg;
                }
            } else {
                for (int L = 255; L >= 0; L--) {
                    if (best[L] < pm) pm = best[L], arg = L;
                    nb[L] = pm + (int64_t)tot[i] - (*cnt[i])[L];
                    choice[i * 256 + L] = (uint8_t)arg;
                }
            }
            best.swap(nb);
        }
        int Lb = 0;
        for (int L = 1; L < 256; L++)
            if (best[L] < best[Lb]) Lb = L;
        cost_dir[dir] = best[Lb];
        std::vector<int16_t> lv(N);
        for (size_t i = N; i-- > 0;) {
            lv[i] = (int16_t)Lb;
            if (i) Lb = choice[i * 256 + Lb];
        }
        levels_dir[dir] = lv;
    }
    t.cost_down = cost_dir[1];
    const std::vector<int16_t> &lv = levels_dir[0];
    t.exact = t.texels - (uint64_t)cost_dir[0];
    t.level_of.assign(65536, -1);
    t.first.fill(-1);
    t.last.fill(-1);
    for (size_t i = 0; i < N; i++) {
        const int L = lv[i];
        t.level_of[V[i]] = (int16_t)L;
        if (t.first[L] < 0) t.first[L] = V[i];
        t.last[L] = V[i];
        t.count[L] += tot[i];
        t.count_exact[L] += (*cnt[i])[L];
    }
    for (int L = 1; L < 256; L++) {
        t.lo[L] = -1;
        t.hi[L] = 65536;
        for (size_t i = 0; i < N; i++) {
            if (lv[i] < L)
                t.lo[L] = V[i];
            else {
                t.hi[L] = V[i];
                break;
            }
        }
    }
    for (int L = 1; L < 256; L++)
        if (t.known(L)) t.knots.push_back({t.mid(L), L - 0.5});
    t.valid = true;
    return t;
}

// ---- curves ------------------------------------------------------------------------------------------------------

double srgb_oetf(double x) {  // linear to sRGB
    return x <= 0.0031308 ? 12.92 * x : 1.055 * std::pow(x, 1 / 2.4) - 0.055;
}
double srgb_eotf(double e) {  // sRGB to linear
    return e <= 0.04045 ? e / 12.92 : std::pow((e + 0.055) / 1.055, 2.4);
}

struct Named {
    std::string name;
    int kind;  // 0 linear, 1 sRGB encode, 2 sRGB decode, 3 power 1/gamma
    double gamma = 1;
    bool floor_ = false;  // truncate in place of rounding
    double enc(double v16) const {  // 0..255, continuous
        const double x = std::min(1.0, std::max(0.0, v16 / 65535.0));
        double e = x;
        if (kind == 1) e = srgb_oetf(x);
        if (kind == 2) e = srgb_eotf(x);
        if (kind == 3) e = std::pow(x, 1 / gamma);
        return 255 * e;
    }
    int level(double v16) const {
        const double e = enc(v16);
        return std::min(255, std::max(0, (int)std::floor(floor_ ? e + 1e-9 : e + 0.5)));
    }
};

// A curve given by a table's known steps (piecewise linear through (step input, L - 0.5)), a named curve outside.
struct Curve {
    const Table *t = nullptr;
    Named fallback;
    double enc(double v) const {
        const auto &k = t->knots;
        if (k.size() < 2 || v < k.front().first || v >= k.back().first) return fallback.enc(v);
        size_t i = (size_t)(std::upper_bound(k.begin(), k.end(), std::make_pair(v, 1e9)) - k.begin()) - 1;
        while (i + 1 < k.size() && k[i + 1].first <= k[i].first) i++;
        const double x0 = k[i].first, x1 = k[i + 1].first;
        if (x1 <= x0) return k[i].second;
        // within a step's interval the level is constant: L - 0.5 at its step, below L + 0.5 at the next
        return k[i].second + (k[i + 1].second - k[i].second) * (v - x0) / (x1 - x0) * (1 - 1e-12);
    }
    int level(double v) const {
        const auto &k = t->knots;
        if (k.size() < 2 || v < k.front().first || v >= k.back().first) return fallback.level(v);
        // the last known step at or below v
        size_t i = (size_t)(std::upper_bound(k.begin(), k.end(), std::make_pair(v, 1e9)) - k.begin()) - 1;
        return (int)(k[i].second + 0.5);
    }
};

// How a named curve fits a table's steps: steps inside the bracket, mean and largest distance of its step to the
// bracket's middle (16-bit units).
struct Fit {
    int steps = 0, inside = 0;
    double mean_dev = 0, max_dev = 0;
};

// the first input value at or above which a named curve gives level L or more
double named_step(const Named &n, int L) {
    double e = n.floor_ ? (double)L / 255 : (L - 0.5) / 255;
    double x;
    if (n.kind == 0)
        x = e;
    else if (n.kind == 1)
        x = srgb_eotf(e);
    else if (n.kind == 2)
        x = srgb_oetf(e);
    else
        x = std::pow(e, n.gamma);
    return x * 65535;
}

Fit fit(const Named &n, const Table &t) {
    Fit f;
    for (int L = 1; L < 256; L++) {
        if (!t.known(L)) continue;
        const double s = std::ceil(named_step(n, L) - 1e-9);  // first integer input at level >= L
        f.steps++;
        if (s > t.lo[L] && s <= t.hi[L]) f.inside++;
        const double d = std::fabs(named_step(n, L) - t.mid(L));
        f.mean_dev += d;
        f.max_dev = std::max(f.max_dev, d);
    }
    if (f.steps) f.mean_dev /= f.steps;
    return f;
}

Named best_power(const Table &t, bool floor_) {
    Named best{"power", 3, 1, floor_};
    Fit bf = fit(best, t);
    for (double g = 0.25; g <= 4.0; g += 0.0005) {
        Named n{"power", 3, g, floor_};
        Fit f = fit(n, t);
        if (f.inside > bf.inside || (f.inside == bf.inside && f.mean_dev < bf.mean_dev)) best = n, bf = f;
    }
    char buf[64];
    snprintf(buf, sizeof(buf), "power 1/%.4f%s", best.gamma, floor_ ? " (floor)" : "");
    best.name = buf;
    return best;
}

// ---- shares --------------------------------------------------------------------------------------------------------

struct Share {
    uint64_t n = 0, exact = 0, one = 0, more = 0;
    std::array<uint64_t, 9> diff{};  // decoded - model, -4..+4 (clamped)
    void add(int decoded, int model) {
        const int d = decoded - model;
        n++;
        if (d == 0)
            exact++;
        else if (d == 1 || d == -1)
            one++;
        else
            more++;
        diff[std::min(8, std::max(0, d + 4))]++;
    }
    std::string str() const {
        char b[160];
        snprintf(b, sizeof(b), "exact %7.3f %%  off by one %7.3f %%  more %7.3f %%", 100.0 * exact / std::max<uint64_t>(1, n),
                 100.0 * one / std::max<uint64_t>(1, n), 100.0 * more / std::max<uint64_t>(1, n));
        return b;
    }
};

// ---- mips ----------------------------------------------------------------------------------------------------------

struct Plane {
    int w = 0, h = 0;
    std::vector<double> v;
    double at(int x, int y) const { return v[(size_t)y * w + x]; }
};

Plane box_down(const Plane &p) {  // 2 x 2 box (odd edges: the last row or column repeated)
    Plane q;
    q.w = std::max(1, p.w / 2);
    q.h = std::max(1, p.h / 2);
    q.v.resize((size_t)q.w * q.h);
    for (int y = 0; y < q.h; y++)
        for (int x = 0; x < q.w; x++) {
            const int x0 = std::min(2 * x, p.w - 1), x1 = std::min(2 * x + 1, p.w - 1);
            const int y0 = std::min(2 * y, p.h - 1), y1 = std::min(2 * y + 1, p.h - 1);
            q.v[(size_t)y * q.w + x] = (p.at(x0, y0) + p.at(x1, y0) + p.at(x0, y1) + p.at(x1, y1)) / 4;
        }
    return q;
}

Plane tent_down(const Plane &p) {  // [1 3 3 1] / 8 per axis, edges clamped
    Plane q;
    q.w = std::max(1, p.w / 2);
    q.h = std::max(1, p.h / 2);
    q.v.resize((size_t)q.w * q.h);
    const double wt[4] = {1, 3, 3, 1};
    for (int y = 0; y < q.h; y++)
        for (int x = 0; x < q.w; x++) {
            double s = 0;
            for (int j = 0; j < 4; j++) {
                const int yy = std::min(p.h - 1, std::max(0, 2 * y - 1 + j));
                for (int i = 0; i < 4; i++) {
                    const int xx = std::min(p.w - 1, std::max(0, 2 * x - 1 + i));
                    s += wt[i] * wt[j] * p.at(xx, yy);
                }
            }
            q.v[(size_t)y * q.w + x] = s / 64;
        }
    return q;
}

// Downsampling filters by 2 (mip k from mip k - 1), separable, point-sampled kernels in units of the output texel:
// output texel i is centred on source coordinate 2i + 1 (source texel j at j + 0.5), a source texel's weight is
// K((j + 0.5 - (2i + 1)) / 2), the weights normalised to 1; edges clamped or wrapped.
struct Kernel {
    std::string name;
    int kind;       // 0 box, 1 triangle, 2 Kaiser, 3 Lanczos, 4 Mitchell-Netravali (B, C)
    double r;       // radius (output texels)
    double a = 0;   // Kaiser alpha; Mitchell B
    double b = 0;   // Mitchell C
    bool wrap = false;
    double operator()(double t) const {
        t = std::fabs(t);
        if (t >= r) return 0;
        const double PI = 3.14159265358979323846;
        auto sinc = [&](double x) { return x == 0 ? 1.0 : std::sin(PI * x) / (PI * x); };
        auto i0 = [](double x) {  // modified Bessel function of the first kind, order 0
            double s = 1, term = 1;
            for (int k = 1; k < 50; k++) {
                term *= (x / (2 * k)) * (x / (2 * k));
                s += term;
                if (term < 1e-17 * s) break;
            }
            return s;
        };
        switch (kind) {
            case 0: return 1;
            case 1: return 1 - t / r;
            case 2: return sinc(t) * i0(a * std::sqrt(1 - (t / r) * (t / r))) / i0(a);
            case 3: return sinc(t) * sinc(t / r);
            default: {
                const double B = a, C = b;
                if (t < 1) return ((12 - 9 * B - 6 * C) * t * t * t + (-18 + 12 * B + 6 * C) * t * t + (6 - 2 * B)) / 6;
                return ((-B - 6 * C) * t * t * t + (6 * B + 30 * C) * t * t + (-12 * B - 48 * C) * t + (8 * B + 24 * C)) /
                       6;
            }
        }
    }
};

Plane kernel_down(const Plane &p, const Kernel &K) {
    // taps relative to 2i: j = 2i + o, o in [-2r, 2r + 1]
    const int R = (int)std::ceil(2 * K.r) + 1;
    std::vector<int> off;
    std::vector<double> wt;
    double sum = 0;
    for (int o = -R; o <= R + 1; o++) {
        const double w = K((o + 0.5 - 1.0) / 2);
        if (w != 0) off.push_back(o), wt.push_back(w), sum += w;
    }
    for (auto &w : wt) w /= sum;
    auto idx = [&](int j, int n) {
        if (K.wrap) return ((j % n) + n) % n;
        return std::min(n - 1, std::max(0, j));
    };
    Plane h;
    h.w = std::max(1, p.w / 2);
    h.h = p.h;
    h.v.assign((size_t)h.w * h.h, 0);
    for (int y = 0; y < p.h; y++)
        for (int x = 0; x < h.w; x++) {
            double s = 0;
            for (size_t k = 0; k < off.size(); k++) s += wt[k] * p.at(idx(2 * x + off[k], p.w), y);
            h.v[(size_t)y * h.w + x] = s;
        }
    Plane q;
    q.w = h.w;
    q.h = std::max(1, p.h / 2);
    q.v.assign((size_t)q.w * q.h, 0);
    for (int y = 0; y < q.h; y++)
        for (int x = 0; x < q.w; x++) {
            double s = 0;
            for (size_t k = 0; k < off.size(); k++) s += wt[k] * h.at(x, idx(2 * y + off[k], p.h));
            q.v[(size_t)y * q.w + x] = s;
        }
    return q;
}

Plane map_plane(const Plane &p, double (*f)(double)) {
    Plane q = p;
    for (auto &x : q.v) x = f(x);
    return q;
}

double round16(double x) { return std::floor(x + 0.5); }
double round8(double x) { return std::floor(x + 0.5); }
double to_srgb_linear(double v16) { return srgb_eotf(v16 / 65535.0); }
double from_srgb_linear(double l) { return srgb_oetf(std::min(1.0, std::max(0.0, l))) * 65535.0; }

// ---- bands ---------------------------------------------------------------------------------------------------------

struct RunStats {
    std::vector<int> bands;     // runs between two one-level steps in the same direction
    uint64_t plateaus = 0;      // runs between two one-level steps in opposite directions
    void line(const std::vector<int> &v16, const std::vector<int> &lvl) {
        // smooth segments, then runs of one level inside them
        const size_t n = v16.size();
        size_t s = 0;
        while (s < n) {
            size_t e = s + 1;
            while (e < n && std::abs(v16[e] - v16[e - 1]) <= SMOOTH) e++;
            // runs in [s, e)
            size_t a = s;
            while (a < e) {
                size_t b = a + 1;
                while (b < e && lvl[b] == lvl[a]) b++;
                // run [a, b): bounded by a step on both sides inside the segment
                if (a > s && b < e) {
                    const int d0 = lvl[a] - lvl[a - 1], d1 = lvl[b] - lvl[b - 1];
                    double mean = 0;
                    for (size_t i = a; i < b; i++) mean += v16[i];
                    mean /= (double)(b - a);
                    if (std::abs(d0) == 1 && std::abs(d1) == 1 && mean >= 0.5 * 65535) {
                        if (d0 == d1)
                            bands.push_back((int)(b - a));
                        else
                            plateaus++;
                    }
                }
                a = b;
            }
            s = e;
        }
    }
    std::string str() {
        if (bands.empty()) return "no bands";
        std::sort(bands.begin(), bands.end());
        auto q = [&](double p) { return bands[std::min(bands.size() - 1, (size_t)(p * (double)bands.size()))]; };
        double sum = 0;
        for (int b : bands) sum += b;
        // texel-weighted median: the band a random texel of a band lies in
        double half = sum / 2, acc = 0;
        int wmed = bands.back();
        for (int b : bands) {
            acc += b;
            if (acc >= half) {
                wmed = b;
                break;
            }
        }
        char buf[256];
        snprintf(buf, sizeof(buf),
                 "%zu bands: median %d texels (p10 %d, p25 %d, p75 %d, p90 %d), mean %.1f, texel-weighted median %d; "
                 "%llu plateaus",
                 bands.size(), q(0.5), q(0.1), q(0.25), q(0.75), q(0.9), sum / (double)bands.size(), wmed,
                 (unsigned long long)plateaus);
        return buf;
    }
};

const char *channel_name(const std::string &kind, int c) {
    static const char *orm[4] = {"occlusion (R)", "roughness (G)", "metal (B)", "alpha"};
    static const char *col[4] = {"red", "green", "blue", "alpha"};
    return kind == "ORM" ? orm[c] : col[c];
}

}  // namespace

int wmain(int argc, wchar_t **wargv) {
    // arguments are ASCII paths and names
    std::vector<std::string> args;
    for (int i = 0; i < argc; i++) {
        std::string s;
        for (const wchar_t *p = wargv[i]; *p; p++) s.push_back((char)*p);
        args.push_back(s);
    }
    if (argc < 7 || (argc - 3) % 4 != 0) {
        fprintf(stderr, "usage: fss_tex_measure <out folder> <curve csv> <name> <kind ORM|ALBEDO> <png> <ktx2> ...\n");
        return 2;
    }
    std::string err;
    if (!bc7_self_check(err)) {
        fprintf(stderr, "%s\n", err.c_str());
        return 1;
    }
    const std::string out = args[1], curve_csv = args[2];
    g_report = fopen((out + "\\report.txt").c_str(), "w");
    if (!g_report) {
        fprintf(stderr, "cannot write %s\\report.txt\n", out.c_str());
        return 1;
    }
    std::vector<Pair> pairs;
    for (int i = 3; i + 3 < argc; i += 4) {
        Pair p;
        p.name = args[i];
        p.kind = args[i + 1];
        p.png_a = args[i + 2];
        p.ktx_a = args[i + 3];
        p.png = wargv[i + 2];
        p.ktx = wargv[i + 3];
        if (p.kind != "ORM" && p.kind != "ALBEDO") {
            fprintf(stderr, "kind must be ORM or ALBEDO\n");
            return 2;
        }
        pairs.push_back(p);
    }
    say("fss_tex_measure: MSFS 2024's texture conversion (occlusion-dither journal, hand-off 1)\n\n");

    // ---- pass 1: the files, the decode, the joint histograms of mip 0 ----
    std::vector<std::array<Sparse, 3>> hist(pairs.size());
    std::vector<int> channels(pairs.size());
    for (size_t i = 0; i < pairs.size(); i++) {
        const Pair &p = pairs[i];
        Loaded L;
        if (!load(p, L, err)) {
            say("%s: %s\n", p.name.c_str(), err.c_str());
            return 1;
        }
        channels[i] = std::min(3, L.in.C);
        say("== %s (%s)\n  PNG  %s: %d x %d, %d bits, %d channels\n", p.name.c_str(), p.kind.c_str(), p.png_a.c_str(),
            L.in.W, L.in.H, L.in.bits, L.in.C);
        say("  KTX2 %s: vkFormat %u, %u levels, supercompression %u, DFD colour model %u, primaries %u, transfer %u "
            "(1 linear, 2 sRGB), flags %u, block %u x %u, %u bytes\n",
            p.ktx_a.c_str(), L.ktx.vk_format, L.ktx.level_count, L.ktx.supercompression, L.ktx.dfd_color_model,
            L.ktx.dfd_primaries, L.ktx.dfd_transfer, L.ktx.dfd_flags, L.ktx.dfd_block_w, L.ktx.dfd_block_h,
            L.ktx.dfd_bytes_plane0);
        for (const auto &kv : L.ktx.kv) {
            std::string v;
            bool text = true;
            for (uint8_t ch : kv.value)
                if (ch && (ch < 32 || ch > 126)) text = false;
            if (text)
                for (uint8_t ch : kv.value) {
                    if (ch) v.push_back((char)ch);
                }
            else
                v = "(" + std::to_string(kv.value.size()) + " bytes)";
            say("  key %s = %s\n", kv.key.c_str(), v.c_str());
        }
        say("  orientation: mean |decoded - input/257| of channel 0: %.2f as read, %.2f flipped\n", L.keep_err,
            L.flip_err);
        for (int k = 0; k < L.mips; k++) {
            say("  mip %d (%u x %u) BC7 modes:", k, L.ktx.levels[k].width, L.ktx.levels[k].height);
            for (int m = 0; m < 9; m++)
                if (L.modes[k][m]) say(" %d:%llu", m, (unsigned long long)L.modes[k][m]);
            say("\n");
        }
        // alpha of the decode
        {
            uint64_t a255 = 0, n = 0;
            for (size_t j = 3; j < L.rgba[0].size(); j += 4, n++)
                if (L.rgba[0][j] == 255) a255++;
            say("  mip 0 alpha 255 on %.4f %% of the texels\n", 100.0 * a255 / n);
        }
        for (int c = 0; c < channels[i]; c++) {
            hist[i][c] = histogram(L, c);
            std::vector<char> seen(65536, 0);
            size_t distinct = 0;
            for (const Entry &e : hist[i][c])
                if (!seen[e.v]) seen[e.v] = 1, distinct++;
            say("  %-14s %zu distinct 16-bit inputs\n", channel_name(p.kind, c), distinct);
        }
        say("\n");
    }

    // ---- the curves: pooled per kind and channel, and leave one out ----
    const char *kinds[2] = {"ORM", "ALBEDO"};
    std::map<std::string, Table> pooled;  // "ORM/0"
    std::map<std::string, Named> named_best;
    FILE *csv = fopen(curve_csv.c_str(), "w");
    if (!csv) {
        say("cannot write %s\n", curve_csv.c_str());
        return 1;
    }
    fprintf(csv,
            "kind,channel,level,in_first,in_last,step_lo,step_hi,step_mid_linear,texels,texels_exact,linear_step,"
            "srgb_step,power_step\n");
    say("==== The curves (finish line 2): mip 0, pooled over the pairs of a kind\n");
    for (const char *kind : kinds) {
        for (int c = 0; c < 3; c++) {
            std::vector<const Sparse *> parts;
            for (size_t i = 0; i < pairs.size(); i++)
                if (pairs[i].kind == kind && c < channels[i]) parts.push_back(&hist[i][c]);
            if (parts.empty()) continue;
            Table t = build_table(parts);
            const std::string key = std::string(kind) + "/" + std::to_string(c);
            say("\n-- %s %s: %d pair(s), %llu texels; the best non-decreasing map gives %.4f %% exactly, the best "
                "non-increasing %.4f %%\n",
                kind, channel_name(kind, c), t.pairs, (unsigned long long)t.texels, 100.0 * t.exact / t.texels,
                100.0 * (t.texels - t.cost_down) / t.texels);
            int known = 0, lmin = 256, lmax = -1;
            for (int L = 0; L < 256; L++)
                if (t.first[L] >= 0) lmin = std::min(lmin, L), lmax = std::max(lmax, L);
            for (int L = 1; L < 256; L++) known += t.known(L);
            say("   levels used %d to %d; steps with a bracket %d\n", lmin, lmax, known);
            std::vector<Named> cands = {{"linear (round)", 0},       {"linear (floor)", 0, 1, true},
                                        {"sRGB encode (round)", 1},   {"sRGB decode (round)", 2},
                                        {"square root (round)", 3, 2}, best_power(t, false),
                                        best_power(t, true)};
            // the named curve chosen: the most texels of mip 0 exactly (pooled), the simpler on a tie
            Named best = cands[0];
            uint64_t best_exact = 0;
            for (const Named &n : cands) {
                Fit f = fit(n, t);
                uint64_t ex = 0;
                for (const Sparse *s : parts)
                    for (const Entry &e : *s)
                        if (n.level(e.v) == e.level) ex += e.n;
                say("   %-24s steps inside the bracket %3d of %3d; distance to the bracket's middle mean %8.1f, "
                    "largest %8.1f (16-bit units); mip 0 exactly %.4f %%\n",
                    n.name.c_str(), f.inside, f.steps, f.mean_dev, f.max_dev, 100.0 * ex / t.texels);
                // a later (less simple) curve must give 0.05 % of the texels more
                if (ex > best_exact + t.texels / 2000) best = n, best_exact = ex;
            }
            say("   named curve that gives the most texels exactly: %s\n", best.name.c_str());
            if (best.kind == 3) {  // the steps it misses
                int shown = 0;
                for (int L = 1; L < 256; L++) {
                    if (!t.known(L)) continue;
                    const double s = std::ceil(named_step(best, L) - 1e-9);
                    if (s > t.lo[L] && s <= t.hi[L]) continue;
                    if (shown++ < 40)
                        say("     step into L %3d measured in [%5d, %5d], the curve's at %5.0f (%+.0f)\n", L, t.lo[L] + 1,
                            t.hi[L], s, s - t.hi[L]);
                }
            }
            // the bracket widths
            {
                std::vector<int> wds;
                for (int L = 1; L < 256; L++)
                    if (t.known(L)) wds.push_back(t.hi[L] - t.lo[L]);
                if (!wds.empty()) {
                    std::sort(wds.begin(), wds.end());
                    say("   bracket widths (16-bit units): median %d, largest %d\n", wds[wds.size() / 2], wds.back());
                }
            }
            const Named pw = best_power(t, false);
            for (int L = 0; L < 256; L++) {
                if (t.first[L] < 0 && !t.known(L)) continue;
                fprintf(csv, "%s,%d,%d,%d,%d,", kind, c, L, t.first[L], t.last[L]);
                if (L >= 1 && t.known(L))
                    fprintf(csv, "%d,%d,%.6f,", t.lo[L] + 1, t.hi[L], t.mid(L) / 65535.0);
                else
                    fprintf(csv, ",,,");
                fprintf(csv, "%llu,%llu,", (unsigned long long)t.count[L], (unsigned long long)t.count_exact[L]);
                if (L >= 1)
                    fprintf(csv, "%.1f,%.1f,%.1f\n", named_step(Named{"", 0}, L), named_step(Named{"", 1}, L),
                            named_step(pw, L));
                else
                    fprintf(csv, ",,\n");
            }
            named_best[key] = best;
            pooled[key] = std::move(t);
        }
    }
    fclose(csv);

    // the steps (every level with its bracket) of the ORM occlusion, in the report
    {
        auto it = pooled.find("ORM/0");
        if (it != pooled.end()) {
            const Table &t = it->second;
            say("\n-- ORM occlusion: each level's step (the input range in which it starts) and the inputs that came out "
                "as it\n");
            for (int L = 0; L < 256; L++) {
                if (t.first[L] < 0 && !t.known(L)) continue;
                if (t.known(L))
                    say("   L %3d step in [%5d, %5d] (linear %.5f)", L, t.lo[L] + 1, t.hi[L], t.mid(L) / 65535);
                else
                    say("   L %3d step unknown                          ", L);
                say("  inputs %5d..%5d  texels %llu\n", t.first[L], t.last[L], (unsigned long long)t.count[L]);
            }
        }
    }

    // ---- pass 2: shares of mip 0, the mips, the bands ----
    say("\n==== Per pair: mip 0 under each curve, the mips (finish lines 2 and 3)\n");
    for (size_t i = 0; i < pairs.size(); i++) {
        const Pair &p = pairs[i];
        Loaded L;
        if (!load(p, L, err)) {
            say("%s: %s\n", p.name.c_str(), err.c_str());
            return 1;
        }
        const int W = L.in.W, H = L.in.H;
        say("\n== %s (%s)\n", p.name.c_str(), p.kind.c_str());
        FILE *lv_csv = fopen((out + "\\" + p.name + "_levels.csv").c_str(), "w");
        if (lv_csv) fprintf(lv_csv, "channel,mip,in_lo,in_hi,texels,mean_level,levels\n");
        for (int c = 0; c < channels[i]; c++) {
            const std::string key = p.kind + "/" + std::to_string(c);
            const Table &pt = pooled[key];
            // leave one out: the other pairs of the kind
            std::vector<const Sparse *> others;
            for (size_t j = 0; j < pairs.size(); j++)
                if (j != i && pairs[j].kind == p.kind && c < channels[j]) others.push_back(&hist[j][c]);
            Table loo;
            if (!others.empty()) loo = build_table(others);
            std::vector<const Sparse *> own = {&hist[i][c]};
            Table ot = build_table(own);
            Curve cp{&pt, named_best[key]}, cl{&loo, named_best[key]}, co{&ot, named_best[key]};
            const Named lin{"linear", 0}, srgb{"sRGB", 1};
            const Named &nb = named_best[key];
            Share s_lin, s_srgb, s_nb, s_pool, s_loo, s_own;
            const auto &m0 = L.rgba[0];
            for (int y = 0; y < H; y++)
                for (int x = 0; x < W; x++) {
                    const int v = L.in.at(x, y, c);
                    const int d = m0[((size_t)y * W + x) * 4 + c];
                    s_lin.add(d, lin.level(v));
                    s_srgb.add(d, srgb.level(v));
                    s_nb.add(d, nb.level(v));
                    s_pool.add(d, cp.level(v));
                    if (loo.valid) s_loo.add(d, cl.level(v));
                    s_own.add(d, co.level(v));
                }
            say("  %s, mip 0 (%d x %d):\n", channel_name(p.kind, c), W, H);
            say("    linear rounding          %s\n", s_lin.str().c_str());
            say("    sRGB encode              %s\n", s_srgb.str().c_str());
            say("    %-24s %s\n", nb.name.c_str(), s_nb.str().c_str());
            say("    table, pooled            %s\n", s_pool.str().c_str());
            if (loo.valid)
                say("    table, other pairs only  %s\n", s_loo.str().c_str());
            else
                say("    table, other pairs only  (no other pair of this kind)\n");
            say("    table, this pair only    %s\n", s_own.str().c_str());
            say("    decoded - pooled table, -4..+4:");
            for (int k = 0; k < 9; k++) say(" %llu", (unsigned long long)s_pool.diff[k]);
            say("\n    decoded - %s, -4..+4:", nb.name.c_str());
            for (int k = 0; k < 9; k++) say(" %llu", (unsigned long long)s_nb.diff[k]);
            say("\n");

            // few inputs: each input value with the levels it came out as
            {
                std::map<int, std::vector<std::pair<uint32_t, int>>> per_v;
                for (const Entry &en : hist[i][c]) per_v[en.v].push_back({en.n, en.level});
                if (per_v.size() <= 300) {
                    say("    each input value (16-bit, /257, linear level, %s level): the levels it came out as\n",
                        nb.name.c_str());
                    for (auto &kv : per_v) {
                        auto lv = kv.second;
                        std::sort(lv.rbegin(), lv.rend());
                        uint64_t n = 0;
                        for (auto &q : lv) n += q.first;
                        say("      %5d %7.2f %3d %3d : %9llu texels:", kv.first, kv.first / 257.0, lin.level(kv.first),
                            nb.level(kv.first), (unsigned long long)n);
                        for (size_t q = 0; q < lv.size() && q < 4; q++)
                            say(" %d (%.1f %%)", lv[q].second, 100.0 * lv[q].first / n);
                        say("\n");
                    }
                }
            }

            // where in a step the decode misses: the named curve's continuous value, its fraction above the level
            // below (0.5 is the step), in tenths
            if (nb.kind == 3) {
                std::array<Share, 10> pos;
                for (int y = 0; y < H; y++)
                    for (int x = 0; x < W; x++) {
                        const int v = L.in.at(x, y, c);
                        const double en = nb.enc(v);
                        const int b = std::min(9, (int)((en - std::floor(en)) * 10));
                        pos[b].add(m0[((size_t)y * W + x) * 4 + c], nb.level(v));
                    }
                say("    exactly by the position in the step under %s (0.5 = the step):\n", nb.name.c_str());
                for (int b = 0; b < 10; b++) {
                    const Share &s = pos[b];
                    const double nn = (double)std::max<uint64_t>(1, s.n);
                    say("      %.1f-%.1f  %9llu texels  exact %6.2f %%  decoded lower %6.2f %%  higher %6.2f %%\n",
                        b / 10.0, (b + 1) / 10.0, (unsigned long long)s.n, 100.0 * s.exact / nn,
                        100.0 * (s.diff[0] + s.diff[1] + s.diff[2] + s.diff[3]) / nn,
                        100.0 * (s.diff[5] + s.diff[6] + s.diff[7] + s.diff[8]) / nn);
                }
            }

            // mip filters: mips built recursively from the 16-bit input with each kernel, then the named curve; the
            // texels split into flat ones (the box model's levels in the 3 x 3 neighbourhood within one level) and
            // the others
            {
                Plane in0;
                in0.w = W;
                in0.h = H;
                in0.v.resize((size_t)W * H);
                for (int y = 0; y < H; y++)
                    for (int x = 0; x < W; x++) in0.v[(size_t)y * W + x] = L.in.at(x, y, c);
                const std::vector<Kernel> kernels = {
                    {"box", 0, 0.5},
                    {"box, wrapped", 0, 0.5, 0, 0, true},
                    {"triangle r1", 1, 1.0},
                    {"Kaiser r1 a4", 2, 1, 4},
                    {"Kaiser r2 a4", 2, 2, 4},
                    {"Kaiser r3 a4", 2, 3, 4},
                    {"Kaiser r3 a4, wrapped", 2, 3, 4, 0, true},
                    {"Lanczos2", 3, 2},
                    {"Lanczos3", 3, 3},
                    {"Mitchell 1/3 1/3", 4, 2, 1 / 3.0, 1 / 3.0},
                    {"Catmull-Rom", 4, 2, 0, 0.5},
                };
                std::vector<std::vector<int>> flat(L.mips);  // per mip: 1 flat, 0 not
                {  // mip 0 split the same way, the reference for the mips
                    std::vector<int> lv((size_t)W * H);
                    for (size_t j = 0; j < lv.size(); j++) lv[j] = nb.level(in0.v[j]);
                    Share fl, ed;
                    for (int y = 0; y < H; y++)
                        for (int x = 0; x < W; x++) {
                            int lo = 256, hi = -1;
                            for (int dy = -1; dy <= 1; dy++)
                                for (int dx = -1; dx <= 1; dx++) {
                                    const int xx = std::min(W - 1, std::max(0, x + dx));
                                    const int yy = std::min(H - 1, std::max(0, y + dy));
                                    lo = std::min(lo, lv[(size_t)yy * W + xx]);
                                    hi = std::max(hi, lv[(size_t)yy * W + xx]);
                                }
                            const size_t j = (size_t)y * W + x;
                            (hi - lo <= 1 ? fl : ed).add(m0[j * 4 + c], lv[j]);
                        }
                    say("    mip 0 under %s: exact on flat texels %.1f %% (%.1f %% of the texels), on the others %.1f "
                        "%%\n",
                        nb.name.c_str(), 100.0 * fl.exact / std::max<uint64_t>(1, fl.n),
                        100.0 * fl.n / std::max<uint64_t>(1, fl.n + ed.n),
                        100.0 * ed.exact / std::max<uint64_t>(1, ed.n));
                }
                say("    mips by filter, then %s: exact / off by one / more %% per mip; exact on flat texels and on "
                    "the others\n",
                    nb.name.c_str());
                for (size_t kk = 0; kk < kernels.size(); kk++) {
                    const Kernel &K = kernels[kk];
                    Plane pk = in0;
                    say("      %-22s", K.name.c_str());
                    for (int k = 1; k < L.mips; k++) {
                        pk = kernel_down(pk, K);
                        const int w = (int)L.ktx.levels[k].width, h = (int)L.ktx.levels[k].height;
                        if (pk.w != w || pk.h != h) break;
                        std::vector<int> lv((size_t)w * h);
                        for (size_t j = 0; j < lv.size(); j++) lv[j] = nb.level(pk.v[j]);
                        if (kk == 0) {  // the flat texels, from the box model
                            flat[k].assign(lv.size(), 0);
                            for (int y = 0; y < h; y++)
                                for (int x = 0; x < w; x++) {
                                    int lo = 256, hi = -1;
                                    for (int dy = -1; dy <= 1; dy++)
                                        for (int dx = -1; dx <= 1; dx++) {
                                            const int xx = std::min(w - 1, std::max(0, x + dx));
                                            const int yy = std::min(h - 1, std::max(0, y + dy));
                                            lo = std::min(lo, lv[(size_t)yy * w + xx]);
                                            hi = std::max(hi, lv[(size_t)yy * w + xx]);
                                        }
                                    flat[k][(size_t)y * w + x] = hi - lo <= 1;
                                }
                        }
                        Share all, fl, ed;
                        const auto &mk = L.rgba[k];
                        for (size_t j = 0; j < lv.size(); j++) {
                            const int d = mk[j * 4 + c];
                            all.add(d, lv[j]);
                            (flat[k][j] ? fl : ed).add(d, lv[j]);
                        }
                        say(" | %d: %5.1f %4.1f %4.1f (%5.1f / %5.1f)", k, 100.0 * all.exact / all.n,
                            100.0 * all.one / all.n, 100.0 * all.more / all.n,
                            100.0 * fl.exact / std::max<uint64_t>(1, fl.n),
                            100.0 * ed.exact / std::max<uint64_t>(1, ed.n));
                    }
                    say("\n");
                }
                {
                    uint64_t nf = 0, nt = 0;
                    for (int k = 1; k < L.mips; k++)
                        for (int f : flat[k]) nf += (uint64_t)f, nt++;
                    say("      flat texels: %.1f %% of mips 1 to 4\n", 100.0 * nf / std::max<uint64_t>(1, nt));
                }
            }

            // the mips
            // mip 1 of each model straight from mip 0 (no full-size planes kept), the later mips from mip 1
            auto first = [&](auto f, bool tent) {
                Plane q;
                q.w = std::max(1, W / 2);
                q.h = std::max(1, H / 2);
                q.v.resize((size_t)q.w * q.h);
                const double wt[4] = {1, 3, 3, 1};
                for (int y = 0; y < q.h; y++)
                    for (int x = 0; x < q.w; x++) {
                        double s = 0;
                        if (tent) {
                            for (int j = 0; j < 4; j++) {
                                const int yy = std::min(H - 1, std::max(0, 2 * y - 1 + j));
                                for (int i2 = 0; i2 < 4; i2++) {
                                    const int xx = std::min(W - 1, std::max(0, 2 * x - 1 + i2));
                                    s += wt[i2] * wt[j] * f(xx, yy);
                                }
                            }
                            s /= 64;
                        } else {
                            const int x0 = std::min(2 * x, W - 1), x1 = std::min(2 * x + 1, W - 1);
                            const int y0 = std::min(2 * y, H - 1), y1 = std::min(2 * y + 1, H - 1);
                            s = (f(x0, y0) + f(x1, y0) + f(x0, y1) + f(x1, y1)) / 4;
                        }
                        q.v[(size_t)y * q.w + x] = s;
                    }
                return q;
            };
            auto f_in = [&](int x, int y) { return (double)L.in.at(x, y, c); };
            auto f_lin = [&](int x, int y) { return to_srgb_linear(L.in.at(x, y, c)); };
            auto f_enc = [&](int x, int y) { return cp.enc(L.in.at(x, y, c)); };
            auto f_lvl = [&](int x, int y) { return (double)cp.level(L.in.at(x, y, c)); };
            auto f_dec = [&](int x, int y) { return (double)m0[((size_t)y * W + x) * 4 + c]; };
            Plane a, a16, at, e, bsum, c8, c1sum, d8;
            for (int k = 1; k < L.mips; k++) {
                if (k == 1) {
                    a = first(f_in, false);
                    a16 = map_plane(a, round16);
                    at = first(f_in, true);
                    e = first(f_lin, false);
                    bsum = first(f_enc, false);
                    c1sum = first(f_lvl, false);
                    c8 = map_plane(c1sum, round8);
                    d8 = map_plane(first(f_dec, false), round8);
                } else {
                    a = box_down(a);
                    a16 = map_plane(box_down(a16), round16);
                    at = tent_down(at);
                    e = box_down(e);
                    bsum = box_down(bsum);
                    c8 = map_plane(box_down(c8), round8);
                    c1sum = box_down(c1sum);
                    d8 = map_plane(box_down(d8), round8);
                }
                const int w = (int)L.ktx.levels[k].width, h = (int)L.ktx.levels[k].height;
                if (a.w != w || a.h != h) {
                    say("    mip %d: size %d x %d, the model's %d x %d: skipped\n", k, w, h, a.w, a.h);
                    continue;
                }
                Share sA, sA16, sAt, sB, sC, sC1, sD, sE;
                const auto &mk = L.rgba[k];
                std::map<int, std::array<uint64_t, 256>> bins;  // the levels CSV: box average input, binned by 16
                for (int y = 0; y < h; y++)
                    for (int x = 0; x < w; x++) {
                        const size_t j = (size_t)y * w + x;
                        const int d = mk[j * 4 + c];
                        sA.add(d, cp.level(a.v[j]));
                        sA16.add(d, cp.level(a16.v[j]));
                        sAt.add(d, cp.level(at.v[j]));
                        sB.add(d, (int)round8(bsum.v[j]));
                        sC.add(d, (int)c8.v[j]);
                        sC1.add(d, (int)round8(c1sum.v[j]));
                        sD.add(d, (int)d8.v[j]);
                        sE.add(d, cp.level(from_srgb_linear(e.v[j])));
                        auto &bin = bins[(int)round16(a.v[j]) / 16];
                        bin[d]++;
                    }
                say("    mip %d (%d x %d):\n", k, w, h);
                say("      A  box of the 16-bit input, then the curve        %s\n", sA.str().c_str());
                say("      A16 as A, rounded to 16 bits at each level         %s\n", sA16.str().c_str());
                say("      At [1 3 3 1] filter of the input, then the curve   %s\n", sAt.str().c_str());
                say("      B  the curve (continuous), then the box, rounded   %s\n", sB.str().c_str());
                say("      C  the curve rounded to 8 bits, then a box chain   %s\n", sC.str().c_str());
                say("      C1 the curve rounded to 8 bits, one box average    %s\n", sC1.str().c_str());
                say("      D  the decoded mip 0, then a box chain             %s\n", sD.str().c_str());
                say("      E  box in sRGB-linear space, then the curve        %s\n", sE.str().c_str());
                if (lv_csv)
                    for (auto &kv : bins) {
                        uint64_t n = 0;
                        double s = 0;
                        std::string lv;
                        for (int q = 0; q < 256; q++)
                            if (kv.second[q]) {
                                n += kv.second[q];
                                s += (double)q * kv.second[q];
                                lv += (lv.empty() ? "" : ";") + std::to_string(q) + ":" + std::to_string(kv.second[q]);
                            }
                        fprintf(lv_csv, "%d,%d,%d,%d,%llu,%.3f,%s\n", c, k, kv.first * 16, kv.first * 16 + 15,
                                (unsigned long long)n, s / (double)n, lv.c_str());
                    }
            }
            // mip 0 into the levels CSV
            if (lv_csv) {
                std::map<int, std::array<uint64_t, 256>> bins;
                for (const Entry &en : hist[i][c]) bins[en.v / 16][en.level] += en.n;
                for (auto &kv : bins) {
                    uint64_t n = 0;
                    double s = 0;
                    std::string lv;
                    for (int q = 0; q < 256; q++)
                        if (kv.second[q]) {
                            n += kv.second[q];
                            s += (double)q * kv.second[q];
                            lv += (lv.empty() ? "" : ";") + std::to_string(q) + ":" + std::to_string(kv.second[q]);
                        }
                    fprintf(lv_csv, "%d,0,%d,%d,%llu,%.3f,%s\n", c, kv.first * 16, kv.first * 16 + 15,
                            (unsigned long long)n, s / (double)n, lv.c_str());
                }
            }

            // the occlusion's steps and bands (finish line 4)
            if (p.kind == "ORM" && c == 0) {
                say("  occlusion steps and bands (finish line 4), occlusion 0.5 to 1.0:\n");
                std::vector<double> steps;
                for (int q = 1; q < 255; q++)
                    if (pt.known(q) && pt.known(q + 1) && pt.mid(q) >= 0.5 * 65535 && pt.mid(q + 1) <= 65535)
                        steps.push_back((pt.mid(q + 1) - pt.mid(q)) / 65535);
                if (!steps.empty()) {
                    std::vector<double> s2 = steps;
                    std::sort(s2.begin(), s2.end());
                    say("    one 8-bit step of the pooled curve, linear occlusion: %zu steps, smallest %.5f, median "
                        "%.5f, largest %.5f (linear rounding: %.5f)\n",
                        s2.size(), s2.front(), s2[s2.size() / 2], s2.back(), 1 / 255.0);
                }
                const Named &nbp = named_best[key];
                for (double x : {0.5, 0.6, 0.7, 0.8, 0.9, 1.0}) {
                    const double v = x * 65535, h = 64;
                    const double slope = (nbp.enc(std::min(65535.0, v + h)) - nbp.enc(std::max(0.0, v - h))) /
                                         (std::min(65535.0, v + h) - std::max(0.0, v - h)) * 65535;
                    say("    at %.1f the named curve (%s) gives level %d, one step = %.5f linear\n", x,
                        nbp.name.c_str(), nbp.level(v), 1 / slope);
                }
                // gradients and bands along rows and columns, under the pooled curve and in the decode
                std::vector<double> grad;
                RunStats r_model, r_dec, c_model, c_dec;
                std::vector<int> v16, lm, ld;
                for (int y = 0; y < H; y++) {
                    v16.resize(W);
                    lm.resize(W);
                    ld.resize(W);
                    for (int x = 0; x < W; x++) {
                        v16[x] = L.in.at(x, y, c);
                        lm[x] = cp.level(v16[x]);
                        ld[x] = m0[((size_t)y * W + x) * 4 + c];
                        // texels no face uses (65535) left out
                        if (x && std::abs(v16[x] - v16[x - 1]) <= SMOOTH && v16[x] >= 0.5 * 65535 &&
                            v16[x - 1] >= 0.5 * 65535 && v16[x] < 65535 && v16[x - 1] < 65535)
                            grad.push_back(std::abs(v16[x] - v16[x - 1]) / 65535.0);
                    }
                    r_model.line(v16, lm);
                    r_dec.line(v16, ld);
                }
                for (int x = 0; x < W; x++) {
                    v16.resize(H);
                    lm.resize(H);
                    ld.resize(H);
                    for (int y = 0; y < H; y++) {
                        v16[y] = L.in.at(x, y, c);
                        lm[y] = cp.level(v16[y]);
                        ld[y] = m0[((size_t)y * W + x) * 4 + c];
                    }
                    c_model.line(v16, lm);
                    c_dec.line(v16, ld);
                }
                if (!grad.empty()) {
                    std::sort(grad.begin(), grad.end());
                    double mean = 0;
                    for (double g : grad) mean += g;
                    mean /= (double)grad.size();
                    say("    neighbour change along rows on smooth surfaces (0.5 to 1.0, below 65535): %zu pairs, median "
                        "%.3e, p25 %.3e, p75 %.3e, mean %.3e; one step of the curve at 0.75 (%.5f) over the median: "
                        "%.1f texels\n",
                        grad.size(), grad[grad.size() / 2], grad[grad.size() / 4], grad[grad.size() * 3 / 4], mean,
                        1 / ((nbp.enc(0.75 * 65535 + 64) - nbp.enc(0.75 * 65535 - 64)) / 128 * 65535),
                        grad[grad.size() / 2] > 0
                            ? 1 / ((nbp.enc(0.75 * 65535 + 64) - nbp.enc(0.75 * 65535 - 64)) / 128 * 65535) /
                                  grad[grad.size() / 2]
                            : 0.0);
                }
                say("    bands along rows, the 16-bit input under the pooled curve: %s\n", r_model.str().c_str());
                say("    bands along rows, the decoded KTX2:                        %s\n", r_dec.str().c_str());
                say("    bands along columns, the 16-bit input under the curve:     %s\n", c_model.str().c_str());
                say("    bands along columns, the decoded KTX2:                     %s\n", c_dec.str().c_str());
            }
        }
        if (lv_csv) fclose(lv_csv);
    }
    say("\ndone\n");
    fclose(g_report);
    return 0;
}
