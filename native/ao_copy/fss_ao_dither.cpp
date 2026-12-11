// fss_ao_dither: Apply's optional dither of the occlusion (see fss_ao_copy.h, interface version 17; occlusion-dither
// journal, hand-off 2), and the model's comparison of a dithered texture with its raw one (tests, the test package).
//
// The model of MSFS 2024's conversion (journal decision 5, measured in hand-off 1): an occlusion value v (16 bits)
// becomes the 8-bit level round(255 x sqrt(v / 65535)); mip k is the 2 x 2 box of mip k - 1 (of the 16-bit values,
// exact means here: sums of 4^k values), then the same curve. Bands are runs along a row or a column of texels at one
// level whose raw values change. The dither moves a band's texels to floor(c) or ceil(c) of their continuous level c,
// chosen coarse to fine by an error diffusion: mip 2's texels first, then each 2 x 2 group of mip 1 so that its mean
// keeps the level chosen for its mip 2 texel, then each 2 x 2 group of mip 0 so for mip 1; the error of each group
// carried to the groups after it (Floyd-Steinberg), so the local mean of the levels follows the raw values at mips 0,
// 1 and 2. A dithered texel takes the middle value of its level.
//
// Deterministic: no random state; the error diffusion runs in one order on one thread; threads take rows or columns
// of the other passes (each result its own), sums of partial results in job order with jobs of a fixed size, so
// nothing depends on the thread count.

#include "fss_ao_copy.h"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdlib>
#include <memory>
#include <new>
#include <thread>
#include <vector>

namespace {

const int MIPS = FSS_AO_DITHER_MIPS;
const int64_t ROWS_PER_JOB = 64; // rows (or columns) per job: fixed, so partial sums do not depend on the threads
const int WINDOW = 8;            // the local mean's window, texels of the mip

// Runs body(begin, end, job) over jobs of `per` items of n on up to `threads` threads; returns an error code.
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
                const int64_t j = next.fetch_add(1);
                if (j >= jobs || err.load() != FSS_AO_COPY_OK) break;
                body(j * per, std::min(n, (j + 1) * per), j);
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

inline int64_t jobs_of(int64_t n) { return (n + ROWS_PER_JOB - 1) / ROWS_PER_JOB; }

// The model's curve: the continuous level (0..255) of a 16-bit value or mean, and its 8-bit level.
inline double cont_level(double v) { return 255.0 * std::sqrt(v / 65535.0); }
inline int level_of(double v) {
    const int l = (int)std::floor(cont_level(v) + 0.5);
    return l < 0 ? 0 : l > 255 ? 255 : l;
}

// Each 16-bit value's level, and each level's lowest and highest 16-bit value.
struct Curve {
    uint8_t lev[65536];
    uint16_t lo[256], hi[256];
    Curve() {
        for (int l = 0; l < 256; l++) {
            lo[l] = 65535;
            hi[l] = 0;
        }
        for (int v = 0; v < 65536; v++) {
            const int l = level_of((double)v);
            lev[v] = (uint8_t)l;
            lo[l] = (uint16_t)std::min<int>(lo[l], v);
            hi[l] = (uint16_t)std::max<int>(hi[l], v);
        }
    }
};

// A mip of the model in file order (row 0 the top): sums of the 4^k values each texel averages, whether every texel
// it averages is valid, its level.
struct Plane {
    int64_t w = 0, h = 0;
    double div = 1;              // 4^k: mean = sum / div
    std::vector<uint32_t> sum;   // w x h
    std::vector<uint8_t> ok;     // w x h, 1: valid
    std::vector<uint8_t> lev;    // w x h, the model's level of the mean
    double mean(int64_t i) const { return (double)sum[(size_t)i] / div; }
};

// Mip 0 of channel `channel` of a texture of C values per texel, in file order; ok from the mask (null: all).
Plane plane0(const uint16_t *values, int64_t W, int64_t H, int64_t C, const uint8_t *mask, int64_t bottom_up) {
    Plane p;
    p.w = W;
    p.h = H;
    p.sum.resize((size_t)(W * H));
    p.ok.resize((size_t)(W * H));
    for (int64_t yf = 0; yf < H; yf++) {
        const int64_t y = bottom_up ? H - 1 - yf : yf;
        const uint16_t *row = values + y * W * C;
        for (int64_t x = 0; x < W; x++) {
            p.sum[(size_t)(yf * W + x)] = row[x * C];
            p.ok[(size_t)(yf * W + x)] = mask ? (mask[y * W + x] ? 1 : 0) : 1;
        }
    }
    return p;
}

// The next mip: the 2 x 2 box (an odd last row or column repeated, as MSFS's measured box), valid when all four are.
Plane down(const Plane &p) {
    Plane q;
    q.w = std::max<int64_t>(1, p.w / 2);
    q.h = std::max<int64_t>(1, p.h / 2);
    q.div = p.div * 4;
    q.sum.resize((size_t)(q.w * q.h));
    q.ok.resize((size_t)(q.w * q.h));
    for (int64_t y = 0; y < q.h; y++) {
        const int64_t y0 = std::min(2 * y, p.h - 1), y1 = std::min(2 * y + 1, p.h - 1);
        for (int64_t x = 0; x < q.w; x++) {
            const int64_t x0 = std::min(2 * x, p.w - 1), x1 = std::min(2 * x + 1, p.w - 1);
            const size_t a = (size_t)(y0 * p.w + x0), b = (size_t)(y0 * p.w + x1), c = (size_t)(y1 * p.w + x0),
                         d = (size_t)(y1 * p.w + x1);
            q.sum[(size_t)(y * q.w + x)] = p.sum[a] + p.sum[b] + p.sum[c] + p.sum[d];
            q.ok[(size_t)(y * q.w + x)] = (uint8_t)(p.ok[a] & p.ok[b] & p.ok[c] & p.ok[d]);
        }
    }
    return q;
}

int32_t levels(Plane &p, int64_t threads) {
    p.lev.resize(p.sum.size());
    return parallel_jobs(p.h, ROWS_PER_JOB, threads, [&](int64_t y0, int64_t y1, int64_t) {
        for (int64_t i = y0 * p.w, e = y1 * p.w; i < e; i++) p.lev[(size_t)i] = (uint8_t)level_of(p.mean(i));
    });
}

// The runs of one line (n texels at index i0 + k x stride): each maximal run of valid texels at one level of `lev`
// whose raw sums are not all equal is a band. mark (may be null): its texels set to 1. Returns the longest band.
int64_t line_bands(const Plane &raw, const std::vector<uint8_t> &lev, int64_t i0, int64_t n, int64_t stride,
                   uint8_t *mark) {
    int64_t longest = 0;
    int64_t k = 0;
    while (k < n) {
        const size_t i = (size_t)(i0 + k * stride);
        if (!raw.ok[i]) {
            k++;
            continue;
        }
        const uint8_t l = lev[i];
        uint32_t mn = raw.sum[i], mx = raw.sum[i];
        int64_t e = k + 1;
        for (; e < n; e++) {
            const size_t j = (size_t)(i0 + e * stride);
            if (!raw.ok[j] || lev[j] != l) break;
            mn = std::min(mn, raw.sum[j]);
            mx = std::max(mx, raw.sum[j]);
        }
        if (mx != mn) {
            longest = std::max(longest, e - k);
            if (mark)
                for (int64_t m = k; m < e; m++) mark[i0 + m * stride] = 1;
        }
        k = e;
    }
    return longest;
}

// Bands of a plane along its rows and its columns (lev: whose levels; raw's sums and validity). mark (w x h, may be
// empty): 1 on every band's texels. Returns the longest band.
int32_t bands(const Plane &raw, const std::vector<uint8_t> &lev, int64_t threads, std::vector<uint8_t> *mark,
              int64_t *longest) {
    uint8_t *m = mark ? mark->data() : nullptr;
    std::vector<int64_t> rows((size_t)jobs_of(raw.h), 0), cols((size_t)jobs_of(raw.w), 0);
    int32_t rc = parallel_jobs(raw.h, ROWS_PER_JOB, threads, [&](int64_t y0, int64_t y1, int64_t j) {
        for (int64_t y = y0; y < y1; y++)
            rows[(size_t)j] = std::max(rows[(size_t)j], line_bands(raw, lev, y * raw.w, raw.w, 1, m));
    });
    if (rc != FSS_AO_COPY_OK) return rc;
    // columns after the rows: each column's texels are its job's alone
    rc = parallel_jobs(raw.w, ROWS_PER_JOB, threads, [&](int64_t x0, int64_t x1, int64_t j) {
        for (int64_t x = x0; x < x1; x++)
            cols[(size_t)j] = std::max(cols[(size_t)j], line_bands(raw, lev, x, raw.h, raw.w, m));
    });
    if (rc != FSS_AO_COPY_OK) return rc;
    int64_t best = 0;
    for (int64_t v : rows) best = std::max(best, v);
    for (int64_t v : cols) best = std::max(best, v);
    if (longest) *longest = best;
    return FSS_AO_COPY_OK;
}

// The 16-bit value at the middle of each level: the value a dithered texel gets (its level is that level).
struct Centers {
    uint16_t v[256];
    Centers() {
        for (int l = 0; l < 256; l++) {
            const double t = (double)l / 255.0;
            v[l] = (uint16_t)std::nearbyint(65535.0 * (t * t));
        }
    }
};

// Whether each texel of a mip is free to move: mip 0 the eligible texels, mip k a texel whose four texels of mip k - 1
// are all inside it (no repeated edge) and free.
std::vector<uint8_t> free_up(const std::vector<uint8_t> &f, int64_t w, int64_t h, int64_t w2, int64_t h2) {
    std::vector<uint8_t> g((size_t)(w2 * h2), 0);
    for (int64_t y = 0; y < h2; y++)
        for (int64_t x = 0; x < w2; x++) {
            if (2 * x + 1 >= w || 2 * y + 1 >= h) continue;
            const size_t a = (size_t)(2 * y * w + 2 * x);
            g[(size_t)(y * w2 + x)] = (uint8_t)(f[a] & f[a + 1] & f[a + (size_t)w] & f[a + (size_t)w + 1]);
        }
    return g;
}

// The error diffusion of one mip: the free texels of mip k (the plane p, w x h) take floor(c) or
// ceil(c) in groups of 2 x 2 (the texels one texel of mip k + 1 averages; size 1: each texel alone, the top mip). A
// group whose parent is free and has a target level (target, pw x ph, -1 none) takes the choice whose mean (the
// model's level of the mean of the levels' middle values) is the target or nearest it, then the least squared distance
// to the wanted levels (the continuous level plus the error carried to the group); otherwise each texel its nearest.
// The group's error (wanted minus chosen) goes to the groups not yet done, Floyd-Steinberg's weights, in a serpentine
// order over the groups. exact (mip 0 only, else null): a texel whose value is its level's middle value keeps that
// level (its continuous level is a level up to the 16-bit rounding). Out: level (w x h, the chosen level of each free
// texel). Sequential: the same at any threads.
void diffuse(const Plane &p, const std::vector<uint8_t> &free, int64_t size, const std::vector<int16_t> *target,
             int64_t pw, int64_t ph, const Centers &ctr, const Curve *exact, std::vector<int16_t> &level) {
    const int64_t w = p.w, h = p.h;
    level.assign((size_t)(w * h), -1);
    const int64_t gw = (w + size - 1) / size, gh = (h + size - 1) / size;
    std::vector<double> err((size_t)(gw * gh), 0.0);
    std::vector<uint8_t> any((size_t)(gw * gh), 0);  // a group with a free texel
    for (int64_t y = 0; y < h; y++)
        for (int64_t x = 0; x < w; x++)
            if (free[(size_t)(y * w + x)]) any[(size_t)((y / size) * gw + x / size)] = 1;
    for (int64_t gy = 0; gy < gh; gy++) {
        const int64_t dir = (gy & 1) ? -1 : 1;
        for (int64_t n = 0; n < gw; n++) {
            const int64_t gx = dir > 0 ? n : gw - 1 - n;
            const size_t g = (size_t)(gy * gw + gx);
            if (!any[g]) continue;
            int64_t idx[4];
            double want[4];
            int lo[4], hi[4];
            int m = 0;
            for (int64_t dy = 0; dy < size; dy++)
                for (int64_t dx = 0; dx < size; dx++) {
                    const int64_t x = gx * size + dx, y = gy * size + dy;
                    if (x >= w || y >= h || !free[(size_t)(y * w + x)]) continue;
                    idx[m] = y * w + x;
                    const double c = cont_level(p.mean(idx[m]));
                    lo[m] = (int)std::floor(c);
                    hi[m] = (int)std::ceil(c);
                    lo[m] = std::min(255, std::max(0, lo[m]));
                    hi[m] = std::min(255, std::max(0, hi[m]));
                    if (exact) {
                        const uint32_t v = p.sum[(size_t)idx[m]];
                        const int l = exact->lev[v];
                        if (v == ctr.v[l]) lo[m] = hi[m] = l;
                    }
                    want[m] = c;
                    m++;
                }
            for (int i = 0; i < m; i++) want[i] += err[g] / m;
            int pick = 0;  // bit i: texel i takes hi
            const int16_t t = (target && size == 2 && gx < pw && gy < ph) ? (*target)[(size_t)(gy * pw + gx)] : -1;
            if (t >= 0 && m == 4) {
                double best_cost = 0;
                int best_miss = 1 << 30;
                for (int b = 0; b < 16; b++) {
                    double cost = 0;
                    uint32_t sum = 0;
                    for (int i = 0; i < 4; i++) {
                        const int l = (b >> i) & 1 ? hi[i] : lo[i];
                        sum += ctr.v[l];
                        cost += (want[i] - l) * (want[i] - l);
                    }
                    const int miss = std::abs(level_of((double)sum / 4.0) - (int)t);
                    if (miss < best_miss || (miss == best_miss && cost < best_cost)) {
                        best_miss = miss;
                        best_cost = cost;
                        pick = b;
                    }
                }
            } else {
                for (int i = 0; i < m; i++)
                    if (want[i] - lo[i] > hi[i] - want[i]) pick |= 1 << i;
            }
            double e = 0;
            for (int i = 0; i < m; i++) {
                const int l = (pick >> i) & 1 ? hi[i] : lo[i];
                level[(size_t)idx[i]] = (int16_t)l;
                e += want[i] - l;
            }
            // Floyd-Steinberg over the groups, in the row's direction; groups without a free texel take none
            auto give = [&](int64_t x, int64_t y, double wgt) {
                if (x < 0 || x >= gw || y >= gh) return;
                const size_t k = (size_t)(y * gw + x);
                if (any[k]) err[k] += e * wgt;
            };
            give(gx + dir, gy, 7.0 / 16.0);
            give(gx - dir, gy + 1, 3.0 / 16.0);
            give(gx, gy + 1, 5.0 / 16.0);
            give(gx + dir, gy + 1, 1.0 / 16.0);
        }
    }
}

}  // namespace

extern "C" {

FSS_AO_COPY_API int32_t fss_ao_dither(uint16_t *values, int64_t W, int64_t H, int64_t step, const uint8_t *mask,
                                      int64_t bottom_up, int64_t threads, int64_t *counts) {
    if (W < 0 || H < 0 || step < 1 || threads < 1 || threads > 1024 || (bottom_up != 0 && bottom_up != 1))
        return FSS_AO_COPY_E_ARGS;
    if (counts)
        for (int k = 0; k < 4; k++) counts[k] = 0;
    if (W == 0 || H == 0) return FSS_AO_COPY_OK;
    if (!values || W * H > (int64_t(1) << 32)) return FSS_AO_COPY_E_ARGS;
    try {
        const std::unique_ptr<Curve> cv(new Curve());
        const Centers ctr;
        std::vector<Plane> mip;
        mip.reserve(MIPS + 1);
        mip.push_back(plane0(values, W, H, step, mask, bottom_up));
        for (int k = 1; k <= MIPS; k++) mip.push_back(down(mip.back()));
        std::vector<std::vector<uint8_t>> band(MIPS + 1);
        for (int k = 0; k <= MIPS; k++) {
            int32_t rc = levels(mip[k], threads);
            if (rc != FSS_AO_COPY_OK) return rc;
            band[k].assign(mip[k].sum.size(), 0);
            rc = bands(mip[k], mip[k].lev, threads, &band[k], nullptr);
            if (rc != FSS_AO_COPY_OK) return rc;
        }
        // the texels to dither: in the mask and in a band at mip 0, 1 or 2
        std::vector<std::vector<uint8_t>> fr(MIPS + 1);
        fr[0].assign((size_t)(W * H), 0);
        const int64_t nj = jobs_of(H);
        std::vector<int64_t> part((size_t)(nj * 4), 0);
        int32_t rc = parallel_jobs(H, ROWS_PER_JOB, threads, [&](int64_t y0, int64_t y1, int64_t j) {
            int64_t *c = &part[(size_t)(j * 4)];
            for (int64_t yf = y0; yf < y1; yf++)
                for (int64_t x = 0; x < W; x++) {
                    if (!mip[0].ok[(size_t)(yf * W + x)]) continue;
                    c[0]++;
                    bool in = band[0][(size_t)(yf * W + x)] != 0;
                    int64_t px = x, py = yf;
                    for (int k = 1; k <= MIPS && !in; k++) {
                        px = std::min(px / 2, mip[k].w - 1);
                        py = std::min(py / 2, mip[k].h - 1);
                        in = band[k][(size_t)(py * mip[k].w + px)] != 0;
                    }
                    if (!in) continue;
                    c[1]++;
                    fr[0][(size_t)(yf * W + x)] = 1;
                }
        });
        if (rc != FSS_AO_COPY_OK) return rc;
        band.clear();
        for (int k = 1; k <= MIPS; k++) fr[k] = free_up(fr[k - 1], mip[k - 1].w, mip[k - 1].h, mip[k].w, mip[k].h);
        // coarse to fine: the top mip's free texels by the error diffusion, then each mip's 2 x 2 groups under the
        // levels chosen for the mip above
        std::vector<int16_t> chosen, above;
        for (int k = MIPS; k >= 0; k--) {
            if (k == MIPS)
                diffuse(mip[k], fr[k], 1, nullptr, 0, 0, ctr, k == 0 ? cv.get() : nullptr, chosen);
            else
                diffuse(mip[k], fr[k], 2, &above, mip[k + 1].w, mip[k + 1].h, ctr, k == 0 ? cv.get() : nullptr,
                        chosen);
            above.swap(chosen);
        }
        // above: mip 0's levels; the free texels take their level's middle value
        rc = parallel_jobs(H, ROWS_PER_JOB, threads, [&](int64_t y0, int64_t y1, int64_t j) {
            int64_t *c = &part[(size_t)(j * 4)];
            for (int64_t yf = y0; yf < y1; yf++) {
                const int64_t y = bottom_up ? H - 1 - yf : yf;
                uint16_t *row = values + y * W * step;
                for (int64_t x = 0; x < W; x++) {
                    const int16_t l = above[(size_t)(yf * W + x)];
                    if (l < 0) continue;
                    const uint16_t v = row[x * step], nv = ctr.v[l];
                    if (nv != v) {
                        c[2]++;
                        if (cv->lev[nv] != cv->lev[v]) c[3]++;
                        row[x * step] = nv;
                    }
                }
            }
        });
        if (rc != FSS_AO_COPY_OK) return rc;
        if (counts)
            for (int64_t j = 0; j < nj; j++)
                for (int k = 0; k < 4; k++) counts[k] += part[(size_t)(j * 4 + k)];
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API int32_t fss_ao_dither_model(const uint16_t *raw, const uint16_t *dith, int64_t W, int64_t H,
                                            int64_t C, int64_t channel, const uint8_t *mask, int64_t bottom_up,
                                            int64_t threads, double *stats) {
    if (W < 1 || H < 1 || C < 1 || channel < 0 || channel >= C || threads < 1 || threads > 1024 || !raw || !dith ||
        !stats || (bottom_up != 0 && bottom_up != 1) || W * H > (int64_t(1) << 32))
        return FSS_AO_COPY_E_ARGS;
    const int64_t NS = FSS_AO_DITHER_STATS;
    try {
        for (int64_t i = 0; i < (MIPS + 1) * NS + 2; i++) stats[i] = 0;
        // the bytes that must not move: other channels anywhere, the channel outside the mask
        {
            const int64_t nj = jobs_of(H);
            std::vector<int64_t> other((size_t)nj, 0), outside((size_t)nj, 0);
            const int32_t rc = parallel_jobs(H, ROWS_PER_JOB, threads, [&](int64_t y0, int64_t y1, int64_t j) {
                for (int64_t i = y0 * W; i < y1 * W; i++)
                    for (int64_t c = 0; c < C; c++) {
                        if (raw[i * C + c] == dith[i * C + c]) continue;
                        if (c != channel)
                            other[(size_t)j]++;
                        else if (mask && !mask[i])
                            outside[(size_t)j]++;
                    }
            });
            if (rc != FSS_AO_COPY_OK) return rc;
            for (int64_t j = 0; j < nj; j++) {
                stats[(MIPS + 1) * NS] += (double)other[(size_t)j];
                stats[(MIPS + 1) * NS + 1] += (double)outside[(size_t)j];
            }
        }
        Plane r = plane0(raw + channel, W, H, C, mask, bottom_up);
        Plane d = plane0(dith + channel, W, H, C, mask, bottom_up);
        for (int k = 0; k <= MIPS; k++) {
            if (k > 0) {
                r = down(r);
                d = down(d);
            }
            double *s = stats + k * NS;
            int32_t rc = levels(r, threads);
            if (rc == FSS_AO_COPY_OK) rc = levels(d, threads);
            if (rc != FSS_AO_COPY_OK) return rc;
            int64_t run_r = 0, run_d = 0;
            rc = bands(r, r.lev, threads, nullptr, &run_r);
            if (rc == FSS_AO_COPY_OK) rc = bands(r, d.lev, threads, nullptr, &run_d);
            if (rc != FSS_AO_COPY_OK) return rc;
            const int64_t w = r.w, h = r.h;
            // per job of window rows: valid texels, levels differing, the largest difference, the windows' errors
            const int64_t nj = jobs_of(h);
            std::vector<double> part((size_t)(nj * 8), 0.0);
            rc = parallel_jobs(h, ROWS_PER_JOB, threads, [&](int64_t y0, int64_t y1, int64_t j) {
                double *p = &part[(size_t)(j * 8)];
                for (int64_t i = y0 * w; i < y1 * w; i++) {
                    if (!r.ok[(size_t)i]) continue;
                    p[0] += 1;
                    const int dl = std::abs((int)d.lev[(size_t)i] - (int)r.lev[(size_t)i]);
                    if (dl) p[1] += 1;
                    p[2] = std::max(p[2], (double)dl);
                }
                // 8 x 8 windows whose top row is in y0..y1: column sums over the window's rows, then along x
                if (h < WINDOW || w < WINDOW) return;
                const int64_t ye = std::min(y1, h - WINDOW + 1);
                std::vector<double> cr((size_t)w), cd((size_t)w), cc((size_t)w), cn((size_t)w);
                for (int64_t y = y0; y < ye; y++) {
                    for (int64_t x = 0; x < w; x++) {
                        double a = 0, b = 0, c = 0, n = 0;
                        for (int64_t yy = y; yy < y + WINDOW; yy++) {
                            const size_t i = (size_t)(yy * w + x);
                            a += r.lev[i];
                            b += d.lev[i];
                            c += cont_level(r.mean((int64_t)i));
                            n += r.ok[i];
                        }
                        cr[(size_t)x] = a;
                        cd[(size_t)x] = b;
                        cc[(size_t)x] = c;
                        cn[(size_t)x] = n;
                    }
                    for (int64_t x = 0; x + WINDOW <= w; x++) {
                        double a = 0, b = 0, c = 0, n = 0;
                        for (int64_t xx = x; xx < x + WINDOW; xx++) {
                            a += cr[(size_t)xx];
                            b += cd[(size_t)xx];
                            c += cc[(size_t)xx];
                            n += cn[(size_t)xx];
                        }
                        if (n != WINDOW * WINDOW) continue;
                        const double er = std::fabs(a - c) / (WINDOW * WINDOW);
                        const double ed = std::fabs(b - c) / (WINDOW * WINDOW);
                        p[3] += er;
                        p[4] += ed;
                        p[5] = std::max(p[5], er);
                        p[6] = std::max(p[6], ed);
                        p[7] += 1;
                    }
                }
            });
            if (rc != FSS_AO_COPY_OK) return rc;
            double valid = 0, differ = 0, maxdiff = 0, er = 0, ed = 0, mr = 0, md = 0, wins = 0;
            for (int64_t j = 0; j < nj; j++) {
                const double *p = &part[(size_t)(j * 8)];
                valid += p[0];
                differ += p[1];
                maxdiff = std::max(maxdiff, p[2]);
                er += p[3];
                ed += p[4];
                mr = std::max(mr, p[5]);
                md = std::max(md, p[6]);
                wins += p[7];
            }
            s[0] = valid;
            s[1] = (double)run_r;
            s[2] = (double)run_d;
            s[3] = wins > 0 ? er / wins : 0;
            s[4] = wins > 0 ? ed / wins : 0;
            s[5] = mr;
            s[6] = md;
            s[7] = maxdiff;
            s[8] = wins;
            s[9] = differ;
        }
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
    return FSS_AO_COPY_OK;
}

}  // extern "C"
