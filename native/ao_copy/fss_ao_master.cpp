// fss_ao_master: the copy of one master in C++ (interface version 11, light-occlusion journal decision 46, Sessions 45
// on): what fss_blender_tools ran in Python per master around the per-pixel calls of fss_ao_copy.cpp and
// fss_ao_pixels.cpp.
//
// - fss_ao_copy_window: ao_bake_core.copy_master's body for one window (the raster, the levels and blocks of the
//   inside pixels, their reads, Soften's points, the dilation, the padding's sources and hinges, its reads), the same
//   operations in the same order as its numpy code, so the results are bit-identical to it;
// - fss_ao_copy_run: ao_bake_apply.apply_set_steps' worker for one master (its bands with their halo, each band's
//   copy_window, LO's mean, AO Strength, the quantized values of the inside pixels and of the padding), in one call
//   that a flag stops between bands and between a band's stages;
// - fss_ao_soften_build: ao_bake_core.soften_context (the folds, their edges and heights, the widths, and with kd 1
//   the candidate edges of each triangle by a range search of the edges' points);
// - fss_ao_copy_neighbours: copy_context's welded neighbours (_neighbours, edge_groups); fss_ao_copy_cover: the
//   triangles' cover of a window (raster_window's owners >= 0), in bands;
// - fss_ao_copy_hinge: _hinged_uv (the neighbour laid flat across the edge), its least squares by a Jacobi rotation
//   (decision 46: its last bits may differ from numpy's lstsq);
// - interface version 13 (auto-bake decision 118, the rule's touch): touch_window, the texels a triangle overlaps
//   whose centre no triangle covers, padding step 1 with the nearest touching triangle's value.
//
// Built as fss_ao_copy.cpp is (/fp:precise, no /arch:AVX2: no FMA contraction). numpy's orders (fss_ao_copy.cpp's
// header): np.add.reduce of a contiguous axis is 0 + a pairwise sum (three values one after the other);
// einsum('nk,nkd->nd') is (p0 + p1) + p2; einsum('nd,nd->n') is (p0 + p2) + p1.

#include "fss_ao_copy.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstring>
#include <limits>
#include <mutex>
#include <new>
#include <thread>
#include <unordered_map>
#include <vector>

namespace {

const double RASTER_EPS = 1e-9;  // rasterize_ids' eps
const int64_t ITEM_CHUNK = 64;   // items a thread takes at a time
const double SOFT_SMOOTH_COS = 0.99984769515639127;  // cos(1 degree), ao_bake_core.SOFT_SMOOTH_COS
const double SOFT_FLAT = 1e-6;                       // ao_bake_core.SOFT_FLAT

// np.maximum / np.minimum on arrays (numpy 2.3): NaN propagates, the second value when both are equal
inline double vmax(double a, double b) { return (a != a) ? a : ((b != b) ? b : (a > b ? a : b)); }
// np.maximum(a, b) with b a constant, np.clip(x, 0, None) (fss_ao_copy.cpp's np_max): NaN in a propagates, a when equal
inline double np_max(double a, double b) { return (a != a) ? a : (a >= b ? a : b); }
// np.clip (numpy 2.3): NaN stays, x when it equals a bound
inline double vclip(double x, double lo, double hi) {
    if (x != x) return x;
    double m = x < lo ? lo : x;
    return m > hi ? hi : m;
}
// np.add.reduce of three contiguous values: 0, then one after the other
inline double sum3(double a, double b, double c) { return ((0.0 + a) + b) + c; }
inline double dot3(const double *a, const double *b) { return sum3(a[0] * b[0], a[1] * b[1], a[2] * b[2]); }
inline double norm3(const double *a) { return std::sqrt(dot3(a, a)); }

// barycentric_many of one point
struct TriUV {
    double ax, ay, v0x, v0y, v1x, v1y, d;
};
inline void make_uv(const double *uv, TriUV &t) {
    t.ax = uv[0];
    t.ay = uv[1];
    t.v0x = uv[2] - uv[0];
    t.v0y = uv[3] - uv[1];
    t.v1x = uv[4] - uv[0];
    t.v1y = uv[5] - uv[1];
    t.d = t.v0x * t.v1y - t.v0y * t.v1x;
}
inline void bary(const TriUV &t, double x, double y, double b[3]) {
    double wx = x - t.ax, wy = y - t.ay;
    double l1 = (wx * t.v1y - wy * t.v1x) / t.d;
    double l2 = (t.v0x * wy - t.v0y * wx) / t.d;
    b[0] = 1.0 - l1 - l2;
    b[1] = l1;
    b[2] = l2;
}

// np.argmin of three values: the first NaN, else the first smallest
inline int argmin3(const double b[3]) {
    int k = 0;
    if (b[0] != b[0]) return 0;
    for (int i = 1; i < 3; i++) {
        if (b[i] != b[i]) return i;
        if (b[i] < b[k]) k = i;
    }
    return k;
}

// Runs body(begin, end) over n items in chunks on `threads` threads (each item's result its own)
template <class Body>
int32_t parallel(int64_t n, int64_t threads, Body body) {
    const int64_t chunks = (n + ITEM_CHUNK - 1) / ITEM_CHUNK;
    const int64_t nt = std::max<int64_t>(1, std::min<int64_t>(threads, chunks));
    std::atomic<int64_t> next(0);
    std::atomic<int32_t> err(FSS_AO_COPY_OK);
    auto work = [&]() {
        try {
            for (;;) {
                int64_t c = next.fetch_add(1);
                if (c >= chunks || err.load() != FSS_AO_COPY_OK) break;
                body(c * ITEM_CHUNK, std::min(n, (c + 1) * ITEM_CHUNK));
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

// edge_groups(wt): the entries (tri, corner_of_a, corner_of_b) grouped by edge (sorted welded ids), the groups in the
// order of their first entry, each group's entries in entry order
struct EdgeGroups {
    std::vector<int64_t> tri, ci, cj, start, count;

    void build(const int64_t *wt, int64_t T) {
        const int64_t n = 3 * T;
        std::vector<std::pair<std::pair<int64_t, int64_t>, int64_t>> keys((size_t)n);
        for (int64_t t = 0; t < T; t++)
            for (int c = 0; c < 3; c++) {
                int64_t va = wt[3 * t + c], vb = wt[3 * t + (c + 1) % 3];
                keys[(size_t)(3 * t + c)] = {{std::min(va, vb), std::max(va, vb)}, 3 * t + c};
            }
        std::sort(keys.begin(), keys.end());  // by edge, then by entry: each run is a group in entry order
        std::vector<std::pair<int64_t, int64_t>> groups;  // (first entry, offset of the run)
        for (int64_t i = 0; i < n; i++)
            if (i == 0 || keys[(size_t)i].first != keys[(size_t)i - 1].first) groups.push_back({keys[(size_t)i].second, i});
        std::sort(groups.begin(), groups.end());  // the groups in the order of their first entry
        tri.resize((size_t)n);
        ci.resize((size_t)n);
        cj.resize((size_t)n);
        start.resize(groups.size());
        count.resize(groups.size());
        int64_t at = 0;
        for (size_t g = 0; g < groups.size(); g++) {
            int64_t i = groups[g].second;
            start[g] = at;
            const auto key = keys[(size_t)i].first;
            for (; i < n && keys[(size_t)i].first == key; i++) {
                const int64_t e = keys[(size_t)i].second;
                tri[(size_t)at] = e / 3;
                ci[(size_t)at] = e % 3;
                cj[(size_t)at] = (e % 3 + 1) % 3;
                at++;
            }
            count[g] = at - start[g];
        }
    }
};

// _hinged_uv(pos, tris, wt, uvpx, t, k, u) in C++: u's UV triangle laid flat across the edge of t opposite corner k,
// in t's affine UV map. The least squares of t's map (lstsq of a 3 x 2 matrix) by one Jacobi rotation of its two
// columns, singular values under eps x 3 x the largest left out (numpy's rcond)
int32_t hinge_cpp(const fss_ao_copy_mesh &m, int64_t t, int64_t k, int64_t u, double out[6]) {
    if (t < 0 || t >= m.n_tris || u < 0 || u >= m.n_tris || k < 0 || k > 2) return FSS_AO_COPY_E_ARGS;
    const int64_t a = k == 0 ? 1 : 0, b = k == 2 ? 1 : 2;
    const int64_t va = m.wt[3 * t + a], vb = m.wt[3 * t + b];
    int64_t ka = -1, kb = -1;
    for (int c = 2; c >= 0; c--) {  // list.index: the first
        if (m.wt[3 * u + c] == va) ka = c;
        if (m.wt[3 * u + c] == vb) kb = c;
    }
    if (ka < 0 || kb < 0) return FSS_AO_COPY_E_ARGS;
    const int64_t kc = 3 - ka - kb;
    if (kc < 0 || kc > 2) return FSS_AO_COPY_E_ARGS;
    const double *P[3], *Q[3];
    for (int c = 0; c < 3; c++) {
        P[c] = m.pos + 3 * m.tris[3 * t + c];
        Q[c] = m.pos + 3 * m.tris[3 * u + c];
    }
    double e[3], e1[3], e2[3], q[3], n_t[3], in_plane[3], pk[3], c3[3], r[3];
    for (int d = 0; d < 3; d++) {
        e[d] = P[b][d] - P[a][d];
        e1[d] = P[1][d] - P[0][d];
        e2[d] = P[2][d] - P[0][d];
        q[d] = Q[kc][d] - P[a][d];
        pk[d] = P[k][d] - P[a][d];
    }
    const double en = norm3(e);
    double e_hat[3] = {e[0] / en, e[1] / en, e[2] / en};
    n_t[0] = e1[1] * e2[2] - e1[2] * e2[1];
    n_t[1] = e1[2] * e2[0] - e1[0] * e2[2];
    n_t[2] = e1[0] * e2[1] - e1[1] * e2[0];
    const double nn = norm3(n_t);
    for (int d = 0; d < 3; d++) n_t[d] /= nn;
    const double along = dot3(q, e_hat);
    double qp[3] = {q[0] - along * e_hat[0], q[1] - along * e_hat[1], q[2] - along * e_hat[2]};
    const double perp = norm3(qp);
    in_plane[0] = n_t[1] * e_hat[2] - n_t[2] * e_hat[1];
    in_plane[1] = n_t[2] * e_hat[0] - n_t[0] * e_hat[2];
    in_plane[2] = n_t[0] * e_hat[1] - n_t[1] * e_hat[0];
    if (dot3(pk, in_plane) > 0)
        for (int d = 0; d < 3; d++) in_plane[d] = -in_plane[d];
    for (int d = 0; d < 3; d++) {
        c3[d] = P[a][d] + along * e_hat[d] + perp * in_plane[d];
        r[d] = c3[d] - P[0][d];
    }
    // lstsq([e1 e2], r): the columns rotated orthogonal (A V = [a1 a2]), x = sum v_i (a_i . r) / |a_i|^2
    double c = 1.0, s = 0.0;
    const double al = dot3(e1, e1), be = dot3(e2, e2), ga = dot3(e1, e2);
    if (ga != 0.0) {
        const double zeta = (be - al) / (2.0 * ga);
        const double tt = (zeta >= 0 ? 1.0 : -1.0) / (std::fabs(zeta) + std::sqrt(1.0 + zeta * zeta));
        c = 1.0 / std::sqrt(1.0 + tt * tt);
        s = c * tt;
    }
    double a1[3], a2[3];
    for (int d = 0; d < 3; d++) {
        a1[d] = c * e1[d] - s * e2[d];
        a2[d] = s * e1[d] + c * e2[d];
    }
    const double s1 = dot3(a1, a1), s2 = dot3(a2, a2);
    const double smax = std::sqrt(std::max(s1, s2));
    const double cut = std::numeric_limits<double>::epsilon() * 3.0 * smax;
    double coef0 = 0.0, coef1 = 0.0;
    if (std::sqrt(s1) > cut && s1 > 0) {
        const double f = dot3(a1, r) / s1;
        coef0 += c * f;
        coef1 += -s * f;
    }
    if (std::sqrt(s2) > cut && s2 > 0) {
        const double f = dot3(a2, r) / s2;
        coef0 += s * f;
        coef1 += c * f;
    }
    const double bc3[3] = {1.0 - (coef0 + coef1), coef0, coef1};
    const double *uv = m.uvpx + 6 * t;
    out[2 * ka] = uv[2 * a];
    out[2 * ka + 1] = uv[2 * a + 1];
    out[2 * kb] = uv[2 * b];
    out[2 * kb + 1] = uv[2 * b + 1];
    out[2 * kc] = (bc3[0] * uv[0] + bc3[1] * uv[2]) + bc3[2] * uv[4];
    out[2 * kc + 1] = (bc3[0] * uv[1] + bc3[1] * uv[3]) + bc3[2] * uv[5];
    return FSS_AO_COPY_OK;
}

// The hinges of one copy (a master's bands share them): each (triangle, edge) laid flat once
struct HingeMemo {
    std::unordered_map<int64_t, std::array<double, 6>> got;
};

int32_t hinge_of(const fss_ao_copy_mesh &m, const fss_ao_copy_rule &rule, HingeMemo &memo, int64_t key,
                 const double *&out) {
    auto it = memo.got.find(key);
    if (it == memo.got.end()) {
        std::array<double, 6> h{};
        const int64_t t = key / 3, k = key % 3, u = m.nb[key];
        int32_t rc = rule.hinge ? rule.hinge(rule.hinge_user, t, k, u, h.data()) : hinge_cpp(m, t, k, u, h.data());
        if (rc != FSS_AO_COPY_OK) return rc < 0 ? rc : FSS_AO_COPY_E_INTERNAL;
        it = memo.got.emplace(key, h).first;
    }
    out = it->second.data();
    return FSS_AO_COPY_OK;
}

bool mesh_ok(const fss_ao_copy_mesh *m) {
    if (!m || m->n_tris < 0 || m->n_verts < 0) return false;
    if (m->n_tris > 0 && (!m->uvpx || !m->pos || !m->tris || !m->wt || !m->nb || !m->tri_normal || !m->kt))
        return false;
    for (int64_t i = 0; i < 3 * m->n_tris; i++)
        if (m->tris[i] < 0 || m->tris[i] >= m->n_verts || m->nb[i] < -1 || m->nb[i] >= m->n_tris) return false;
    return true;
}

// The buffers of one window's copy
struct WinBuf {
    std::vector<double> out;  // n_comp x h x w
    std::vector<int64_t> owner, steps, grown;
    std::vector<int32_t> count;
    std::vector<double> dist;  // h x w: a touched texel's distance to its triangle (decision 118), -1 elsewhere
    void size(int64_t nc, int64_t n) {
        out.resize((size_t)(nc * n));
        dist.resize((size_t)n);
        owner.resize((size_t)n);
        steps.resize((size_t)n);
        grown.resize((size_t)n);
        count.resize((size_t)n);
    }
};

enum Stat { S_INSIDE, S_PADDING, S_CL_IN, S_CL_PAD, S_NO_NB, S_FOLD, S_STACKED, S_SOFT, S_CAPPED, S_TOUCHED, S_N };

const double TOUCH_EPS = 1e-9;  // decision 118: a triangle touches a texel when they overlap by more than this, px

// Auto-bake decision 118: whether the UV triangle uv (3 x 2 target px) and the texel X..X+1, Y..Y+1 overlap with some
// area: no separating axis (x, y, the three edge normals) on which their projections overlap by at most TOUCH_EPS px
bool tri_touches(const double *uv, double X, double Y) {
    const double mnx = std::min(uv[0], std::min(uv[2], uv[4])), mxx = std::max(uv[0], std::max(uv[2], uv[4]));
    const double mny = std::min(uv[1], std::min(uv[3], uv[5])), mxy = std::max(uv[1], std::max(uv[3], uv[5]));
    if (mxx <= X + TOUCH_EPS || mnx >= X + 1.0 - TOUCH_EPS || mxy <= Y + TOUCH_EPS || mny >= Y + 1.0 - TOUCH_EPS)
        return false;
    const double cx = X + 0.5, cy = Y + 0.5;
    for (int e = 0; e < 3; e++) {
        const double *a = uv + 2 * e, *b = uv + 2 * ((e + 1) % 3), *c = uv + 2 * ((e + 2) % 3);
        const double nx = a[1] - b[1], ny = b[0] - a[0];
        const double len = std::sqrt(nx * nx + ny * ny);
        if (!(len > 0)) return false;
        const double pa = a[0] * nx + a[1] * ny, pc = c[0] * nx + c[1] * ny;
        const double tlo = std::min(pa, pc), thi = std::max(pa, pc);
        const double sc = cx * nx + cy * ny, r = 0.5 * (std::fabs(nx) + std::fabs(ny)), e_ = TOUCH_EPS * len;
        if (thi <= sc - r + e_ || tlo >= sc + r - e_) return false;
    }
    return true;
}

// The distance from (px, py) to the nearest point of the UV triangle uv (0 inside it; Ericson's closest point on a
// triangle, in 2D)
double tri_distance(const double *uv, double px, double py) {
    const double ax = uv[0], ay = uv[1], bx = uv[2], by = uv[3], cx = uv[4], cy = uv[5];
    const double abx = bx - ax, aby = by - ay, acx = cx - ax, acy = cy - ay;
    auto len = [&](double qx, double qy) { return std::sqrt((px - qx) * (px - qx) + (py - qy) * (py - qy)); };
    const double apx = px - ax, apy = py - ay;
    const double d1 = abx * apx + aby * apy, d2 = acx * apx + acy * apy;
    if (d1 <= 0 && d2 <= 0) return len(ax, ay);
    const double bpx = px - bx, bpy = py - by;
    const double d3 = abx * bpx + aby * bpy, d4 = acx * bpx + acy * bpy;
    if (d3 >= 0 && d4 <= d3) return len(bx, by);
    const double vc = d1 * d4 - d3 * d2;
    if (vc <= 0 && d1 >= 0 && d3 <= 0) {
        const double v = d1 / (d1 - d3);
        return len(ax + v * abx, ay + v * aby);
    }
    const double cpx = px - cx, cpy = py - cy;
    const double d5 = abx * cpx + aby * cpy, d6 = acx * cpx + acy * cpy;
    if (d6 >= 0 && d5 <= d6) return len(cx, cy);
    const double vb = d5 * d2 - d1 * d6;
    if (vb <= 0 && d2 >= 0 && d6 <= 0) {
        const double v = d2 / (d2 - d6);
        return len(ax + v * acx, ay + v * acy);
    }
    const double va = d3 * d6 - d5 * d4;
    if (va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0) {
        const double v = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        return len(bx + v * (cx - bx), by + v * (cy - by));
    }
    return 0.0;
}

// Decision 118: the texels of the window x0, y0, w, h whose centre no triangle owns (owner < 0) and that a triangle
// touches: touch[i] the triangle whose nearest point is nearest the texel's centre (ties: the lowest index), dist[i]
// that distance; touch -1 elsewhere. Triangles with a corner not finite or without UV area touch nothing.
void touch_window(const fss_ao_copy_mesh &mesh, int64_t x0, int64_t y0, int64_t w, int64_t h, const int64_t *owner,
                  int64_t *touch, double *dist) {
    const int64_t n = w * h;
    std::fill(touch, touch + n, (int64_t)-1);
    std::fill(dist, dist + n, std::numeric_limits<double>::infinity());
    for (int64_t t = 0; t < mesh.n_tris; t++) {
        const double *uv = mesh.uvpx + 6 * t;
        bool finite = true;
        for (int c = 0; c < 6; c++) finite = finite && std::isfinite(uv[c]);
        if (!finite) continue;
        const double d = (uv[2] - uv[0]) * (uv[5] - uv[1]) - (uv[4] - uv[0]) * (uv[3] - uv[1]);
        if (!(d != 0.0)) continue;
        const double mnx = std::min(uv[0], std::min(uv[2], uv[4])), mxx = std::max(uv[0], std::max(uv[2], uv[4]));
        const double mny = std::min(uv[1], std::min(uv[3], uv[5])), mxy = std::max(uv[1], std::max(uv[3], uv[5]));
        if (mxx <= (double)x0 || mnx >= (double)(x0 + w) || mxy <= (double)y0 || mny >= (double)(y0 + h)) continue;
        const int64_t xa = (int64_t)std::max((double)x0, std::floor(mnx));
        const int64_t xb = (int64_t)std::min((double)(x0 + w - 1), std::ceil(mxx) - 1.0);
        const int64_t ya = (int64_t)std::max((double)y0, std::floor(mny));
        const int64_t yb = (int64_t)std::min((double)(y0 + h - 1), std::ceil(mxy) - 1.0);
        for (int64_t Y = ya; Y <= yb; Y++)
            for (int64_t X = xa; X <= xb; X++) {
                const int64_t i = (Y - y0) * w + (X - x0);
                if (owner[i] >= 0 || !tri_touches(uv, (double)X, (double)Y)) continue;
                const double d_ = tri_distance(uv, (double)X + 0.5, (double)Y + 0.5);
                if (d_ < dist[i]) {
                    dist[i] = d_;
                    touch[i] = t;
                }
            }
    }
}

// copy_master for the window x0, y0, w, h: out (n_comp x h x w, -1 where nothing is written), owner, steps, count
// (h x w), grown (h x w, the dilation's owners), stats[S_N] (the last component's clamped and softened counts, as
// apply_set_steps' info), levels[65] (inside pixels per level), near_out (h x w, may be null: a touched texel's
// distance to its triangle, -1 elsewhere; decision 118)
int32_t copy_window(const fss_ao_master *ms, int64_t nc, const fss_ao_copy_mesh &mesh, const fss_ao_copy_rule &rule,
                    int64_t x0, int64_t y0, int64_t w, int64_t h, int64_t threads, HingeMemo &memo, double *out,
                    int64_t *owner, int64_t *steps, int32_t *count, int64_t *grown, int64_t *stats, int64_t *levels,
                    double *near_out, const volatile int64_t *stop) {
    // stop (may be null): checked between the window's stages (Cancel; the run's result is then dropped)
#define FSS_STOPPED()     if (stop && *stop) return FSS_AO_COPY_E_STOPPED
    const int64_t T = mesh.n_tris, n = w * h;
    for (int i = 0; i < S_N; i++) stats[i] = 0;
    for (int i = 0; i <= FSS_AO_COPY_MAX_LEVEL; i++) levels[i] = 0;
    int32_t rc = fss_ao_copy_raster_ids(T ? mesh.uvpx : nullptr, T, x0, y0, w, h, 1, RASTER_EPS, 1, nullptr, 0,
                                        threads, owner, count);
    if (rc != FSS_AO_COPY_OK) return rc;
    FSS_STOPPED();
    std::fill(out, out + nc * n, -1.0);
    // the inside pixels in the order of np.nonzero (row-major)
    std::vector<int64_t> px, own, lvl, org;
    int64_t n_in = 0;
    for (int64_t i = 0; i < n; i++) n_in += owner[i] >= 0 ? 1 : 0;
    px.resize((size_t)(2 * n_in));
    own.resize((size_t)n_in);
    lvl.resize((size_t)n_in);
    org.resize((size_t)(2 * n_in));
    {
        int64_t q = 0;
        for (int64_t j = 0; j < h; j++)
            for (int64_t i = 0; i < w; i++) {
                const int64_t o = owner[j * w + i];
                if (o < 0) continue;
                px[(size_t)(2 * q)] = i;  // window coordinates for the blocks; target pixels below
                px[(size_t)(2 * q + 1)] = j;
                own[(size_t)q] = o;
                int64_t L = mesh.kt[o];
                if (rule.blend) L = std::max(L, rule.blend_min);  // decision 108
                if (L < 1 || L > FSS_AO_COPY_MAX_LEVEL) return FSS_AO_COPY_E_ARGS;
                lvl[(size_t)q] = L;
                levels[L]++;
                if (mesh.kt_raw && mesh.kt_raw[o] > rule.kmax) stats[S_CAPPED]++;
                q++;
            }
    }
    // each level's pixels in square blocks of at most `chunk` sub-samples: each pixel gets the corner of its block's
    // box (the smallest column and row of the block's pixels), the grid its sub-samples' owners are rasterized on
    for (int64_t L = 1; L <= FSS_AO_COPY_MAX_LEVEL; L++) {
        if (!levels[L]) continue;
        const int64_t side = std::max<int64_t>(1, (int64_t)std::sqrt((double)rule.chunk / (double)(L * L)));
        const int64_t nbx = w / side + 1, nby = h / side + 1;
        std::vector<int64_t> mx((size_t)(nbx * nby), INT64_MAX), my((size_t)(nbx * nby), INT64_MAX);
        for (int64_t q = 0; q < n_in; q++) {
            if (lvl[(size_t)q] != L) continue;
            const int64_t i = px[(size_t)(2 * q)], j = px[(size_t)(2 * q + 1)];
            const size_t key = (size_t)((j / side) * nbx + i / side);
            mx[key] = std::min(mx[key], i);
            my[key] = std::min(my[key], j);
        }
        for (int64_t q = 0; q < n_in; q++) {
            if (lvl[(size_t)q] != L) continue;
            const int64_t i = px[(size_t)(2 * q)], j = px[(size_t)(2 * q + 1)];
            const size_t key = (size_t)((j / side) * nbx + i / side);
            org[(size_t)(2 * q)] = x0 + mx[key];
            org[(size_t)(2 * q + 1)] = y0 + my[key];
        }
    }
    for (int64_t q = 0; q < n_in; q++) {
        px[(size_t)(2 * q)] += x0;
        px[(size_t)(2 * q + 1)] += y0;
    }
    stats[S_INSIDE] = n_in;
    std::vector<double> vals((size_t)std::max<int64_t>(1, n_in)), soft((size_t)std::max<int64_t>(1, n_in));
    std::vector<double> p3;
    if (rule.soften && n_in) {  // the inside pixels' points: their centres on their own triangles
        p3.resize((size_t)(3 * n_in));
        for (int64_t q = 0; q < n_in; q++) {
            const int64_t t = own[(size_t)q];
            TriUV tu;
            make_uv(mesh.uvpx + 6 * t, tu);
            double cb[3];
            bary(tu, (double)px[(size_t)(2 * q)] + 0.5, (double)px[(size_t)(2 * q + 1)] + 0.5, cb);
            const int64_t *tv = mesh.tris + 3 * t;
            for (int d = 0; d < 3; d++)
                p3[(size_t)(3 * q + d)] = (cb[0] * mesh.pos[3 * tv[0] + d] + cb[1] * mesh.pos[3 * tv[1] + d]) +
                                          cb[2] * mesh.pos[3 * tv[2] + d];
        }
    }
    for (int64_t c = 0; c < nc && n_in; c++) {
        FSS_STOPPED();
        int64_t cl = 0;
        if (rule.blend && rule.filter)
            rc = fss_ao_copy_inside_filter(ms + c, mesh.uvpx, n_in, px.data(), own.data(), lvl.data(), org.data(),
                                           threads, rule.filter, vals.data(), &cl);
        else if (rule.blend)
            rc = fss_ao_copy_inside_blend(ms + c, mesh.uvpx, n_in, px.data(), own.data(), lvl.data(), org.data(),
                                          threads, vals.data(), &cl);
        else
            rc = fss_ao_copy_inside(ms + c, mesh.uvpx, n_in, px.data(), own.data(), lvl.data(), org.data(), threads,
                                    vals.data(), &cl);
        if (rc != FSS_AO_COPY_OK) return rc;
        stats[S_CL_IN] = cl;
        int64_t ch = 0;
        if (rule.soften) {
            FSS_STOPPED();
            rc = fss_ao_copy_soften(ms + c, rule.soften, n_in, own.data(), p3.data(), vals.data(), threads, soft.data(),
                                    &ch);
            if (rc != FSS_AO_COPY_OK) return rc;
            std::memcpy(vals.data(), soft.data(), sizeof(double) * (size_t)n_in);
        }
        stats[S_SOFT] = ch;
        double *oc = out + c * n;
        for (int64_t q = 0; q < n_in; q++)
            oc[(px[(size_t)(2 * q + 1)] - y0) * w + (px[(size_t)(2 * q)] - x0)] = vals[(size_t)q];
    }
    // the padding: the owners grown `padding` steps
    FSS_STOPPED();
    const bool touch_rule = rule.touch != 0 && rule.padding > 0;
    std::vector<int64_t> touch;
    std::vector<double> dist;
    if (touch_rule) {
        // auto-bake decision 118: the texels a triangle touches are step 1 with the owners' 8-neighbours; the steps
        // beyond grow from both, up to `padding`
        touch.resize((size_t)n);
        dist.resize((size_t)n);
        touch_window(mesh, x0, y0, w, h, owner, touch.data(), dist.data());
        rc = fss_ao_copy_dilate(owner, w, h, 1, nullptr, threads, grown, steps);
        if (rc != FSS_AO_COPY_OK) return rc;
        std::vector<int64_t> seed((size_t)n);
        for (int64_t i = 0; i < n; i++) {
            const bool t_ = owner[i] < 0 && touch[(size_t)i] >= 0;
            seed[(size_t)i] = t_ ? touch[(size_t)i] : grown[i];
            stats[S_TOUCHED] += t_ ? 1 : 0;
        }
        FSS_STOPPED();
        rc = fss_ao_copy_dilate(seed.data(), w, h, rule.padding - 1, nullptr, threads, grown, steps);
        if (rc != FSS_AO_COPY_OK) return rc;
        for (int64_t i = 0; i < n; i++)
            steps[i] = owner[i] >= 0 ? 0 : (seed[(size_t)i] >= 0 ? 1 : (steps[i] > 0 ? steps[i] + 1 : -1));
    } else {
        rc = fss_ao_copy_dilate(owner, w, h, rule.padding, nullptr, threads, grown, steps);
        if (rc != FSS_AO_COPY_OK) return rc;
    }
    if (near_out)
        for (int64_t i = 0; i < n; i++) near_out[i] = touch_rule && touch[(size_t)i] >= 0 ? dist[(size_t)i] : -1.0;
    int64_t n_pad = 0;
    for (int64_t i = 0; i < n; i++) n_pad += (owner[i] < 0 && grown[i] >= 0) ? 1 : 0;
    stats[S_PADDING] = n_pad;
    if (!n_pad) return FSS_AO_COPY_OK;
    std::vector<int64_t> ppx((size_t)(2 * n_pad)), src((size_t)n_pad), plvl((size_t)n_pad);
    std::vector<double> tri_uv((size_t)(6 * n_pad)), pv((size_t)n_pad), ps((size_t)n_pad), pp3;
    {
        int64_t q = 0;
        for (int64_t j = 0; j < h; j++) {
            FSS_STOPPED();
            for (int64_t i = 0; i < w; i++) {
                const int64_t g = grown[j * w + i];
                if (owner[j * w + i] >= 0 || g < 0) continue;
                const double cx = (double)(x0 + i) + 0.5, cy = (double)(y0 + j) + 0.5;
                TriUV tu;
                make_uv(mesh.uvpx + 6 * g, tu);
                double bc[3];
                bary(tu, cx, cy, bc);
                const int km = argmin3(bc);
                const int64_t U = mesh.nb[3 * g + km];
                // decision 118: a touched texel reads the triangle touching it (its value clamped onto it); else its
                // own triangle without a neighbour across that edge or with its centre not beyond the edge
                const bool touched = touch_rule && touch[(size_t)(j * w + i)] >= 0;
                bool flat = touched || U < 0 || bc[km] >= 0;
                if (!touched && U < 0) stats[S_NO_NB]++;
                if (!flat) {  // decision 78: not beyond a sharp fold
                    const double *a = mesh.tri_normal + 3 * g, *b = mesh.tri_normal + 3 * U;
                    if ((a[0] * b[0] + a[2] * b[2]) + a[1] * b[1] < rule.fold_cos) {
                        stats[S_FOLD]++;
                        flat = true;
                    }
                }
                ppx[(size_t)(2 * q)] = x0 + i;
                ppx[(size_t)(2 * q + 1)] = y0 + j;
                plvl[(size_t)q] = mesh.kt[g];
                double *tq = tri_uv.data() + 6 * q;
                if (flat) {
                    std::memcpy(tq, mesh.uvpx + 6 * g, 6 * sizeof(double));
                    src[(size_t)q] = g;
                } else {
                    const double *hg = nullptr;
                    rc = hinge_of(mesh, rule, memo, 3 * g + km, hg);
                    if (rc != FSS_AO_COPY_OK) return rc;
                    std::memcpy(tq, hg, 6 * sizeof(double));
                    src[(size_t)q] = U;
                }
                q++;
            }
        }
    }
    if (rule.soften) {  // the padding pixel's point: its centre on the face it copies, clamped onto it
        pp3.resize((size_t)(3 * n_pad));
        for (int64_t q = 0; q < n_pad; q++) {
            TriUV tu;
            make_uv(tri_uv.data() + 6 * q, tu);
            double bc[3];
            bary(tu, (double)ppx[(size_t)(2 * q)] + 0.5, (double)ppx[(size_t)(2 * q + 1)] + 0.5, bc);
            for (int k = 0; k < 3; k++) bc[k] = np_max(bc[k], 0.0);
            const double s = np_max(sum3(bc[0], bc[1], bc[2]), 1e-30);
            for (int k = 0; k < 3; k++) bc[k] /= s;
            const int64_t *tv = mesh.tris + 3 * src[(size_t)q];
            for (int d = 0; d < 3; d++)
                pp3[(size_t)(3 * q + d)] = (bc[0] * mesh.pos[3 * tv[0] + d] + bc[1] * mesh.pos[3 * tv[1] + d]) +
                                           bc[2] * mesh.pos[3 * tv[2] + d];
        }
    }
    for (int64_t c = 0; c < nc; c++) {
        FSS_STOPPED();
        int64_t cl = 0;
        rc = fss_ao_copy_padding(ms + c, n_pad, ppx.data(), src.data(), tri_uv.data(), plvl.data(), threads, pv.data(),
                                 &cl);
        if (rc != FSS_AO_COPY_OK) return rc;
        stats[S_CL_PAD] = cl;
        if (rule.soften) {
            FSS_STOPPED();
            int64_t ch = 0;
            rc = fss_ao_copy_soften(ms + c, rule.soften, n_pad, src.data(), pp3.data(), pv.data(), threads, ps.data(),
                                    &ch);
            if (rc != FSS_AO_COPY_OK) return rc;
            std::memcpy(pv.data(), ps.data(), sizeof(double) * (size_t)n_pad);
            if (c == nc - 1) stats[S_SOFT] += ch;
        }
        double *oc = out + c * n;
        for (int64_t q = 0; q < n_pad; q++)
            oc[(ppx[(size_t)(2 * q + 1)] - y0) * w + (ppx[(size_t)(2 * q)] - x0)] = pv[(size_t)q];
    }
    return FSS_AO_COPY_OK;
#undef FSS_STOPPED
}

bool rule_ok(const fss_ao_copy_rule *r) {
    return r && r->padding >= 0 && (r->touch == 0 || (r->touch == 1 && r->padding < 2047)) && r->kmax >= 1 && r->kmax <= FSS_AO_COPY_MAX_LEVEL && r->blend_min >= 1 &&
           r->blend_min <= FSS_AO_COPY_MAX_LEVEL && r->filter >= 0 && r->filter <= 2 && r->chunk >= 1;
}

}  // namespace

// The results of fss_ao_copy_run, held until taken
struct fss_ao_copy_result {
    int64_t w = 0, h = 0, n_out = 0, n_q = 0;
    std::vector<uint8_t> inside;   // h x w
    std::vector<uint16_t> vals;    // n_q x n_inside (each component's run)
    std::vector<int64_t> pend_idx;
    std::vector<int32_t> pend_step;
    std::vector<uint16_t> pend_vals;  // n_out x n_pend
    int64_t n_inside = 0, n_pend = 0;
};

// The folds of fss_ao_soften_build, held until taken
struct fss_ao_soften_built {
    int64_t n_tris = 0;
    std::vector<int64_t> E;
    std::vector<double> A, B, mX, mY, hX, hY, Wt;
    std::vector<uint8_t> convex;
    std::vector<int64_t> start, cand;
};

namespace {

// a 3D kd-tree of points (median splits on the widest axis, leaves of at most 8): the points within a radius
struct KdTree {
    const double *pts = nullptr;
    std::vector<int64_t> idx;
    struct Node {
        double lo[3], hi[3];
        int64_t b, e, left, right;
    };
    std::vector<Node> nodes;

    int64_t build(int64_t b, int64_t e) {
        Node nd;
        for (int d = 0; d < 3; d++) {
            nd.lo[d] = std::numeric_limits<double>::infinity();
            nd.hi[d] = -std::numeric_limits<double>::infinity();
        }
        for (int64_t i = b; i < e; i++)
            for (int d = 0; d < 3; d++) {
                const double v = pts[3 * idx[(size_t)i] + d];
                nd.lo[d] = std::min(nd.lo[d], v);
                nd.hi[d] = std::max(nd.hi[d], v);
            }
        nd.b = b;
        nd.e = e;
        nd.left = nd.right = -1;
        const int64_t me = (int64_t)nodes.size();
        nodes.push_back(nd);
        if (e - b > 8) {
            int ax = 0;
            for (int d = 1; d < 3; d++)
                if (nd.hi[d] - nd.lo[d] > nd.hi[ax] - nd.lo[ax]) ax = d;
            const int64_t mid = (b + e) / 2;
            std::nth_element(idx.begin() + b, idx.begin() + mid, idx.begin() + e, [&](int64_t p, int64_t q) {
                const double vp = pts[3 * p + ax], vq = pts[3 * q + ax];
                return vp < vq || (vp == vq && p < q);
            });
            const int64_t l = build(b, mid);
            const int64_t r = build(mid, e);
            nodes[(size_t)me].left = l;
            nodes[(size_t)me].right = r;
        }
        return me;
    }

    void init(const double *p, int64_t n) {
        pts = p;
        idx.resize((size_t)n);
        for (int64_t i = 0; i < n; i++) idx[(size_t)i] = i;
        nodes.clear();
        if (n) build(0, n);
    }

    // every point within r of c (squared distance <= r * r, float64)
    template <class F>
    void range(const double *c, double r, F found) const {
        if (nodes.empty()) return;
        const double r2 = r * r;
        int64_t stack[128];
        int sp = 0;
        stack[sp++] = 0;
        while (sp) {
            const Node &nd = nodes[(size_t)stack[--sp]];
            double gap = 0.0;
            for (int d = 0; d < 3; d++) {
                const double g = c[d] < nd.lo[d] ? nd.lo[d] - c[d] : (c[d] > nd.hi[d] ? c[d] - nd.hi[d] : 0.0);
                gap += g * g;
            }
            if (gap > r2) continue;
            if (nd.left < 0) {
                for (int64_t i = nd.b; i < nd.e; i++) {
                    const int64_t p = idx[(size_t)i];
                    const double dx = pts[3 * p] - c[0], dy = pts[3 * p + 1] - c[1], dz = pts[3 * p + 2] - c[2];
                    if ((dx * dx + dy * dy) + dz * dz <= r2) found(p);
                }
            } else {
                stack[sp++] = nd.right;
                stack[sp++] = nd.left;
            }
        }
    }
};

}  // namespace

extern "C" {

FSS_AO_COPY_API int32_t fss_ao_copy_neighbours(const int64_t *wt, int64_t n_tris, int64_t *nb) {
    if (n_tris < 0 || (n_tris > 0 && (!wt || !nb))) return FSS_AO_COPY_E_ARGS;
    try {
        for (int64_t i = 0; i < 3 * n_tris; i++) nb[i] = -1;
        if (!n_tris) return FSS_AO_COPY_OK;
        EdgeGroups g;
        g.build(wt, n_tris);
        for (size_t k = 0; k < g.start.size(); k++) {
            const int64_t s = g.start[k], c = g.count[k];
            const int64_t a = g.tri[(size_t)s];
            int64_t b = -1;
            for (int64_t i = s; i < s + c; i++)
                if (g.tri[(size_t)i] != a) {
                    b = g.tri[(size_t)i];
                    break;
                }
            for (int64_t i = s; i < s + c; i++) {
                const int64_t t = g.tri[(size_t)i];
                nb[3 * t + (3 - g.ci[(size_t)i] - g.cj[(size_t)i])] = t != a ? a : b;
            }
        }
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API int32_t fss_ao_copy_hinge(const fss_ao_copy_mesh *mesh, int64_t t, int64_t k, int64_t u,
                                          double *out) {
    if (!mesh || !out || !mesh->pos || !mesh->tris || !mesh->wt || !mesh->uvpx) return FSS_AO_COPY_E_ARGS;
    return hinge_cpp(*mesh, t, k, u, out);
}

FSS_AO_COPY_API int32_t fss_ao_copy_cover(const double *uvpx, int64_t n_tris, int64_t x0, int64_t y0, int64_t w,
                                          int64_t h, int64_t band_rows, int64_t threads, uint8_t *mask) {
    if (n_tris < 0 || (n_tris > 0 && !uvpx) || w < 0 || h < 0 || band_rows < 1 || threads < 1 || threads > 1024 ||
        (w * h > 0 && !mask))
        return FSS_AO_COPY_E_ARGS;
    if (!w || !h) return FSS_AO_COPY_OK;
    try {
        std::vector<int64_t> own((size_t)(w * std::min(h, band_rows)));
        for (int64_t yb = 0; yb < h; yb += band_rows) {
            const int64_t hb = std::min(h - yb, band_rows);
            int32_t rc = fss_ao_copy_raster_ids(n_tris ? uvpx : nullptr, n_tris, x0, y0 + yb, w, hb, 1, RASTER_EPS, 1,
                                                nullptr, 0, threads, own.data(), nullptr);
            if (rc != FSS_AO_COPY_OK) return rc;
            for (int64_t i = 0; i < w * hb; i++) mask[yb * w + i] = own[(size_t)i] >= 0 ? 1 : 0;
        }
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API int32_t fss_ao_copy_window(const fss_ao_master *masters, int64_t n_comp, const fss_ao_copy_mesh *mesh,
                                           const fss_ao_copy_rule *rule, int64_t x0, int64_t y0, int64_t w, int64_t h,
                                           int64_t threads, double *out, int64_t *owner, int64_t *steps,
                                           int32_t *count, int64_t *stats, int64_t *levels, double *dist) {
    if (!masters || n_comp < 1 || !mesh_ok(mesh) || !rule_ok(rule) || w < 0 || h < 0 || threads < 1 ||
        threads > 1024 || !stats || !levels)
        return FSS_AO_COPY_E_ARGS;
    for (int64_t c = 0; c < n_comp; c++)
        if (masters[c].n_tris != mesh->n_tris) return FSS_AO_COPY_E_ARGS;
    for (int i = 0; i < S_N; i++) stats[i] = 0;
    for (int i = 0; i <= FSS_AO_COPY_MAX_LEVEL; i++) levels[i] = 0;
    if (!w || !h) return FSS_AO_COPY_OK;
    if (!out || !owner || !steps || !count) return FSS_AO_COPY_E_ARGS;
    try {
        HingeMemo memo;
        std::vector<int64_t> grown((size_t)(w * h));
        return copy_window(masters, n_comp, *mesh, *rule, x0, y0, w, h, threads, memo, out, owner, steps, count,
                           grown.data(), stats, levels, dist, nullptr);
    } catch (const std::bad_alloc &) {
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        return FSS_AO_COPY_E_INTERNAL;
    }
}

FSS_AO_COPY_API int32_t fss_ao_copy_run(const fss_ao_master *masters, int64_t n_comp, const fss_ao_copy_mesh *mesh,
                                        const fss_ao_copy_rule *rule, const fss_ao_copy_job *job,
                                        fss_ao_copy_result **result, int64_t *counts) {
    if (!result || !counts) return FSS_AO_COPY_E_ARGS;
    *result = nullptr;
    for (int i = 0; i < 4; i++) counts[i] = 0;
    if (!masters || n_comp < 1 || !mesh_ok(mesh) || !rule_ok(rule) || !job) return FSS_AO_COPY_E_ARGS;
    const fss_ao_copy_job &jb = *job;
    if (jb.w < 0 || jb.h < 0 || jb.band_rows < 1 || jb.halo < 0 || jb.n_q < 1 || jb.threads_all < 1 ||
        jb.threads_all > 1024 || jb.threads_min < 1 || jb.threads_fixed < 0 || jb.threads_fixed > 1024 ||
        jb.W < 1 || jb.H < 1)
        return FSS_AO_COPY_E_ARGS;
    for (int64_t c = 0; c < n_comp; c++)
        if (masters[c].n_tris != mesh->n_tris) return FSS_AO_COPY_E_ARGS;
    fss_ao_copy_result *res = nullptr;
    try {
        res = new fss_ao_copy_result();
        const int64_t x0 = jb.x0, y0 = jb.y0, w = jb.w, h = jb.h, nc = n_comp;
        const int64_t nq = std::min(nc, jb.n_q);
        res->w = w;
        res->h = h;
        res->n_out = nc;
        res->n_q = nq;
        res->inside.assign((size_t)(w * h), 0);
        std::vector<std::vector<uint16_t>> vq((size_t)nq), pq((size_t)nc);
        HingeMemo memo;
        WinBuf buf;
        int64_t stats[S_N], levels[FSS_AO_COPY_MAX_LEVEL + 1];
        const bool flat = !(jb.flat != jb.flat);  // light-occlusion journal decision 24: every value LO's mean
        const bool strength = jb.strength != 1.0;  // auto-bake decision 106
        auto quantize = [](double v) -> uint16_t { return (uint16_t)std::nearbyint(vclip(v, 0.0, 1.0) * 65535.0); };
        for (int64_t yb = y0; yb < y0 + h && w > 0; yb += jb.band_rows) {
            const int64_t yb1 = std::min(y0 + h, yb + jb.band_rows);
            const int64_t hy0 = std::max(y0, yb - jb.halo), hy1 = std::min(y0 + h, yb1 + jb.halo);
            if (jb.stop && *jb.stop) {  // Cancel: the copy closed
                delete res;
                return FSS_AO_COPY_E_STOPPED;
            }
            if (jb.progress) *jb.progress = (double)(yb - y0) / (double)std::max<int64_t>(h, 1);
            int64_t threads = jb.threads_fixed;
            if (threads <= 0) {  // the Threads setting's shared by the workers copying, at least threads_min
                const int64_t running = jb.running ? *jb.running : 1;
                threads = std::max(std::min(jb.threads_min, jb.threads_all), jb.threads_all / std::max<int64_t>(1, running));
            }
            threads = std::max<int64_t>(1, std::min<int64_t>(1024, threads));
            const int64_t hh = hy1 - hy0, n = w * hh;
            buf.size(nc, n);
            int32_t rc = copy_window(masters, nc, *mesh, *rule, x0, hy0, w, hh, threads, memo, buf.out.data(),
                                     buf.owner.data(), buf.steps.data(), buf.count.data(), buf.grown.data(), stats,
                                     levels, buf.dist.data(), jb.stop);
            if (rc != FSS_AO_COPY_OK) {
                delete res;
                return rc;
            }
            for (int64_t c = 0; c < nc; c++) {
                double *o = buf.out.data() + c * n;
                if (flat)
                    for (int64_t i = 0; i < n; i++) o[i] = o[i] >= 0 ? jb.flat : o[i];
                if (strength)
                    for (int64_t i = 0; i < n; i++) o[i] = o[i] >= 0 ? 1.0 - jb.strength * (1.0 - o[i]) : o[i];
            }
            counts[3] += stats[S_SOFT];  // the window's, halo included (apply_set_steps' info['softened_px'])
            const double *o0 = buf.out.data();
            for (int64_t j = yb - hy0; j < yb1 - hy0; j++) {
                for (int64_t i = 0; i < w; i++) {
                    const int64_t k = j * w + i;
                    counts[2] += buf.count[(size_t)k] > 1 ? 1 : 0;
                    const int64_t ow = buf.owner[(size_t)k];
                    if (ow >= 0 && o0[k] >= 0) {
                        res->inside[(size_t)((j + hy0 - y0) * w + i)] = 1;
                        for (int64_t c = 0; c < nq; c++) vq[(size_t)c].push_back(quantize(buf.out[(size_t)(c * n + k)]));
                        res->n_inside++;
                    } else if (ow < 0 && buf.steps[(size_t)k] > 0 && buf.steps[(size_t)k] <= rule->padding && o0[k] >= 0) {
                        res->pend_idx.push_back((j + hy0) * jb.W + i + x0);
                        int64_t key = buf.steps[(size_t)k];
                        if (rule->touch) {  // decision 118: the step's priority key (fss_ao_copy_run)
                            const double nv = buf.dist[(size_t)k];
                            const int64_t sub = nv >= 0 ? std::min<int64_t>(FSS_AO_COPY_PAD_KEY - 2,
                                                                             (int64_t)std::floor(nv * FSS_AO_COPY_PAD_KEY))
                                                        : FSS_AO_COPY_PAD_KEY - 1;
                            key = key * FSS_AO_COPY_PAD_KEY + sub;
                        }
                        res->pend_step.push_back((int32_t)key);
                        for (int64_t c = 0; c < nc; c++) pq[(size_t)c].push_back(quantize(buf.out[(size_t)(c * n + k)]));
                        res->n_pend++;
                    }
                }
            }
        }
        res->vals.reserve((size_t)(nq * res->n_inside));
        for (auto &v : vq) res->vals.insert(res->vals.end(), v.begin(), v.end());
        res->pend_vals.reserve((size_t)(nc * res->n_pend));
        for (auto &v : pq) res->pend_vals.insert(res->pend_vals.end(), v.begin(), v.end());
        counts[0] = res->n_inside;
        counts[1] = res->n_pend;
        *result = res;
    } catch (const std::bad_alloc &) {
        delete res;
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        delete res;
        return FSS_AO_COPY_E_INTERNAL;
    }
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API int32_t fss_ao_copy_result_take(fss_ao_copy_result *res, uint8_t *inside, uint16_t *vals,
                                                int64_t *pend_idx, int32_t *pend_step, uint16_t *pend_vals) {
    if (!res) return FSS_AO_COPY_E_ARGS;
    if ((res->w * res->h && !inside) || (res->n_inside && !vals) || (res->n_pend && (!pend_idx || !pend_step || !pend_vals))) {
        delete res;
        return FSS_AO_COPY_E_ARGS;
    }
    if (res->w * res->h) std::memcpy(inside, res->inside.data(), res->inside.size());
    if (!res->vals.empty()) std::memcpy(vals, res->vals.data(), res->vals.size() * sizeof(uint16_t));
    if (res->n_pend) {
        std::memcpy(pend_idx, res->pend_idx.data(), res->pend_idx.size() * sizeof(int64_t));
        std::memcpy(pend_step, res->pend_step.data(), res->pend_step.size() * sizeof(int32_t));
        std::memcpy(pend_vals, res->pend_vals.data(), res->pend_vals.size() * sizeof(uint16_t));
    }
    delete res;
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API void fss_ao_copy_result_free(fss_ao_copy_result *res) { delete res; }

FSS_AO_COPY_API int32_t fss_ao_soften_build(const fss_ao_soften_in *in, int64_t threads, fss_ao_soften_built **built,
                                            int64_t *counts) {
    if (!built || !counts) return FSS_AO_COPY_E_ARGS;
    *built = nullptr;
    counts[0] = counts[1] = 0;
    if (!in || in->n_tris < 0 || in->n_verts < 0 || threads < 1 || threads > 1024 || in->max_samples < 1)
        return FSS_AO_COPY_E_ARGS;
    const int64_t T = in->n_tris;
    if (T > 0 && (!in->pos || !in->tris || !in->wt || !in->tri_normal || !in->uvpx || !in->use))
        return FSS_AO_COPY_E_ARGS;
    for (int64_t i = 0; i < 3 * T; i++)
        if (in->tris[i] < 0 || in->tris[i] >= in->n_verts) return FSS_AO_COPY_E_ARGS;
    fss_ao_soften_built *sb = nullptr;
    try {
        sb = new fss_ao_soften_built();
        sb->n_tris = T;
        const double *pos = in->pos, *tn = in->tri_normal;
        const int64_t *tris = in->tris, *wt = in->wt;
        const uint8_t *use = in->use;
        auto P = [&](int64_t t, int64_t c) { return pos + 3 * tris[3 * t + c]; };
        // the corner normals normalized (cn / max(|cn|, 1e-30))
        std::vector<double> cn;
        if (in->cn) {
            cn.assign(in->cn, in->cn + 9 * T);
            for (int64_t i = 0; i < 3 * T; i++) {
                double *v = cn.data() + 3 * i;
                const double nv = vmax(norm3(v), 1e-30);
                for (int d = 0; d < 3; d++) v[d] /= nv;
            }
        }
        // the folds, in edge_groups' order of the edges of two faces
        EdgeGroups g;
        if (T) g.build(wt, T);
        for (size_t k = 0; k < g.start.size(); k++) {
            if (g.count[k] != 2) continue;
            const int64_t e0 = g.start[k];
            const int64_t t1 = g.tri[(size_t)e0], i1 = g.ci[(size_t)e0], j1 = g.cj[(size_t)e0];
            const int64_t t2 = g.tri[(size_t)e0 + 1], i2 = g.ci[(size_t)e0 + 1], j2 = g.cj[(size_t)e0 + 1];
            const double *n1 = tn + 3 * t1, *n2 = tn + 3 * t2;
            const double dots = (n1[0] * n2[0] + n1[2] * n2[2]) + n1[1] * n2[1];  // the prefilter's einsum
            if (!(use[t1] || use[t2]) || dots >= in->sharp_cos + 1e-9) continue;
            if (dot3(n1, n2) >= in->sharp_cos) continue;
            const int64_t iy = wt[3 * t2 + i2] == wt[3 * t1 + i1] ? i2 : j2;
            const int64_t jy = wt[3 * t2 + i2] == wt[3 * t1 + i1] ? j2 : i2;
            if (in->cn && !(dot3(cn.data() + 9 * t1 + 3 * i1, cn.data() + 9 * t2 + 3 * iy) >= SOFT_SMOOTH_COS &&
                            dot3(cn.data() + 9 * t1 + 3 * j1, cn.data() + 9 * t2 + 3 * jy) >= SOFT_SMOOTH_COS))
                continue;  // shaded hard: left as baked
            const double *a = P(t1, i1), *f1 = P(t1, 3 - i1 - j1), *f2 = P(t2, 3 - i2 - j2), *bp = P(t1, j1);
            double ab[3] = {bp[0] - a[0], bp[1] - a[1], bp[2] - a[2]};
            const double abn = std::max(norm3(ab), 1e-30);
            for (int d = 0; d < 3; d++) ab[d] /= abn;
            double least = 0.0;  // Python's min() of the two: the first unless the second is smaller
            for (int side = 0; side < 2; side++) {
                const double *f = side == 0 ? f1 : f2;
                double fa[3] = {f[0] - a[0], f[1] - a[1], f[2] - a[2]};
                const double s = dot3(fa, ab);
                double r[3] = {fa[0] - s * ab[0], fa[1] - s * ab[1], fa[2] - s * ab[2]};
                const double nr = norm3(r);
                if (side == 0 || nr < least) least = nr;
            }
            if (least < SOFT_FLAT) continue;  // decision 103: a flat triangle's edge
            double f2a[3] = {f2[0] - a[0], f2[1] - a[1], f2[2] - a[2]}, f1a[3] = {f1[0] - a[0], f1[1] - a[1], f1[2] - a[2]};
            sb->convex.push_back((dot3(f2a, n1) < 0 && dot3(f1a, n2) < 0) ? 1 : 0);
            for (int64_t v : {t1, i1, j1, t2, iy, jy}) sb->E.push_back(v);
        }
        const int64_t ne = (int64_t)sb->convex.size();
        counts[0] = ne;
        if (!ne) {
            *built = sb;
            return FSS_AO_COPY_OK;
        }
        sb->A.resize((size_t)(3 * ne));
        sb->B.resize((size_t)(3 * ne));
        sb->mX.resize((size_t)(3 * ne));
        sb->mY.resize((size_t)(3 * ne));
        sb->hX.resize((size_t)ne);
        sb->hY.resize((size_t)ne);
        std::vector<double> dvec((size_t)(3 * ne)), L((size_t)ne);
        for (int64_t e = 0; e < ne; e++) {
            const int64_t *E = sb->E.data() + 6 * e;
            const double *a = P(E[0], E[1]), *b = P(E[0], E[2]);
            double *A = sb->A.data() + 3 * e, *B = sb->B.data() + 3 * e, *d = dvec.data() + 3 * e;
            for (int k = 0; k < 3; k++) {
                A[k] = a[k];
                B[k] = b[k];
                d[k] = b[k] - a[k];
            }
            L[(size_t)e] = std::sqrt(dot3(d, d));
            const double Lm = vmax(L[(size_t)e], 1e-30);
            const double dn[3] = {d[0] / Lm, d[1] / Lm, d[2] / Lm};
            for (int side = 0; side < 2; side++) {  // inward(t, far): away from the edge in the face's plane
                const int64_t t = side == 0 ? E[0] : E[3];
                const int64_t far = side == 0 ? 3 - E[1] - E[2] : 3 - E[4] - E[5];
                const double *f = P(t, far);
                double v[3] = {f[0] - A[0], f[1] - A[1], f[2] - A[2]};
                const double s = sum3(v[0] * dn[0], v[1] * dn[1], v[2] * dn[2]);
                for (int k = 0; k < 3; k++) v[k] = v[k] - s * dn[k];
                const double nv = vmax(std::sqrt(dot3(v, v)), 1e-30);
                double *m = side == 0 ? sb->mX.data() + 3 * e : sb->mY.data() + 3 * e;
                for (int k = 0; k < 3; k++) m[k] = v[k] / nv;
                const double fa[3] = {f[0] - A[0], f[1] - A[1], f[2] - A[2]};
                (side == 0 ? sb->hX : sb->hY)[(size_t)e] = sum3(fa[0] * m[0], fa[1] * m[1], fa[2] * m[2]);
            }
        }
        // each triangle's width: `width`, at least one target texel of it (tri_areas_3d over |tri_areas_2d|)
        sb->Wt.resize((size_t)T);
        for (int64_t t = 0; t < T; t++) {
            const double *p0 = P(t, 0), *p1 = P(t, 1), *p2 = P(t, 2);
            double a[3], b[3];
            for (int k = 0; k < 3; k++) {
                a[k] = p1[k] - p0[k];
                b[k] = p2[k] - p0[k];
            }
            const double cr[3] = {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
            const double a3 = 0.5 * std::sqrt(dot3(cr, cr));
            const double *uv = in->uvpx + 6 * t;
            const double ux = uv[2] - uv[0], uy = uv[3] - uv[1], vx = uv[4] - uv[0], vy = uv[5] - uv[1];
            const double a2 = 0.5 * (ux * vy - uy * vx);
            const double texel = std::sqrt(a3 / std::fabs(a2));
            const double tx = (use[t] && std::isfinite(texel)) ? texel : 0.0;
            sb->Wt[(size_t)t] = vmax(in->width, tx);
        }
        sb->start.assign((size_t)(T + 1), 0);
        if (in->kd) {  // the candidates: the edges with a point (spaced at most `width`) near each triangle of `use`
            const double step = std::max(in->width, 1e-6);
            std::vector<int64_t> ns((size_t)ne), first((size_t)ne + 1, 0);
            double half = 0.0;
            for (int64_t e = 0; e < ne; e++) {
                double c = std::ceil(L[(size_t)e] / step);
                c = vclip(c, 1.0, (double)in->max_samples);
                ns[(size_t)e] = (int64_t)c;
                first[(size_t)e + 1] = first[(size_t)e] + ns[(size_t)e];
                half = std::max(half, L[(size_t)e] / (double)ns[(size_t)e]);
            }
            half = half / 2;
            const int64_t np_ = first[(size_t)ne];
            std::vector<double> pts((size_t)(3 * np_));
            std::vector<int64_t> owner((size_t)np_);
            for (int64_t e = 0; e < ne; e++)
                for (int64_t s = 0; s < ns[(size_t)e]; s++) {
                    const int64_t p = first[(size_t)e] + s;
                    owner[(size_t)p] = e;
                    const double f = ((double)s + 0.5) / (double)ns[(size_t)e];
                    for (int k = 0; k < 3; k++)
                        pts[(size_t)(3 * p + k)] = sb->A[(size_t)(3 * e + k)] + dvec[(size_t)(3 * e + k)] * f;
                }
            KdTree kd;
            kd.init(pts.data(), np_);
            std::vector<std::vector<int64_t>> lists((size_t)T);
            int32_t rc = parallel(T, threads, [&](int64_t b, int64_t e_) {
                std::vector<int64_t> got;
                for (int64_t t = b; t < e_; t++) {
                    if (!use[t]) continue;
                    const double *p0 = P(t, 0), *p1 = P(t, 1), *p2 = P(t, 2);
                    double cen[3], rad = -std::numeric_limits<double>::infinity();
                    for (int k = 0; k < 3; k++) cen[k] = ((p0[k] + p1[k]) + p2[k]) / 3.0;
                    for (const double *q : {p0, p1, p2}) {
                        const double v[3] = {q[0] - cen[0], q[1] - cen[1], q[2] - cen[2]};
                        rad = vmax(rad, std::sqrt(dot3(v, v)));
                    }
                    got.clear();
                    kd.range(cen, (rad + sb->Wt[(size_t)t]) + half, [&](int64_t p) { got.push_back(owner[(size_t)p]); });
                    std::sort(got.begin(), got.end());
                    got.erase(std::unique(got.begin(), got.end()), got.end());
                    lists[(size_t)t] = got;
                }
            });
            if (rc != FSS_AO_COPY_OK) {
                delete sb;
                return rc;
            }
            for (int64_t t = 0; t < T; t++) sb->start[(size_t)t + 1] = sb->start[(size_t)t] + (int64_t)lists[(size_t)t].size();
            sb->cand.reserve((size_t)sb->start[(size_t)T]);
            for (auto &l : lists) sb->cand.insert(sb->cand.end(), l.begin(), l.end());
            counts[1] = sb->start[(size_t)T];
        }
        *built = sb;
    } catch (const std::bad_alloc &) {
        delete sb;
        return FSS_AO_COPY_E_MEMORY;
    } catch (...) {
        delete sb;
        return FSS_AO_COPY_E_INTERNAL;
    }
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API int32_t fss_ao_soften_take(fss_ao_soften_built *sb, int64_t *E, double *A, double *B, double *mX,
                                           double *mY, double *hX, double *hY, uint8_t *convex, double *Wt,
                                           int64_t *start, int64_t *cand) {
    if (!sb) return FSS_AO_COPY_E_ARGS;
    const size_t ne = sb->convex.size();
    const bool kd = !sb->start.empty() && sb->start.back() > 0;
    if ((ne && (!E || !A || !B || !mX || !mY || !hX || !hY || !convex)) || (sb->n_tris && ne && !Wt) ||
        (ne && !start) || (kd && !cand)) {
        delete sb;
        return FSS_AO_COPY_E_ARGS;
    }
    if (ne) {
        std::memcpy(E, sb->E.data(), sb->E.size() * sizeof(int64_t));
        std::memcpy(A, sb->A.data(), sb->A.size() * sizeof(double));
        std::memcpy(B, sb->B.data(), sb->B.size() * sizeof(double));
        std::memcpy(mX, sb->mX.data(), sb->mX.size() * sizeof(double));
        std::memcpy(mY, sb->mY.data(), sb->mY.size() * sizeof(double));
        std::memcpy(hX, sb->hX.data(), sb->hX.size() * sizeof(double));
        std::memcpy(hY, sb->hY.data(), sb->hY.size() * sizeof(double));
        std::memcpy(convex, sb->convex.data(), ne);
        std::memcpy(Wt, sb->Wt.data(), sb->Wt.size() * sizeof(double));
        std::memcpy(start, sb->start.data(), sb->start.size() * sizeof(int64_t));
    }
    if (kd) std::memcpy(cand, sb->cand.data(), sb->cand.size() * sizeof(int64_t));
    delete sb;
    return FSS_AO_COPY_OK;
}

FSS_AO_COPY_API void fss_ao_soften_free(fss_ao_soften_built *sb) { delete sb; }

}  // extern "C"
