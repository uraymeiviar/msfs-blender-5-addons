/* fss_ao_copy: the per-pixel work of AO Bake's Apply copy (fss_blender_tools/ao_bake_core.py, copy_master) in C++,
 * the opening of a master into its tiled page files (open_master; fss_ao_open.cpp), PNG files written on several
 * threads and read (PngRowWriter, read_png; fss_ao_png.cpp), the bake's composition of a master and its .ao.map
 * writer (compose_block, MapRowWriter; fss_ao_compose.cpp), and Refresh's scene rule geometry and mesh hash
 * (ao_bake_store's near and moves_against, ao_bake_core.mesh_hash; fss_ao_scene.cpp).
 *
 * Plain C interface, loaded with ctypes (fss_blender_tools/ao_bake_copy.py). The caller owns every buffer; the
 * library allocates only internally (freed before each call returns), throws nothing across the boundary, keeps no
 * global state, and its results do not depend on the thread count. Float64 throughout, the same operations in the
 * same order as the numpy copy, so the results are bit-identical to it (apply-native-copy journal, Session 2).
 *
 * Coordinates: target pixels (X, Y) are integers, pixel (X, Y) spans X..X+1, Y..Y+1; master pixel (x, y) has its
 * centre at (x + 0.5, y + 0.5); arrays are row-major [y][x] (row 0 at the bottom, as in the add-on).
 */
#ifndef FSS_AO_COPY_H
#define FSS_AO_COPY_H

#include <stdint.h>
#include <wchar.h>

#ifdef _WIN32
#define FSS_AO_COPY_API __declspec(dllexport)
#else
#define FSS_AO_COPY_API
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define FSS_AO_COPY_VERSION 18

#define FSS_AO_COPY_OK 0
#define FSS_AO_COPY_E_ARGS (-1)     /* a null pointer, a size or a level out of range */
#define FSS_AO_COPY_E_MEMORY (-2)   /* an internal allocation failed */
#define FSS_AO_COPY_E_INTERNAL (-3) /* anything else (a thread could not start) */
#define FSS_AO_COPY_E_IO (-4)       /* a file could not be opened, read, created, sized or mapped (a full disk) */
#define FSS_AO_COPY_E_FORMAT (-5)   /* a file truncated or corrupt, or its size not the layout's */
#define FSS_AO_COPY_E_LIBRARY (-6)  /* libjxl could not be loaded from the folder given */
#define FSS_AO_COPY_E_UNSUPPORTED (-7) /* a PNG this library does not read (a palette, interlace, another depth) */
#define FSS_AO_COPY_E_SPACE (-8)    /* an output buffer too small: the size it needs is returned */
#define FSS_AO_COPY_E_STOPPED (-9)  /* fss_ao_copy_run: stopped by its flag (Cancel) */

#define FSS_AO_COPY_MAX_LEVEL 64 /* sub-samples per pixel axis at most */

/* The master as copy_master reads it. Every field is 8 bytes (no padding between fields). */
typedef struct fss_ao_master {
    int64_t W, H;             /* master size, px */
    int64_t tile;             /* 0: image and code row-major (H, W); else square tiles of `tile` px (a power of two),
                                 tile (ty, tx) at index ty * tiles_x + tx, its pixels row-major (open_master's page
                                 files) */
    int64_t tiles_x;          /* tiles per row (tile > 0) */
    const uint16_t *image;    /* the AO, 0..65535 */
    const int32_t *code;      /* the map codes: (face + 1) * 2 + filled */
    const double *muv;        /* (n_tris, 3, 2) master px of each triangle's corners */
    const int64_t *island;    /* (n_tris) island of each triangle (-1: none) */
    const int64_t *rects;     /* (n_rects, 4) island rectangles x, y, w, h */
    int64_t n_rects;
    const double *tri_normal; /* (n_tris, 3) unit normals */
    int64_t n_tris;
    double surface_cos;       /* surface != 0: texels of faces whose normal is within this cosine count */
    int64_t surface;          /* 1: the surface-aware bilinear read (_surface_bilinear); 0: plain bilinear */
    /* interface version 14 (bake panel journal, hand-off B): a master of interlocked islands; runs null: rectangles */
    const int32_t *runs;      /* (n_runs, 4) the islands' territories: island, y, x0, x1 (x1 exclusive), sorted by
                                 island, y, x0; a read counts inside its island's runs instead of its rectangle */
    const int64_t *run_start; /* (n_run_islands + 1) where each island's runs start */
    int64_t n_run_islands;
} fss_ao_master;

/* The library's version (FSS_AO_COPY_VERSION). */
FSS_AO_COPY_API int32_t fss_ao_copy_version(void);

/* Inside pixels (copy_master's inside_step, outside_mode 'tri'): for each pixel n, at target pixel px[2n], px[2n+1]
 * with owner triangle owner[n] (indices into uvpx and the master's triangles) and level[n] = L: the L x L sub-samples,
 * those whose owner (the last triangle covering them, rasterize_ids on the grid of L x L samples per pixel that starts
 * at the pixel origin[2n], origin[2n+1] of the pixel's group) is owner[n] read from the master and averaged; none:
 * the value at the pixel's centre. uvpx: (master->n_tris, 3, 2) target px. out[n]: the value; *clamped: the number of
 * sub-samples whose read was clamped (info['clamped_inside_points']). threads: 1 to 1024. */
FSS_AO_COPY_API int32_t fss_ao_copy_inside(const fss_ao_master *master, const double *uvpx, int64_t n_px,
                                           const int64_t *px, const int64_t *owner, const int64_t *level,
                                           const int64_t *origin, int64_t threads, double *out, int64_t *clamped);

/* fss_ao_copy_inside_blend (interface version 7, auto-bake decision 108): as fss_ao_copy_inside, but each sub-sample is
 * read on the triangle covering it (the last that covers it, as rasterize_ids: any triangle, not only the owner) at its
 * own barycentric point, and every covered sub-sample is averaged, so a pixel across several faces gets their mix in
 * proportion to their area in it. Sub-samples no triangle covers are left out; none covered: the owner read at the
 * pixel centre, as fss_ao_copy_inside. */
FSS_AO_COPY_API int32_t fss_ao_copy_inside_blend(const fss_ao_master *master, const double *uvpx, int64_t n_px,
                                                 const int64_t *px, const int64_t *owner, const int64_t *level,
                                                 const int64_t *origin, int64_t threads, double *out,
                                                 int64_t *clamped);

/* fss_ao_copy_inside_filter (interface version 8, auto-bake decision 109): fss_ao_copy_inside_blend with an edge
 * filter: 0 box (equal weights: fss_ao_copy_inside_blend), 1 adaptive: a pixel whose sub-samples lie on several faces
 * weights each by (1 - s 2|dx|)(1 - s 2|dy|), dx, dy its offset from the pixel centre in pixels, s the largest angle
 * between those faces' normals over 90 degrees (at most 1); a pixel on one face keeps equal weights. */
FSS_AO_COPY_API int32_t fss_ao_copy_inside_filter(const fss_ao_master *master, const double *uvpx, int64_t n_px,
                                                  const int64_t *px, const int64_t *owner, const int64_t *level,
                                                  const int64_t *origin, int64_t threads, int64_t filter, double *out,
                                                  int64_t *clamped);

/* Padding pixels: for each pixel n at target pixel px[2n], px[2n+1], the L x L points (L = level[n]) of the pixel in
 * the UV triangle tri_uv[n] (3 x 2 target px), their barycentrics clamped onto it and renormalized, read on the
 * master's triangle src[n], averaged. *clamped: the points whose read was clamped. */
FSS_AO_COPY_API int32_t fss_ao_copy_padding(const fss_ao_master *master, int64_t n_px, const int64_t *px,
                                            const int64_t *src, const double *tri_uv, const int64_t *level,
                                            int64_t threads, double *out, int64_t *clamped);

/* Apply's per-pixel work around the copy (interface version 4, apply-native-copy journal Sessions 10 and 11; source in
 * fss_ao_pixels.cpp and, for Soften, fss_ao_copy.cpp). Each equals the Python function it replaces bit for bit, for
 * any thread count (threads 1 to 1024; threads split rows or pixels, never one result). */

/* rasterize_ids(uvpx, W, H, k, x0, y0, eps): the owner (the last triangle whose integer sample box contains the sample
 * and whose barycentrics are all at least -eps) of each of the (H * k) x (W * k) samples of the grid of W x H target
 * pixels from pixel (x0, y0), k x k samples per pixel at (x0 + (a + 0.5) / k, y0 + (b + 0.5) / k); count: how many
 * triangles cover each sample. uvpx: (n_tris, 3, 2) target px. select 1: only the triangles raster_window takes
 * (tris_in_window, a margin of 1 px), which gives the same owners and counts. label null: owner gets the triangle's
 * index; else label[t]. keep 0: owner set to -1 and count to 0 first; keep 1: only the covered samples written and
 * count added to (island_labels' merge of several meshes). count may be null. owner, count: row-major, row 0 at y0. */
FSS_AO_COPY_API int32_t fss_ao_copy_raster_ids(const double *uvpx, int64_t n_tris, int64_t x0, int64_t y0, int64_t W,
                                               int64_t H, int64_t k, double eps, int64_t select, const int64_t *label,
                                               int64_t keep, int64_t threads, int64_t *owner, int32_t *count);

/* dilate_ids(owner, iterations, allowed): owners (>= 0) grown into the pixels without one (< 0) by `iterations`
 * 8-neighbour steps, the directions in dilate_ids' order (the first that has an owner at the start of the step gives
 * it); allowed (H x W, 0 or 1) may be null. out_owner: the owners; out_steps: 0 where an owner was, the step at which
 * one came, -1 where none came. Every array H x W row-major. */
FSS_AO_COPY_API int32_t fss_ao_copy_dilate(const int64_t *owner, int64_t W, int64_t H, int64_t iterations,
                                           const uint8_t *allowed, int64_t threads, int64_t *out_owner,
                                           int64_t *out_steps);

/* uv_islands(wtris, uv, tol): the island label (0 ..) of each triangle; triangles sharing an edge (welded vertex ids
 * wtris, (n_tris, 3)) whose UVs (uv, (n_tris, 3, 2)) agree within tol at both ends are in one island. The same
 * union-find in the same order as the Python code (the edges in the order of their first appearance), the labels the
 * roots ranked (np.unique). The union-find is serial; threads compare the UVs of the edge pairs. */
FSS_AO_COPY_API int32_t fss_ao_copy_uv_islands(const int64_t *wtris, const double *uv, int64_t n_tris, double tol,
                                               int64_t threads, int64_t *label);

/* The folds of Soften Sharp Edges (ao_bake_core.soften_context). Every field 8 bytes. */
typedef struct fss_ao_soften {
    int64_t n_edges;
    const int64_t *E;      /* (n_edges, 6): t1, i1, j1, t2, iy, jy (the two faces and their corners at the edge) */
    const double *A;       /* (n_edges, 3) the edge's ends */
    const double *B;
    const double *mX;      /* (n_edges, 3) each face's direction away from the edge, in its plane */
    const double *mY;
    const double *hX;      /* (n_edges) each face's height over the edge */
    const double *hY;
    const uint8_t *convex; /* (n_edges) 1: convex */
    int64_t n_tris;        /* the master's n_tris */
    const int64_t *start;  /* (n_tris + 1) each triangle's candidates: cand[start[t] .. start[t + 1]) */
    const int64_t *cand;   /* edges */
    const double *Wt;      /* (n_tris) the width each triangle softens over, m */
    int64_t n_verts;
    const double *pos;     /* (n_verts, 3) */
    const int64_t *tris;   /* (n_tris, 3) */
    double surface_cos;    /* _soften's surface_cos */
} fss_ao_soften;

/* _soften(sc, tri_ids, P3, vals, read, tri_normal, surface_cos): the n values vals at points P3 (n, 3) on triangles
 * tri_ids softened near the folds, the master read as copy_master's read() (fss_ao_copy_read) with the master's
 * tri_normal; out[n] the values, *changed the points changed. Its (1 - x) ** 3 is the pow of ucrtbase.dll, the C
 * runtime numpy calls (the static runtime's pow differs from it in the last bit), loaded from System32 for the call:
 * FSS_AO_COPY_E_LIBRARY when it cannot be. */
FSS_AO_COPY_API int32_t fss_ao_copy_soften(const fss_ao_master *master, const fss_ao_soften *soften, int64_t n,
                                           const int64_t *tri_ids, const double *P3, const double *vals,
                                           int64_t threads, double *out, int64_t *changed);

/* The copy of one master (interface version 11, light-occlusion journal decision 46; source in fss_ao_master.cpp):
 * the Python that ran per master around the calls above, in C++. */

/* A hinge (_hinged_uv): u's UV triangle (3 x 2 target px, into out) laid flat across the edge of t opposite corner k;
 * 0, or an error code. A caller's function (the Python fit, ao_bake_core.COPY_FIT 'PYTHON') is called on the thread
 * that called fss_ao_copy_window or fss_ao_copy_run, never on another. */
typedef int32_t (*fss_ao_hinge_fn)(void *user, int64_t t, int64_t k, int64_t u, double *out);

/* The mesh of a copy (copy_master's arguments and copy_context). Every field 8 bytes. */
typedef struct fss_ao_copy_mesh {
    int64_t n_tris;           /* the master's triangles (tri_src's) */
    const double *uvpx;       /* (n_tris, 3, 2) target px (-1e6 for the triangles not in the set) */
    int64_t n_verts;
    const double *pos;        /* (n_verts, 3) world positions */
    const int64_t *tris;      /* (n_tris, 3) */
    const int64_t *wt;        /* (n_tris, 3) welded vertex ids */
    const int64_t *nb;        /* (n_tris, 3) the neighbour across the edge opposite each corner, -1 none */
    const double *tri_normal; /* (n_tris, 3) unit normals */
    const int64_t *kt;        /* (n_tris) sub-samples per pixel axis */
    const int64_t *kt_raw;    /* (n_tris) before the cap (counts only; may be null) */
} fss_ao_copy_mesh;

/* copy_master's rule. Every field 8 bytes. */
typedef struct fss_ao_copy_rule {
    int64_t padding;              /* px of padding */
    int64_t kmax;                 /* the cap of kt (the count of pixels at it) */
    int64_t blend;                /* 1: decision 108 (inside pixels across faces blended) */
    int64_t blend_min;            /* BLEND_MIN_LEVEL */
    int64_t filter;               /* with blend: 0 box, 1 adaptive, 2 wide */
    double fold_cos;              /* decision 78: padding beyond a fold sharper than this continues its own face */
    int64_t chunk;                /* sub-samples of a block of inside pixels of one level (COPY_CHUNK) */
    double soft_cos;              /* unused (Soften's angle is the soften struct's surface_cos) */
    const fss_ao_soften *soften;  /* Soften Sharp Edges, or null */
    fss_ao_hinge_fn hinge;        /* null: the C++ fit (fss_ao_copy_hinge) */
    void *hinge_user;
    int64_t touch;                /* interface version 13, auto-bake decision 118: 1: every texel a triangle touches
                                     (their interiors overlap) whose centre no triangle covers is padding step 1 and
                                     takes the value of the touching triangle nearest its centre (ties: the lowest
                                     index; the flat read on it, clamped onto it, no hinge); the steps beyond grow from
                                     the owned texels' neighbours and the touched texels alike, up to `padding` (none
                                     with padding 0). 0: the rule before it (the owners' 8-neighbour growth alone) */
} fss_ao_copy_rule;

/* copy_master(pos, tris, uvpx, tisl, master, (x0, y0, w, h), ...) for n_comp masters of one layout (a channel's
 * components): out (n_comp x h x w; -1 where nothing is written), owner and steps (h x w int64), count (h x w int32),
 * stats[10]: inside_px, padding_px, clamped_inside_points, clamped_padding_points, padding_without_neighbour,
 * padding_at_folds, stacked_px (0 here), softened_px (the last component's), px_at_k_cap, touched_px (rule->touch:
 * the padding texels a triangle touches); levels[65]: the inside pixels at each level; dist (h x w, may be null;
 * interface version 13): a touched texel's distance from its centre to its triangle, px, -1 elsewhere.
 * Bit-identical to the numpy code it replaced (with the Python hinge and rule->touch 0). */
FSS_AO_COPY_API int32_t fss_ao_copy_window(const fss_ao_master *masters, int64_t n_comp, const fss_ao_copy_mesh *mesh,
                                           const fss_ao_copy_rule *rule, int64_t x0, int64_t y0, int64_t w, int64_t h,
                                           int64_t threads, double *out, int64_t *owner, int64_t *steps,
                                           int32_t *count, int64_t *stats, int64_t *levels, double *dist);

/* One master of apply_set_steps (its worker's bands). Every field 8 bytes. */
typedef struct fss_ao_copy_job {
    int64_t W, H;                    /* the target */
    int64_t x0, y0, w, h;            /* the master's crop */
    int64_t band_rows, halo;         /* target rows per band, the halo copied around a band */
    double flat;                     /* NaN, or every value LO's mean (light-occlusion journal decision 24) */
    double strength;                 /* AO Strength (1: as baked; decision 106) */
    int64_t n_q;                     /* the target's components (the inside values kept of the first n_q) */
    const volatile int64_t *stop;    /* not 0: stop at the next band or stage (may be null) */
    volatile double *progress;       /* the share of the crop's rows done (may be null) */
    const volatile int64_t *running; /* the workers copying now (may be null: 1) */
    int64_t threads_all;             /* a band's threads: threads_fixed when > 0, else */
    int64_t threads_min;             /*   max(min(threads_min, threads_all), threads_all / running) */
    int64_t threads_fixed;
} fss_ao_copy_job;

typedef struct fss_ao_copy_result fss_ao_copy_result; /* opaque; freed by fss_ao_copy_result_take or _free */

/* The bands of a master's crop, each copied with its halo (fss_ao_copy_window), LO's mean and AO Strength applied,
 * the values quantized (rint(clip(v, 0, 1) x 65535)): the inside texels (owner >= 0, a value) and the padding texels
 * (no owner, 1 to padding steps, a value) of the band's rows. counts[4]: inside texels, padding texels, stacked_px,
 * softened_px (each band's window, halo included). FSS_AO_COPY_E_STOPPED when job->stop was set (nothing kept).
 * A padding texel's step (pend_step): with rule->touch 0 its step; with rule->touch 1 (interface version 13, auto-bake
 * decision 118) its priority key, step x FSS_AO_COPY_PAD_KEY + sub, sub a touched texel's distance to its triangle in
 * 1 / FSS_AO_COPY_PAD_KEY px (floor(dist x FSS_AO_COPY_PAD_KEY), at most FSS_AO_COPY_PAD_KEY - 2), the others
 * FSS_AO_COPY_PAD_KEY - 1: between masters the smaller key wins (a touched texel before another's step 1, the
 * nearer of two touching). */
#define FSS_AO_COPY_PAD_KEY 1048576
FSS_AO_COPY_API int32_t fss_ao_copy_run(const fss_ao_master *masters, int64_t n_comp, const fss_ao_copy_mesh *mesh,
                                        const fss_ao_copy_rule *rule, const fss_ao_copy_job *job,
                                        fss_ao_copy_result **result, int64_t *counts);

/* The run's results copied out and freed: inside (h x w, 0 or 1), vals (min(n_comp, n_q) x inside texels, in
 * row-major order), the padding texels' flat target index (row x W + column), step (int32) and values (n_comp x
 * padding texels), in row-major order. */
FSS_AO_COPY_API int32_t fss_ao_copy_result_take(fss_ao_copy_result *result, uint8_t *inside, uint16_t *vals,
                                                int64_t *pend_idx, int32_t *pend_step, uint16_t *pend_vals);
FSS_AO_COPY_API void fss_ao_copy_result_free(fss_ao_copy_result *result);

/* soften_context's inputs. Every field 8 bytes. */
typedef struct fss_ao_soften_in {
    int64_t n_tris;
    int64_t n_verts;
    const double *pos;        /* (n_verts, 3) */
    const int64_t *tris;      /* (n_tris, 3) */
    const int64_t *wt;        /* (n_tris, 3) welded */
    const double *tri_normal; /* (n_tris, 3) */
    const double *uvpx;       /* (n_tris, 3, 2) target px */
    const uint8_t *use;       /* (n_tris) the texture set's */
    const double *cn;         /* (n_tris, 3, 3) corner normals, or null (every fold smooth) */
    double sharp_cos;
    double width;             /* m */
    int64_t max_samples;
    int64_t kd;               /* 1: the candidates here (a range search in float64); 0: the caller's */
} fss_ao_soften_in;

typedef struct fss_ao_soften_built fss_ao_soften_built; /* opaque; freed by fss_ao_soften_take or _free */

/* soften_context: the folds (E, A, B, mX, mY, hX, hY, convex as fss_ao_soften, in edge_groups' order), the widths Wt
 * (n_tris), and with kd 1 the candidates (start, n_tris + 1; cand). counts[2]: the folds, the candidates. */
FSS_AO_COPY_API int32_t fss_ao_soften_build(const fss_ao_soften_in *in, int64_t threads, fss_ao_soften_built **built,
                                            int64_t *counts);
FSS_AO_COPY_API int32_t fss_ao_soften_take(fss_ao_soften_built *built, int64_t *E, double *A, double *B, double *mX,
                                           double *mY, double *hX, double *hY, uint8_t *convex, double *Wt,
                                           int64_t *start, int64_t *cand);
FSS_AO_COPY_API void fss_ao_soften_free(fss_ao_soften_built *built);

/* _neighbours(wt): the neighbour (n_tris, 3) across the edge opposite each corner (-1 none), edge_groups' choice. */
FSS_AO_COPY_API int32_t fss_ao_copy_neighbours(const int64_t *wt, int64_t n_tris, int64_t *nb);

/* The cover of a window: mask (h x w) 1 where raster_window's owner of the triangles uvpx (n_tris, 3, 2) is >= 0,
 * rasterized band_rows rows at a time. */
FSS_AO_COPY_API int32_t fss_ao_copy_cover(const double *uvpx, int64_t n_tris, int64_t x0, int64_t y0, int64_t w,
                                          int64_t h, int64_t band_rows, int64_t threads, uint8_t *mask);

/* _hinged_uv in C++ (decision 46: its least squares by a Jacobi rotation, not numpy's lstsq). */
FSS_AO_COPY_API int32_t fss_ao_copy_hinge(const fss_ao_copy_mesh *mesh, int64_t t, int64_t k, int64_t u, double *out);

/* Apply's Occlusion (interface version 10, light-occlusion journal decisions 38 and 39): the AO and the LO of a target
 * combined per texel, the arithmetic of the Preview's nodes (ao_bake_preview.build) in float64 on the 16-bit values:
 * ao = AO / 65535, lo = LO / 65535, M = min(1, max(0, level x pow(lo / pivot, contrast))) (pow: ucrtbase's, numpy's),
 * formula 1: v = base x ao + (1 - base) x M; formula 2: v = ao x (base + (1 - base) x M); out = rint(min(1, max(0, v))
 * x 65535) (round half to even). no_lo (may be null): 1 where the texel has no LO value, out = the AO there. W x H
 * texels row-major, rows split over the threads (1 to 1024); out may be ao. pivot > 0. FSS_AO_COPY_E_LIBRARY when
 * ucrtbase's pow cannot be loaded. */
FSS_AO_COPY_API int32_t fss_ao_occlusion(const uint16_t *ao, const uint16_t *lo, const uint8_t *no_lo, int64_t W,
                                         int64_t H, int64_t formula, double level, double contrast, double pivot,
                                         double base, int64_t threads, uint16_t *out);

/* The bake's post-processing (interface version 5, bake-post-native journal; source in fss_ao_compose.cpp). */

/* A master's layout as compose_block reads it (ao_bake_core.build_master's dict). Every field 8 bytes. */
typedef struct fss_ao_compose_layout {
    int64_t fill;              /* FILL: the steps of the nearest fill and of the face map's growth */
    int64_t corner_excess;     /* int(CORNER_EXCESS * 65535): the corner rule's excess in 16-bit values */
    const int64_t *rects;      /* (n_rects, 4) island rectangles x, y, w, h */
    int64_t n_rects;
    const double *core_uv;     /* (n_core, 3, 2) master px: muv[core_tris] */
    const int64_t *core_face;  /* (n_core) core_tris */
    int64_t n_core;
    const double *skirt_uv;    /* (n_skirt, 3, 2) master px */
    const int64_t *skirt_face; /* (n_skirt) skirt_src */
    int64_t n_skirt;           /* 0 when the master has no skirt */
    const int64_t *corner;     /* (n_corner, 4) the corner rule's pairs cy, cx, iy, ix, sorted by cy */
    int64_t n_corner;
    /* interface version 14 (bake panel journal, hand-off B): interlocked islands; n_runs 0: the rectangles */
    const int32_t *runs;       /* (n_runs, 4) the islands' territories: island, y, x0, x1 (x1 exclusive), sorted by
                                  y, x0, no two overlapping; they take the rectangles' place */
    int64_t n_runs;
    const int64_t *skirt_island; /* (n_skirt) with runs: each skirt triangle's island; its face is drawn only in that
                                    island's territory (the last skirt triangle covering a pixel) */
} fss_ao_compose_layout;

/* compose_block(m, M16e, baked_e, ex0, ey0, (x0, y0, w, h)): the composition of the window x0, y0, w, h of a master
 * from the block of ew x eh px around it whose bottom-left pixel is (ex0, ey0): values (uint16) and baked (0 or 1) of
 * the block, row-major with row strides in elements, row 0 at ey0. The corner rule, the nearest fill of FILL steps
 * inside the rectangles, the face map (core faces, then skirt faces inside rectangles, grown FILL steps inside
 * rectangles); out (h x w, row stride out_stride elements): out_values, and when not null out_filled (0 or 1),
 * out_face (-1 for none) and out_code ((face + 1) * 2 + filled, the .ao.map's code); counts[4]: nearest_fill_px,
 * rect_px_unfilled, rect_px, corner_px. Equal to the Python code for any thread count (threads 1 to 1024: a team for
 * the call splits rows). */
FSS_AO_COPY_API int32_t fss_ao_compose_block(const fss_ao_compose_layout *layout, const uint16_t *values,
                                             int64_t values_stride, const uint8_t *baked, int64_t baked_stride,
                                             int64_t ex0, int64_t ey0, int64_t ew, int64_t eh, int64_t x0, int64_t y0,
                                             int64_t w, int64_t h, int64_t threads, uint16_t *out_values,
                                             uint8_t *out_filled, int32_t *out_face, int32_t *out_code,
                                             int64_t out_stride, int64_t *counts);

/* What a map writer did (every field 8 bytes). */
typedef struct fss_ao_map_stats {
    double seconds;         /* open to close */
    double wait_seconds;    /* time write() waited for room in the queue */
    double deflate_seconds; /* time in deflate and the file's writes */
    int64_t threads;        /* 1: compressed on a thread beside the caller; 0: in the caller */
    int64_t raw_bytes;      /* the rows' bytes */
    int64_t file_bytes;     /* the file */
} fss_ao_map_stats;

typedef struct fss_ao_map_writer fss_ao_map_writer; /* opaque; freed by fss_ao_map_close or fss_ao_map_abort */

/* A master's .ao.map (ao_bake_core.MapRowWriter) created at path (replaced if there): "FSSAOMAP", then version 1, W, H
 * and 0 as little-endian uint32, then one zlib stream (deflateInit2 at `level`, a 32 KiB window, memLevel 8, the
 * default strategy: zlib.compressobj(level)) of the H rows of W int32 codes from the top, compressed with Z_NO_FLUSH
 * as they come and finished at close. threads 2 or more: on one thread beside the caller (write() copies the rows and
 * returns, waiting while 3 writes are queued); 1: in write() itself. message (UTF-8) gets the reason of an error. */
FSS_AO_COPY_API int32_t fss_ao_map_open(const wchar_t *path, int64_t W, int64_t H, int64_t level, int64_t threads,
                                        fss_ao_map_writer **writer, char *message, int64_t message_size);

/* n rows in file order (the top first), each W int32 codes; row r at rows + r * stride (stride in elements, may be
 * negative). On an error the file is closed and removed; the handle stays until close or abort. */
FSS_AO_COPY_API int32_t fss_ao_map_write(fss_ao_map_writer *writer, const int32_t *rows, int64_t n, int64_t stride,
                                         char *message, int64_t message_size);

/* The queued rows compressed, the stream finished, the file closed. An error (fewer rows than H, a write that failed):
 * the file removed. The handle is freed in every case. stats may be null. */
FSS_AO_COPY_API int32_t fss_ao_map_close(fss_ao_map_writer *writer, fss_ao_map_stats *stats, char *message,
                                         int64_t message_size);

/* Stopped, closed and removed; the handle freed. */
FSS_AO_COPY_API void fss_ao_map_abort(fss_ao_map_writer *writer);

/* Refresh's scene rule (interface version 6, bake-post-native journal Sessions 4 and 5; source in fss_ao_scene.cpp):
 * ao_bake_store._rule_tools' near and moves_against, many objects in one call, with numpy's order of operations (the
 * same keep or drop as the Python code; gaps equal to it but for rounding). Threads split the objects or pairs. */

/* One Refresh pass's candidates (every field 8 bytes): motion()'s rows. */
typedef struct fss_ao_scene {
    int64_t n_rows;          /* the candidates */
    int64_t n_poses;         /* 1 + the sampled frames (motion()'s M.shape[1]) */
    const double *M;         /* (n_rows, n_poses, 4, 4) world matrices, pose 0 the current frame */
    const uint8_t *moving;   /* (n_rows) motion()'s moving */
    const double *now;       /* (n_rows, 4, 4) matrix_world after motion() (the world boxes now) */
    const double *corners;   /* (n_rows, 8, 3) bound_box, object space */
    int64_t n_occ;           /* the occluders */
    const int64_t *occ_rows; /* (n_occ) their rows, in the order of their names */
    double ortho_tol;        /* ORTHO_TOL: axes further from square have no own box */
    double motion_tol;       /* MOTION_TOL */
} fss_ao_scene;

/* What fss_ao_scene_near decided, for the report of near cases (every field 8 bytes). */
typedef struct fss_ao_near_stats {
    double closest_world; /* the smallest |world-box gap - distance| of every occluder tested */
    double closest_own;   /* the smallest |own-box gap - distance| */
    int64_t within;       /* tests whose gap lay within 1e-9 m of the distance */
    int64_t world_tests;  /* (object, occluder) world-box tests */
    int64_t own_tests;    /* own-box tests (the smallest over the poses counted once) */
} fss_ao_near_stats;

/* near(obj, which, distance, gaps) for n objects: row rows[q], which[q] 0 'now' (the world boxes now, the own boxes at
 * the current frame), 1 'swept' (a moving object's world box over its poses; the own boxes at each pose, the smallest
 * gap counting, unless the object and every occluder whose world box is near are still), the distance, self_occ[q]
 * its index among the occluders or -1. Out: the occluders kept for object q are out_occ[offsets[q] .. offsets[q + 1])
 * (indices among the occluders, in their order) with their gaps out_gap (decision 70: the larger of the world-box
 * and own-box gaps, m); offsets has n + 1 entries. FSS_AO_COPY_E_SPACE when offsets[n] > capacity (offsets set, call
 * again with that capacity). stats may be null. */
FSS_AO_COPY_API int32_t fss_ao_scene_near(const fss_ao_scene *scene, int64_t n, const int64_t *rows,
                                          const int64_t *which, const double *distance, const int64_t *self_occ,
                                          int64_t threads, int64_t *offsets, int64_t *out_occ, double *out_gap,
                                          int64_t capacity, fss_ao_near_stats *stats);

/* moves_against for n pairs (rows a = pairs[2k], b = pairs[2k + 1]): out[k] 1 when one of them moves and b's placement
 * relative to a at the current frame (inv(M[a, 0]) @ M[b, 0]) differs at some pose by more than motion_tol. inv:
 * (n_rows, 4, 4), numpy's np.linalg.inv of M[a, 0] at every row a of a pair where a or b moves (other rows not read).
 * *closest (may be null): the smallest |largest difference - motion_tol| of the pairs that move. */
FSS_AO_COPY_API int32_t fss_ao_scene_moves(const fss_ao_scene *scene, int64_t n, const int64_t *pairs,
                                           const double *inv, int64_t threads, uint8_t *out, double *closest);

/* Tests: oriented_boxes_at(lo, hi, mats) of n boxes (lo, hi (n, 3), mats (n, 4, 4)): centres (n, 3), unit axes as
 * columns (n, 3, 3), half sizes (n, 3), ok (n). */
FSS_AO_COPY_API int32_t fss_ao_scene_boxes(int64_t n, const double *lo, const double *hi, const double *mats,
                                           double ortho_tol, double *centres, double *axes, double *halves,
                                           uint8_t *ok);

/* Tests: oriented_gaps((centre, axes, halves), centres, others, other_halves) of k boxes into out (k). */
FSS_AO_COPY_API int32_t fss_ao_scene_gaps(const double *centre, const double *axes, const double *halves, int64_t k,
                                          const double *centres, const double *others, const double *other_halves,
                                          double *out);

/* mesh_hash(ev) (decision 17): SHA-1 of the n_tris int64 vertex ids as int32, the n_co float64 positions as float32
 * and the n_cn float64 corner normals rounded as np.round(x, 4) + 0.0, as float32, one stream; digest: its 20 bytes.
 * threads: the corner normals converted on threads. impl 0: the SHA instructions where the CPU has them, else plain
 * C++; 1: plain C++; 2: the SHA instructions (FSS_AO_COPY_E_UNSUPPORTED without them). The same digest by each. */
FSS_AO_COPY_API int32_t fss_ao_mesh_hash(const int64_t *tris, int64_t n_tris, const double *co, int64_t n_co,
                                         const double *cn, int64_t n_cn, int64_t threads, int64_t impl,
                                         uint8_t *digest);

/* Tests: copy_master's read() of n points (triangle tri[n], barycentrics bary[3n..3n+2]) into out[n]; clamped[n] 1
 * where the point was clamped into its island. */
FSS_AO_COPY_API int32_t fss_ao_copy_read(const fss_ao_master *master, int64_t n, const int64_t *tri,
                                         const double *bary, double *out, uint8_t *clamped);

/* Tests: rasterize_ids' owners on a grid of gw x gh pixels from target pixel (gx, gy), L x L samples per pixel:
 * owner[(gh * L) x (gw * L)], -1 where no triangle covers a sample, else the last covering triangle. */
FSS_AO_COPY_API int32_t fss_ao_copy_raster(const double *uvpx, int64_t n_tris, int64_t gx, int64_t gy, int64_t gw,
                                           int64_t gh, int64_t level, int64_t *owner);

/* Tests: numpy's np.add.reduce of a contiguous float64 array (pairwise summation) as this library computes it. */
FSS_AO_COPY_API double fss_ao_copy_sum(const double *a, int64_t n);

/* What fss_ao_copy_open_master did (every field 8 bytes). */
typedef struct fss_ao_open_stats {
    double seconds;          /* the whole call */
    double image_seconds;    /* the JPEG XL decoded into its page file */
    double map_seconds;      /* the .ao.map inflated into its page file */
    int64_t decode_threads;  /* libjxl's runner threads */
    int64_t threads;         /* threads busy at a time in all (the runner's and the map's) */
    int64_t most_open_tile_rows; /* rows of tiles of the image's page file mapped at a time at most */
} fss_ao_open_stats;

/* Opening a master for Apply (ao_bake_core.open_master, apply-native-copy journal Session 4): the image `image` (a
 * 16-bit grey JPEG XL of W x H px) decoded by libjxl (jxl.dll and jxl_threads.dll loaded from the folder jxl_dir)
 * with its thread runner and a multithreaded image-out callback, and the map `map` (.ao.map: "FSSAOMAP", version, W,
 * H, 0 as little-endian uint32, then one zlib stream of H rows of W int32 codes from the top) inflated, each into a
 * tiled page file: page_image (uint16) and page_map (int32), created with FILE_ATTRIBUTE_TEMPORARY, square tiles of
 * `tile` px (a power of two), tile (ty, tx) at index ty * ntx + tx, its pixels row-major, array row 0 at the bottom,
 * zeros outside the image: byte for byte the files of open_master's Python code. The files are filled through
 * mappings of one row of tiles at a time, unmapped and closed before the call returns; on an error both are removed.
 * threads: 1 to 1024 in all; above 1 the map runs beside the decode on one of them. stats may be null. message (UTF-8,
 * message_size bytes with its 0) gets the reason of an error, with the file's path. */
FSS_AO_COPY_API int32_t fss_ao_copy_open_master(const wchar_t *jxl_dir, const wchar_t *image, const wchar_t *map,
                                                const wchar_t *page_image, const wchar_t *page_map, int64_t W,
                                                int64_t H, int64_t tile, int64_t threads, fss_ao_open_stats *stats,
                                                char *message, int64_t message_size);

/* PNG files (apply-native-copy journal, Session 7). */

/* What a PNG writer or reader did (every field 8 bytes). */
typedef struct fss_ao_png_stats {
    double seconds;         /* writer: open to close; reader: the whole read */
    double wait_seconds;    /* writer: time write() waited for room in the queue; reader: time the inflate waited
                               for a free batch of rows */
    int64_t threads;        /* writer: compressing threads; reader: 1, or 2 with the unfiltering beside the inflate */
    int64_t blocks;         /* writer: compressed blocks; reader: batches of rows */
    int64_t most_in_flight; /* writer: blocks queued or being compressed at a time at most */
    int64_t raw_bytes;      /* the filtered stream (filter bytes and rows) */
    int64_t file_bytes;     /* the file */
} fss_ao_png_stats;

typedef struct fss_ao_png_writer fss_ao_png_writer; /* opaque; freed by fss_ao_png_close or fss_ao_png_abort */

/* A PNG of W x H px, bits 8 or 16, channels 1 to 4 (grey, grey + alpha, RGB, RGBA), created at path (replaced if
 * there): signature, IHDR, filter 0 on every row, IDAT chunks, IEND; one zlib stream at level 6. The filtered stream
 * is cut into blocks of 512 KiB at fixed offsets, each compressed on one of `threads` worker threads (1 or more; at most
 * 64 blocks in flight, so at most 64 compress at a time) with the 32 KiB before it as its dictionary, ended with a sync
 * flush, the last one finished (the method of pigz). The file's bytes depend only on the pixels, not on the thread
 * count or on how the rows are handed in. *writer: the handle (null on an error, nothing created or left). message
 * (UTF-8, message_size bytes with its 0) gets the reason of an error, with the file's path. */
FSS_AO_COPY_API int32_t fss_ao_png_open(const wchar_t *path, int64_t W, int64_t H, int64_t bits, int64_t channels,
                                        int64_t threads, fss_ao_png_writer **writer, char *message,
                                        int64_t message_size);

/* n rows in file order (the top first): n x W x channels unsigned integers of the file's depth (uint8 or uint16 in
 * the machine's byte order), contiguous. Copied into the current block; a full block is queued (this waits while the
 * queue is full). On an error the file is closed and removed; the handle stays until close or abort. */
FSS_AO_COPY_API int32_t fss_ao_png_write(fss_ao_png_writer *writer, const void *rows, int64_t n, char *message,
                                         int64_t message_size);

/* The last block, then IEND; the file closed. An error (fewer rows than H, a write that failed, a full disk): the file
 * removed. The handle is freed in every case. stats may be null. */
FSS_AO_COPY_API int32_t fss_ao_png_close(fss_ao_png_writer *writer, fss_ao_png_stats *stats, char *message,
                                         int64_t message_size);

/* Stopped, closed and removed; the handle freed. */
FSS_AO_COPY_API void fss_ao_png_abort(fss_ao_png_writer *writer);

/* Tests: the writer fails as on a full disk once the file would exceed `bytes` (-1: no limit). */
FSS_AO_COPY_API int32_t fss_ao_png_test_limit(fss_ao_png_writer *writer, int64_t bytes);

/* A PNG read into out (H x W x channels uint16 values in the file's depth, row 0 at the bottom): grey, grey + alpha,
 * RGB or RGBA, 8 or 16 bits, not interlaced, every filter (None, Sub, Up, Average, Paeth). W, H, channels and bits
 * are the file's (from its header; another value gives FSS_AO_COPY_E_ARGS). The inflate is serial; with threads 2 or
 * more the unfiltering runs beside it. FSS_AO_COPY_E_UNSUPPORTED: a palette, interlace or another depth;
 * FSS_AO_COPY_E_FORMAT: not a PNG, truncated, a corrupt zlib stream, a bad filter type. stats may be null. */
FSS_AO_COPY_API int32_t fss_ao_png_read(const wchar_t *path, int64_t W, int64_t H, int64_t channels, int64_t bits,
                                        uint16_t *out, int64_t threads, fss_ao_png_stats *stats, char *message,
                                        int64_t message_size);

/* The Bake Preview's images (interface version 12, performance-pass journal; source in fss_ao_pixels.cpp), numpy's
 * single-threaded passes over every texel split over the threads (1 to 1024), the same float32 operations:
 * fss_ao_preview_scale: out[i] = (float)in[i] x scale for n values (numpy's uint16 rows x float32 scale);
 * fss_ao_preview_rgba: out (n x 4) = rgb (n x 3) with the alpha 1, or 1 where alpha[i] is not 0 and 0 elsewhere
 * (alpha may be null). out must not overlap the input. */
FSS_AO_COPY_API int32_t fss_ao_preview_scale(const uint16_t *in, int64_t n, float scale, int64_t threads, float *out);
FSS_AO_COPY_API int32_t fss_ao_preview_rgba(const float *rgb, int64_t n, const uint8_t *alpha, int64_t threads,
                                            float *out);
/* The stored copy read (ao_bake_preview_files.read): fss_ao_preview_grey3: out (n x 3) = in (n) in R, G and B;
 * fss_ao_preview_owner: of n owner values, owner[i] = own[i] & low_mask, missing[i] = (own[i] & missing_bit) != 0,
 * white[i] = (own[i] & white_bit) != 0 (0 or 1 bytes, numpy's bool). */
FSS_AO_COPY_API int32_t fss_ao_preview_grey3(const uint16_t *in, int64_t n, int64_t threads, uint16_t *out);
FSS_AO_COPY_API int32_t fss_ao_preview_owner(const uint16_t *own, int64_t n, uint16_t low_mask, uint16_t missing_bit,
                                             uint16_t white_bit, int64_t threads, uint16_t *owner, uint8_t *missing,
                                             uint8_t *white);

/* To Master from a source (interface version 15, bake panel journal hand-off 3c; source in fss_ao_source.cpp): the
 * texel work of fss_blender_tools/ao_bake_source.py, numpy's float64 operations in numpy's order, so the masters are
 * byte for byte those of 0.192.0's Python (tests/data/bake_paths_reference.json). */

/* A texture file's stored values, row 0 the bottom (v = 0), read bilinearly with Repeat. Every field 8 bytes. */
typedef struct fss_ao_texture {
    const void *pixels;   /* (H, W, stride) row-major: uint16 (type 0, the C++ PNG reader's values) or float32 (type 1,
                             Blender's pixels of another format, read as Non-Color) */
    int64_t type;         /* 0: uint16, a value is pixels / divisor; 1: float32, a value as it is (in float64) */
    int64_t W, H;
    int64_t stride;       /* values per texel in pixels */
    int64_t C;            /* the texture's components, 1 to 4 (grey, grey + alpha, RGB, RGBA) */
    int64_t map[4];       /* component c is value map[c] of the texel */
    double divisor;       /* type 0: 65535 (16 bits) or 255 (8 bits) */
} fss_ao_texture;

/* A layer's source (ao_bake_source.Plan). Every field 8 bytes. */
typedef struct fss_ao_source {
    int64_t kind;           /* 0: a constant (Custom); 1: corner colours (a vertex colour, linear); 2: corner UVs read
                               in textures (Texture File, Texture Slot) */
    int64_t n_out;          /* the layer's images: 1 (a grey layer) or 3 (the RGB of Albedo, Emissive, GI) */
    int64_t comp;           /* a grey layer's component, 0 to 3 (red, green, blue, alpha); -1: a colour layer */
    int64_t srgb;           /* kind 1: the colour sRGB-encoded (Albedo, Emissive); else clipped to 0..1 */
    const double *value;    /* kind 0: n_out values (0..1, as stored) */
    const double *corners;  /* kinds 1 and 2: (n_tris, 3, D) per triangle of the master its corners' values */
    int64_t D;              /* kind 1: the colour's components (4); kind 2: 2 */
    int64_t n_tris;
    const fss_ao_texture *tex; /* kind 2: n_tex textures */
    int64_t n_tex;
    const int64_t *tex_of;  /* kind 2: (n_tris) each triangle's texture */
} fss_ao_source;

/* One window of a To Master (ao_bake_source.direct_item's bake_tile): every texel of the w x h window at x0, y0 of the
 * master that a core triangle covers (core_own >= 0: core_sel[core_own] indexes core_uv and core_tri) and, where no
 * core triangle does and skirt_ok is not 0, every texel a skirt triangle covers (skirt_own >= 0: skirt_sel[skirt_own]
 * indexes skirt_uv, skirt_src and skirt_w) takes each source's values at its centre: the core triangle's barycentric
 * weights at (x + 0.5, y + 0.5) (ao_bake_core.barycentric_many), the skirt's through its corners' weights in its
 * source triangle (skirt_w (S, 3, 3), np.einsum('nk,nkj->nj')), NaN as 0 and infinities as the largest doubles
 * (np.nan_to_num); kind 1: the corners interpolated, the component or the RGB picked, sRGB-encoded or clipped; kind 2:
 * the UV interpolated, read bilinearly (texel centres at (i + 0.5) / size, repeated outside 0..1), the component or
 * the RGB picked, clipped; quantized (rint of the value clipped to 0..1 x 65535, round half to even). values[j],
 * baked[j]: the outputs of every source in order (n_out each), w x h with a row stride of `stride` values (a band's
 * columns); baked set to 1 where written. core_own, skirt_own (h, w) row-major, either may be null; counts (may be
 * null): [0] core texels, [1] skirt texels written. threads: 1 to 1024 (rows split). */
FSS_AO_COPY_API int32_t fss_ao_source_window(const fss_ao_source *sources, int64_t n_sources, int64_t x0, int64_t y0,
                                             int64_t w, int64_t h, const int64_t *core_own, const int64_t *core_sel,
                                             const double *core_uv, const int64_t *core_tri, int64_t n_core,
                                             const int64_t *skirt_own, const int64_t *skirt_sel,
                                             const double *skirt_uv, const int64_t *skirt_src, const double *skirt_w,
                                             int64_t n_skirt, const uint8_t *skirt_ok, uint16_t *const *values,
                                             uint8_t *const *baked, int64_t stride, int64_t threads, int64_t *counts);

/* Blend with Master (ao_bake_source.blend_rows, decision 19) of n texels: a = old / 65535, b = src / 65535; mode 0
 * Most Lit max(a, b), 1 Darkest min(a, b), 2 Multiply a x b, 3 Average a x (1 - weight) + b x weight; srgb: Multiply
 * and Average on the linear values (the IEC 61966-2-1 curve, ucrtbase's pow, numpy's), encoded again; quantized as
 * fss_ao_source_window; where (code & 1) is 0 out = old. out may be src. FSS_AO_COPY_E_LIBRARY when ucrtbase's pow
 * cannot be loaded. threads: 1 to 1024. */
FSS_AO_COPY_API int32_t fss_ao_source_blend(const uint16_t *old, const uint16_t *src, const int32_t *code, int64_t n,
                                            int64_t mode, double weight, int64_t srgb, int64_t threads,
                                            uint16_t *out);

/* Test entry point: the sRGB curve of n values (direction 0: linear to encoded, ao_bake_core.srgb_encode; 1: encoded
 * to linear, srgb_decode), as the two functions above compute it. */
FSS_AO_COPY_API int32_t fss_ao_source_srgb(const double *in, int64_t n, int64_t direction, double *out);


/* The Normal layer (interface version 16, bake panel journal hand-off 6, decisions 42, 43 and 61; source in
 * fss_ao_normal.cpp): the master's object-space normals (float32 RGB, lossless JPEG XL), To Master's texels from a
 * source and From Master's copy into a texture in tangent or object space. Normal maps are in the DirectX convention
 * (green down, the MSFS rule). */

/* A normal layer's source of the master's triangles. Every field 8 bytes. */
typedef struct fss_ao_normal_source {
    int64_t kind;              /* 0 Mesh: the corner normals interpolated; 1 a normal map read through corner UVs */
    int64_t space;             /* kind 1: 0 tangent space (DirectX), turned into object space with the corners'
                                  tangent frame: n = normalize(x T + y B + z N), B = sign x cross(N, T) (Cycles' Normal
                                  Map node), T and N interpolated, sign that of the interpolated signs; 1 object
                                  space (the map's direction as it is) */
    int64_t n_tris;
    const double *normal;      /* (n_tris, 3, 3) corner normals, object space */
    const double *tangent;     /* (n_tris, 3, 3) corner tangents (kind 1, space 0) */
    const double *sign;        /* (n_tris, 3) corner bitangent signs (kind 1, space 0) */
    const double *uv;          /* (n_tris, 3, 2) corner UVs of the map (kind 1) */
    const fss_ao_texture *tex; /* kind 1: n_tex textures of 3 or 4 components (RGB the first three) */
    int64_t n_tex;
    const int64_t *tex_of;     /* (n_tris) each triangle's texture */
} fss_ao_normal_source;

/* To Master: every texel of the master's map (codes (H, W), row 0 the bottom: (face + 1) * 2 + filled) that is filled
 * and has no value yet (have null, or have 0) takes the source's object-space normal at its centre on its face (muv
 * (n_tris, 3, 2) master px; the face's barycentric weights, clamped onto the face outside it); have set to 1 there.
 * Texels the map does not fill get 0 (and have 0). out (H, W, 3) float32. counts[3]: filled texels, texels written,
 * filled texels without a face or a normal (left 0). Threads split rows. */
FSS_AO_COPY_API int32_t fss_ao_normal_master(const fss_ao_normal_source *src, const double *muv, const int32_t *codes,
                                             int64_t W, int64_t H, uint8_t *have, int64_t threads, float *out,
                                             int64_t *counts);

/* To Master from a Cycles bake (Material), one tile (w x h at x0, y0 of the W x H master): core and skirt (h, w, 4)
 * float32 RGBA, row 0 the bottom, Cycles' object-space Normal bake (0.5 + 0.5 n; R < 0 where it baked nothing),
 * either may be null; a texel the core baked, else one the skirt baked where skirt_ok (h, w) is 1, gets n = normalize(2
 * RGB - 1) in vals (H, W, 3) float32, have (H, W) set to 1 and baked (h rows of baked_stride, may be null) to 1.
 * counts[2]: core texels, skirt texels. */
FSS_AO_COPY_API int32_t fss_ao_normal_tile(const float *core, const float *skirt, const uint8_t *skirt_ok, int64_t w,
                                           int64_t h, int64_t x0, int64_t y0, int64_t W, int64_t H, float *vals,
                                           uint8_t *have, uint8_t *baked, int64_t baked_stride, int64_t threads,
                                           int64_t *counts);

/* To Master from a Cycles bake (Material): the filled texels of the map without a value (have 0) take, step by step
 * up to `steps`, the normalized mean of their eight neighbours that had one before the step. vals (H, W, 3) float32,
 * have (H, W) in and out. counts[2]: texels grown, filled texels left without a value. */
FSS_AO_COPY_API int32_t fss_ao_normal_grow(const int32_t *codes, int64_t W, int64_t H, float *vals, uint8_t *have,
                                           int64_t steps, int64_t threads, int64_t *counts);

/* The master's file: rgb (H, W, 3) float32, row 0 the bottom, as a lossless JPEG XL (32-bit float samples, 3 colour
 * channels, linear, libjxl's effort 1 to 10 (at least 4; interface 18: the Select predictor, as libjxl's default ones
 * fail on many normals), its thread runner with `threads` threads; 1: none), written to path
 * (replaced). *bytes: the file's size. FSS_AO_COPY_E_LIBRARY: libjxl not loaded from jxl_dir. */
FSS_AO_COPY_API int32_t fss_ao_normal_write(const wchar_t *jxl_dir, const wchar_t *path, int64_t W, int64_t H,
                                            const float *rgb, int64_t effort, int64_t threads, int64_t *bytes,
                                            char *message, int64_t message_size);

/* Interface 18: the master's file written in tiles: libjxl's chunked input asks for rectangles, each copied from
 * rgb (H, W, 3) float32, row 0 the bottom, any memory (a mapped file), into a buffer of its own; the settings of
 * fss_ao_normal_write. stream 1: libjxl's buffering 2 with its output written to path as it comes (seek-based):
 * memory of a few groups, the same pixels as fss_ao_normal_write but not the same bytes (its groups' table differs);
 * stream 0: the chunked input only, the same bytes as fss_ao_normal_write, libjxl holding the frame's channels whole.
 * *bytes: the file's size; stats[0] the rectangles asked for, stats[1] the most bytes of them held at once. */
FSS_AO_COPY_API int32_t fss_ao_normal_write_tiles(const wchar_t *jxl_dir, const wchar_t *path, int64_t W, int64_t H,
                                                  const float *rgb, int64_t effort, int64_t threads, int64_t stream,
                                                  int64_t *bytes, int64_t *stats, char *message,
                                                  int64_t message_size);

/* The master's file read: *W, *H its size; rgb (H, W, 3) float32, row 0 the bottom, when capacity (floats) holds it,
 * else FSS_AO_COPY_E_SPACE with *W and *H set (nothing decoded). FSS_AO_COPY_E_FORMAT: not a float32 RGB JPEG XL. */
FSS_AO_COPY_API int32_t fss_ao_normal_read(const wchar_t *jxl_dir, const wchar_t *path, int64_t *W, int64_t *H,
                                           float *rgb, int64_t capacity, int64_t threads, char *message,
                                           int64_t message_size);

/* From Master's target: a texture of the texture set. Every field 8 bytes. */
typedef struct fss_ao_normal_target {
    int64_t W, H;        /* the target's size */
    int64_t C;           /* its channels, 3 or 4: R, G and B written, the alpha kept */
    uint16_t *pixels;    /* (H, W, C), row 0 the bottom, values of the file's depth; written in place */
    int64_t maxv;        /* 255 (an 8-bit file) or 65535 */
    int64_t padding;     /* texels the owners grow into */
    int64_t space;       /* 0 tangent space of each part's UV map (DirectX), 1 object space; encoded 0.5 + 0.5 n */
    uint8_t *written;    /* (H, W) or null: 1 where written */
    uint8_t *missing;    /* (H, W) or null: 1 where a part to write without a master (or a face without) owns it */
    uint16_t *owner;     /* (H, W) or null: the label of the part that wrote it or marked it missing */
} fss_ao_normal_target;

/* One object's triangles of the texture set. Every field 8 bytes. */
typedef struct fss_ao_normal_part {
    int64_t n_tris;
    const double *uv;      /* (n_tris, 3, 2) the target's UV map, 0..1 */
    const double *normal;  /* (n_tris, 3, 3) corner normals, object space */
    const double *tangent; /* (n_tris, 3, 3) corner tangents of the target's UV map (space 0) */
    const double *sign;    /* (n_tris, 3) corner bitangent signs (space 0) */
    const double *muv;     /* (n_tris, 3, 2) master px of the master's triangle; NaN first: the face has none */
    const float *master;   /* (mH, mW, 3) the master, row 0 the bottom; null: none */
    int64_t mW, mH;
    int64_t write;         /* 1: its texels written (or marked missing); 0: it owns texels whose pixels stay */
    int64_t label;         /* the owner value of its texels (0 to 65535) */
    /* interface version 18 (bake panel hand-off 7): the master paged */
    int64_t tile;          /* 0: master row-major (mH, mW, 3); else square tiles of `tile` px, tile (ty, tx) at index
                              ty * tiles_x + tx, its texels row-major (fss_ao_normal_open's page file) */
    int64_t tiles_x;       /* tiles per row (tile > 0) */
} fss_ao_normal_part;

/* From Master of the normal into a target: every texel's owner the last triangle (parts and triangles in order) whose
 * barycentric weights at its centre are all >= -1e-9; the padding grown from them one ring per step (a texel takes
 * the first of its neighbours left, right, below, above, then the diagonals, that had an owner before the step). A
 * texel of a part to write: its point on the owner's face (clamped onto it), the master read bilinearly there (its
 * texels without a normal left out; none: the corner normals), into the tangent space of the part's UV map (the
 * inverse of T, B, N, as Blender's tangent-space bake, green down) or kept in object space, 0.5 + 0.5 n quantized to
 * maxv. counts[4]: texels written inside, in the padding, marked missing, kept (owned by a part not written). */
FSS_AO_COPY_API int32_t fss_ao_normal_apply(const fss_ao_normal_target *target, const fss_ao_normal_part *parts,
                                            int64_t n_parts, int64_t threads, int64_t *counts);
/* The occlusion dither (interface version 17, occlusion-dither journal hand-off 2; source in fss_ao_dither.cpp).
 * The model of MSFS 2024's conversion of the occlusion (journal decision 5): level = round(255 x sqrt(v / 65535)) of
 * a 16-bit value v; mip k the 2 x 2 box of mip k - 1 (k >= 1, the values' exact means; an odd last row or column
 * repeated), then the same curve. Mips 0 to FSS_AO_DITHER_MIPS are modelled and dithered. */
#define FSS_AO_DITHER_MIPS 2
#define FSS_AO_DITHER_STATS 10 /* doubles per mip in fss_ao_dither_model's stats */

/* Apply's Dither: the occlusion of W x H texels, value [0] of each texel of `step` values (values points at the
 * channel; a row is W x step values), changed in place. A texel is dithered when the mask (H x W, 1: a value Apply
 * wrote; null: every texel) has it and it is in a band of the model at mip 0, 1 or 2: a run along a row or a column of
 * valid texels at one level whose raw values (means) are not all equal (a mip texel is valid when every texel it
 * averages is). Such a texel takes floor(c) or ceil(c) of its continuous level c = 255 x sqrt(v / 65535), never more
 * than one level from its undithered level, as the middle 16-bit value of that level (a texel already at a level's
 * middle value keeps it). The choice runs coarse to fine on the free texels (mip k: those whose texels of mip k - 1 are
 * all free): mip 2 by an error diffusion (Floyd-Steinberg, serpentine), then each 2 x 2 group of mip 1 and then of mip
 * 0 so that the model's level of its mean is the level chosen for the texel above it (the least squared distance to the
 * wanted levels among those), its error carried to the groups after it: the local mean of the levels follows the raw
 * values at mips 0, 1 and 2. Other texels, other values of a texel, unchanged. bottom_up 1: row 0 is the image's bottom
 * (Apply's rows), 0: its top; the groups are anchored at the file's top-left. Deterministic (the diffusion runs on one
 * thread); threads (1 to 1024) take rows of the other passes. counts (may be null): [0] texels in the mask, [1] texels
 * in a band, [2] values changed, [3] levels changed. */
FSS_AO_COPY_API int32_t fss_ao_dither(uint16_t *values, int64_t W, int64_t H, int64_t step, const uint8_t *mask,
                                      int64_t bottom_up, int64_t threads, int64_t *counts);

/* Test and measuring entry point: the model's mips 0 to FSS_AO_DITHER_MIPS of raw and dith (each W x H texels of C
 * values, channel `channel` the occlusion, the same layout and bottom_up as fss_ao_dither) compared. Per mip k,
 * FSS_AO_DITHER_STATS doubles at stats[k x FSS_AO_DITHER_STATS]: [0] valid texels (mip 0: the mask's; mip k: every
 * texel averaged valid), [1] raw's longest band (a run along a row or column of valid texels at one level whose raw
 * means are not all equal), [2] dith's longest band (its levels, raw's means), [3] raw's mean and [4] dith's mean
 * error of the local mean: |the mean of the levels - the mean of raw's continuous levels| over every 8 x 8 window of
 * valid texels, in levels, [5] and [6] the largest of those errors, [7] the largest |dith's level - raw's level|, [8]
 * the windows, [9] the texels whose level differs. After the mips: [0] values of other channels that differ, [1]
 * texels outside the mask whose value differs. stats: (FSS_AO_DITHER_MIPS + 1) x FSS_AO_DITHER_STATS + 2 doubles. */
FSS_AO_COPY_API int32_t fss_ao_dither_model(const uint16_t *raw, const uint16_t *dith, int64_t W, int64_t H,
                                            int64_t C, int64_t channel, const uint8_t *mask, int64_t bottom_up,
                                            int64_t threads, double *stats);

/* Interface version 18 (bake panel journal hand-off 7, decision 62: every layer in its own layout). */

/* A normal master's file (float32 RGB JPEG XL of W x H px) decoded by libjxl (loaded from jxl_dir) with its thread
 * runner into the tiled page file `page` (12 bytes a texel: x, y, z float32; square tiles of `tile` px, a power of
 * two, tile (ty, tx) at index ty * ntx + tx, its texels row-major, array row 0 at the bottom, zeros outside the
 * image), filled through mappings of one row of tiles at a time, so the master is never held whole: From Master reads
 * it through fss_ao_normal_part's tile fields. On an error the file is removed. stats may be null (image_seconds,
 * decode_threads, most_open_tile_rows set); message gets the reason of an error. */
FSS_AO_COPY_API int32_t fss_ao_normal_open(const wchar_t *jxl_dir, const wchar_t *image, const wchar_t *page, int64_t W,
                                           int64_t H, int64_t tile, int64_t threads, fss_ao_open_stats *stats,
                                           char *message, int64_t message_size);

/* A master's values resampled into another layout of the same mesh (the AO's denoise guided by a curvature in its
 * own layout): for every texel of dst's map (its codes; dst's image is not read) that is filled and has a face f, its
 * centre's barycentric weights on dst's triangle f (master px dst->muv), read on src's triangle face_map[f] as
 * fss_ao_copy_read reads (clamped into its island; src->surface 1: the surface-aware bilinear read, texels of faces
 * within src->surface_cos of the triangle's normal), quantized to 0..65535; texels not filled, without a face or
 * whose face_map is -1 get fill. out: in dst's layout (dst->tile 0: (H, W) row-major; else its tiles, tiles_x x
 * tiles_y of tile x tile texels; texels outside W x H not written). n_faces: entries of face_map (dst->n_tris).
 * counts[3] (may be null): filled texels, texels read from src, filled texels given fill. Threads split rows; the
 * result does not depend on them. */
FSS_AO_COPY_API int32_t fss_ao_resample(const fss_ao_master *src, const fss_ao_master *dst, const int64_t *face_map,
                                        int64_t n_faces, uint16_t fill, int64_t threads, uint16_t *out,
                                        int64_t *counts);

#ifdef __cplusplus
}
#endif

#endif
