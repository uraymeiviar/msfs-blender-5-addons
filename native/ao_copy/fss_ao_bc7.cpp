// fss_ao_bc7: a BC7 decoder (see fss_ao_bc7.h). Written from the Direct3D 11 functional specification of BC7 (modes
// 0 to 7, partitions, endpoints, p-bits, index interpolation); the result is checked against the GPU's own decode by
// native/ao_copy/tools/fss_bc7_d3d_check.cpp (occlusion-dither journal, finish line 1).

#include "fss_ao_bc7.h"

#include <cstring>

namespace fss_tex {

namespace {

struct ModeInfo {
    uint8_t ns;   // subsets
    uint8_t pb;   // partition bits
    uint8_t rb;   // rotation bits
    uint8_t isb;  // index selection bit
    uint8_t cb;   // colour bits per endpoint channel
    uint8_t ab;   // alpha bits per endpoint (0: alpha 255)
    uint8_t epb;  // a p-bit per endpoint
    uint8_t spb;  // a p-bit per subset, shared by its two endpoints
    uint8_t ib;   // index bits (primary)
    uint8_t ib2;  // index bits (secondary; modes 4 and 5)
};

const ModeInfo MODES[8] = {
    {3, 4, 0, 0, 4, 0, 1, 0, 3, 0},  // 0
    {2, 6, 0, 0, 6, 0, 0, 1, 3, 0},  // 1
    {3, 6, 0, 0, 5, 0, 0, 0, 2, 0},  // 2
    {2, 6, 0, 0, 7, 0, 1, 0, 2, 0},  // 3
    {1, 0, 2, 1, 5, 6, 0, 0, 2, 3},  // 4
    {1, 0, 2, 0, 7, 8, 0, 0, 2, 2},  // 5
    {1, 0, 0, 0, 7, 7, 1, 0, 4, 0},  // 6
    {2, 6, 0, 0, 5, 5, 1, 0, 2, 0},  // 7
};

const uint8_t PARTITION2[64][16] = {
    {0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1}, {0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1},
    {0, 1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 1}, {0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0, 1, 1, 1},
    {0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 1}, {0, 0, 1, 1, 0, 1, 1, 1, 0, 1, 1, 1, 1, 1, 1, 1},
    {0, 0, 0, 1, 0, 0, 1, 1, 0, 1, 1, 1, 1, 1, 1, 1}, {0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 1, 0, 1, 1, 1},
    {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 1}, {0, 0, 1, 1, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1},
    {0, 0, 0, 0, 0, 0, 0, 1, 0, 1, 1, 1, 1, 1, 1, 1}, {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1, 1, 1},
    {0, 0, 0, 1, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1}, {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1},
    {0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1}, {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1},
    {0, 0, 0, 0, 1, 0, 0, 0, 1, 1, 1, 0, 1, 1, 1, 1}, {0, 1, 1, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0},
    {0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 1, 1, 0}, {0, 1, 1, 1, 0, 0, 1, 1, 0, 0, 0, 1, 0, 0, 0, 0},
    {0, 0, 1, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0}, {0, 0, 0, 0, 1, 0, 0, 0, 1, 1, 0, 0, 1, 1, 1, 0},
    {0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 1, 0, 0}, {0, 1, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 0, 1},
    {0, 0, 1, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0}, {0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 0, 0},
    {0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0}, {0, 0, 1, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1, 1, 0, 0},
    {0, 0, 0, 1, 0, 1, 1, 1, 1, 1, 1, 0, 1, 0, 0, 0}, {0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0},
    {0, 1, 1, 1, 0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1, 0}, {0, 0, 1, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 1, 0, 0},
    {0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1}, {0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 1, 1, 1, 1},
    {0, 1, 0, 1, 1, 0, 1, 0, 0, 1, 0, 1, 1, 0, 1, 0}, {0, 0, 1, 1, 0, 0, 1, 1, 1, 1, 0, 0, 1, 1, 0, 0},
    {0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 1, 1, 1, 1, 0, 0}, {0, 1, 0, 1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 1, 0},
    {0, 1, 1, 0, 1, 0, 0, 1, 0, 1, 1, 0, 1, 0, 0, 1}, {0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 1, 0, 0, 1, 0, 1},
    {0, 1, 1, 1, 0, 0, 1, 1, 1, 1, 0, 0, 1, 1, 1, 0}, {0, 0, 0, 1, 0, 0, 1, 1, 1, 1, 0, 0, 1, 0, 0, 0},
    {0, 0, 1, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 1, 0, 0}, {0, 0, 1, 1, 1, 0, 1, 1, 1, 1, 0, 1, 1, 1, 0, 0},
    {0, 1, 1, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 1, 1, 0}, {0, 0, 1, 1, 1, 1, 0, 0, 1, 1, 0, 0, 0, 0, 1, 1},
    {0, 1, 1, 0, 0, 1, 1, 0, 1, 0, 0, 1, 1, 0, 0, 1}, {0, 0, 0, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 0, 0, 0},
    {0, 1, 0, 0, 1, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0}, {0, 0, 1, 0, 0, 1, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0},
    {0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 1, 1, 0, 0, 1, 0}, {0, 0, 0, 0, 0, 1, 0, 0, 1, 1, 1, 0, 0, 1, 0, 0},
    {0, 1, 1, 0, 1, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 1}, {0, 0, 1, 1, 0, 1, 1, 0, 1, 1, 0, 0, 1, 0, 0, 1},
    {0, 1, 1, 0, 0, 0, 1, 1, 1, 0, 0, 1, 1, 1, 0, 0}, {0, 0, 1, 1, 1, 0, 0, 1, 1, 1, 0, 0, 0, 1, 1, 0},
    {0, 1, 1, 0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0, 1}, {0, 1, 1, 0, 0, 0, 1, 1, 0, 0, 1, 1, 1, 0, 0, 1},
    {0, 1, 1, 1, 1, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0, 1}, {0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1, 0, 0, 1, 1, 1},
    {0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1}, {0, 0, 1, 1, 0, 0, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0},
    {0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1, 1, 1, 0}, {0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 1, 0, 1, 1, 1},
};

const uint8_t PARTITION3[64][16] = {
    {0, 0, 1, 1, 0, 0, 1, 1, 0, 2, 2, 1, 2, 2, 2, 2}, {0, 0, 0, 1, 0, 0, 1, 1, 2, 2, 1, 1, 2, 2, 2, 1},
    {0, 0, 0, 0, 2, 0, 0, 1, 2, 2, 1, 1, 2, 2, 1, 1}, {0, 2, 2, 2, 0, 0, 2, 2, 0, 0, 1, 1, 0, 1, 1, 1},
    {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 2, 2, 1, 1, 2, 2}, {0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 2, 2, 0, 0, 2, 2},
    {0, 0, 2, 2, 0, 0, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1}, {0, 0, 1, 1, 0, 0, 1, 1, 2, 2, 1, 1, 2, 2, 1, 1},
    {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2}, {0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2},
    {0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2}, {0, 0, 1, 2, 0, 0, 1, 2, 0, 0, 1, 2, 0, 0, 1, 2},
    {0, 1, 1, 2, 0, 1, 1, 2, 0, 1, 1, 2, 0, 1, 1, 2}, {0, 1, 2, 2, 0, 1, 2, 2, 0, 1, 2, 2, 0, 1, 2, 2},
    {0, 0, 1, 1, 0, 1, 1, 2, 1, 1, 2, 2, 1, 2, 2, 2}, {0, 0, 1, 1, 2, 0, 0, 1, 2, 2, 0, 0, 2, 2, 2, 0},
    {0, 0, 0, 1, 0, 0, 1, 1, 0, 1, 1, 2, 1, 1, 2, 2}, {0, 1, 1, 1, 0, 0, 1, 1, 2, 0, 0, 1, 2, 2, 0, 0},
    {0, 0, 0, 0, 1, 1, 2, 2, 1, 1, 2, 2, 1, 1, 2, 2}, {0, 0, 2, 2, 0, 0, 2, 2, 0, 0, 2, 2, 1, 1, 1, 1},
    {0, 1, 1, 1, 0, 1, 1, 1, 0, 2, 2, 2, 0, 2, 2, 2}, {0, 0, 0, 1, 0, 0, 0, 1, 2, 2, 2, 1, 2, 2, 2, 1},
    {0, 0, 0, 0, 0, 0, 1, 1, 0, 1, 2, 2, 0, 1, 2, 2}, {0, 0, 0, 0, 1, 1, 0, 0, 2, 2, 1, 0, 2, 2, 1, 0},
    {0, 1, 2, 2, 0, 1, 2, 2, 0, 0, 1, 1, 0, 0, 0, 0}, {0, 0, 1, 2, 0, 0, 1, 2, 1, 1, 2, 2, 2, 2, 2, 2},
    {0, 1, 1, 0, 1, 2, 2, 1, 1, 2, 2, 1, 0, 1, 1, 0}, {0, 0, 0, 0, 0, 1, 1, 0, 1, 2, 2, 1, 1, 2, 2, 1},
    {0, 0, 2, 2, 1, 1, 0, 2, 1, 1, 0, 2, 0, 0, 2, 2}, {0, 1, 1, 0, 0, 1, 1, 0, 2, 0, 0, 2, 2, 2, 2, 2},
    {0, 0, 1, 1, 0, 1, 2, 2, 0, 1, 2, 2, 0, 0, 1, 1}, {0, 0, 0, 0, 2, 0, 0, 0, 2, 2, 1, 1, 2, 2, 2, 1},
    {0, 0, 0, 0, 0, 0, 0, 2, 1, 1, 2, 2, 1, 2, 2, 2}, {0, 2, 2, 2, 0, 0, 2, 2, 0, 0, 1, 2, 0, 0, 1, 1},
    {0, 0, 1, 1, 0, 0, 1, 2, 0, 0, 2, 2, 0, 2, 2, 2}, {0, 1, 2, 0, 0, 1, 2, 0, 0, 1, 2, 0, 0, 1, 2, 0},
    {0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 0, 0, 0, 0}, {0, 1, 2, 0, 1, 2, 0, 1, 2, 0, 1, 2, 0, 1, 2, 0},
    {0, 1, 2, 0, 2, 0, 1, 2, 1, 2, 0, 1, 0, 1, 2, 0}, {0, 0, 1, 1, 2, 2, 0, 0, 1, 1, 2, 2, 0, 0, 1, 1},
    {0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 0, 0, 0, 0, 1, 1}, {0, 1, 0, 1, 0, 1, 0, 1, 2, 2, 2, 2, 2, 2, 2, 2},
    {0, 0, 0, 0, 0, 0, 0, 0, 2, 1, 2, 1, 2, 1, 2, 1}, {0, 0, 2, 2, 1, 1, 2, 2, 0, 0, 2, 2, 1, 1, 2, 2},
    {0, 0, 2, 2, 0, 0, 1, 1, 0, 0, 2, 2, 0, 0, 1, 1}, {0, 2, 2, 0, 1, 2, 2, 1, 0, 2, 2, 0, 1, 2, 2, 1},
    {0, 1, 0, 1, 2, 2, 2, 2, 2, 2, 2, 2, 0, 1, 0, 1}, {0, 0, 0, 0, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1},
    {0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 2, 2, 2, 2}, {0, 2, 2, 2, 0, 1, 1, 1, 0, 2, 2, 2, 0, 1, 1, 1},
    {0, 0, 0, 2, 1, 1, 1, 2, 0, 0, 0, 2, 1, 1, 1, 2}, {0, 0, 0, 0, 2, 1, 1, 2, 2, 1, 1, 2, 2, 1, 1, 2},
    {0, 2, 2, 2, 0, 1, 1, 1, 0, 1, 1, 1, 0, 2, 2, 2}, {0, 0, 0, 2, 1, 1, 1, 2, 1, 1, 1, 2, 0, 0, 0, 2},
    {0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0, 2, 2, 2, 2}, {0, 0, 0, 0, 0, 0, 0, 0, 2, 1, 1, 2, 2, 1, 1, 2},
    {0, 1, 1, 0, 0, 1, 1, 0, 2, 2, 2, 2, 2, 2, 2, 2}, {0, 0, 2, 2, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 2, 2},
    {0, 0, 2, 2, 1, 1, 2, 2, 1, 1, 2, 2, 0, 0, 2, 2}, {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 1, 1, 2},
    {0, 0, 0, 2, 0, 0, 0, 1, 0, 0, 0, 2, 0, 0, 0, 1}, {0, 2, 2, 2, 1, 2, 2, 2, 0, 2, 2, 2, 1, 2, 2, 2},
    {0, 1, 0, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2}, {0, 1, 1, 1, 2, 0, 1, 1, 2, 2, 0, 1, 2, 2, 2, 0},
};

// The anchor (the texel whose index has one bit less) of subset 1 in the two-subset partitions, and of subsets 1 and
// 2 in the three-subset ones; subset 0's anchor is texel 0.
const uint8_t ANCHOR2_1[64] = {15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15,
                               15, 2,  8,  2,  2,  8,  8,  15, 2,  8,  2,  2,  8,  8,  2,  2,
                               15, 15, 6,  8,  2,  8,  15, 15, 2,  8,  2,  2,  2,  15, 15, 6,
                               6,  2,  6,  8,  15, 15, 2,  2,  15, 15, 15, 15, 15, 2,  2,  15};
const uint8_t ANCHOR3_1[64] = {3,  3, 15, 15, 8,  3,  15, 15, 8,  8,  6,  6,  6,  5,  3,  3,
                               3,  3, 8,  15, 3,  3,  6,  10, 5,  8,  8,  6,  8,  5,  15, 15,
                               8,  15, 3, 5,  6,  10, 8,  15, 15, 3,  15, 5,  15, 15, 15, 15,
                               3,  15, 5, 5,  5,  8,  5,  10, 5,  10, 8,  13, 15, 12, 3,  3};
const uint8_t ANCHOR3_2[64] = {15, 8,  8,  3,  15, 15, 3,  8,  15, 15, 15, 15, 15, 15, 15, 8,
                               15, 8,  15, 3,  15, 8,  15, 8,  3,  15, 6,  10, 15, 15, 10, 8,
                               15, 3,  15, 10, 10, 8,  9,  10, 6,  15, 8,  15, 3,  6,  6,  8,
                               15, 3,  15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 3,  15, 15, 8};

const uint8_t WEIGHTS2[4] = {0, 21, 43, 64};
const uint8_t WEIGHTS3[8] = {0, 9, 18, 27, 37, 46, 55, 64};
const uint8_t WEIGHTS4[16] = {0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64};

struct BitReader {
    const uint8_t *p;
    uint32_t pos;
    uint32_t get(uint32_t n) {
        uint32_t v = 0;
        for (uint32_t i = 0; i < n; i++, pos++) v |= (uint32_t)((p[pos >> 3] >> (pos & 7)) & 1u) << i;
        return v;
    }
};

inline const uint8_t *weights(uint32_t bits) {
    return bits == 2 ? WEIGHTS2 : bits == 3 ? WEIGHTS3 : WEIGHTS4;
}

inline uint8_t interpolate(uint32_t e0, uint32_t e1, uint32_t w) {
    return (uint8_t)(((64 - w) * e0 + w * e1 + 32) >> 6);
}

inline uint32_t expand(uint32_t v, uint32_t prec) {
    if (prec >= 8) return v;
    v <<= 8 - prec;
    return v | (v >> prec);
}

inline bool is_anchor(const ModeInfo &m, uint32_t part, uint32_t i) {
    if (i == 0) return true;
    if (m.ns == 2) return i == ANCHOR2_1[part];
    if (m.ns == 3) return i == ANCHOR3_1[part] || i == ANCHOR3_2[part];
    return false;
}

inline uint32_t subset_of(const ModeInfo &m, uint32_t part, uint32_t i) {
    return m.ns == 1 ? 0 : m.ns == 2 ? PARTITION2[part][i] : PARTITION3[part][i];
}

// The bits of a mode's layout (must be 128).
uint32_t layout_bits(int mode) {
    const ModeInfo &m = MODES[mode];
    uint32_t n = (uint32_t)mode + 1 + m.pb + m.rb + m.isb;
    n += 2u * m.ns * (3u * m.cb + m.ab);
    n += m.epb ? 2u * m.ns : 0;
    n += m.spb ? (uint32_t)m.ns : 0;
    n += 16u * m.ib - m.ns;  // one bit less at each subset's anchor
    if (m.ib2) n += 16u * m.ib2 - 1;
    return n;
}

}  // namespace

int bc7_decode_block(const uint8_t block[16], uint8_t out[64]) {
    int mode = 0;
    while (mode < 8 && !((block[0] >> mode) & 1)) mode++;
    if (mode == 8) {
        std::memset(out, 0, 64);
        return 8;
    }
    const ModeInfo &m = MODES[mode];
    BitReader br{block, (uint32_t)mode + 1};
    const uint32_t part = br.get(m.pb);
    const uint32_t rot = br.get(m.rb);
    const uint32_t isel = br.get(m.isb);

    uint32_t ep[3][2][4] = {};  // [subset][endpoint][channel]
    for (uint32_t c = 0; c < 3; c++)
        for (uint32_t s = 0; s < m.ns; s++)
            for (uint32_t e = 0; e < 2; e++) ep[s][e][c] = br.get(m.cb);
    if (m.ab)
        for (uint32_t s = 0; s < m.ns; s++)
            for (uint32_t e = 0; e < 2; e++) ep[s][e][3] = br.get(m.ab);
    uint32_t cprec = m.cb, aprec = m.ab;
    const uint32_t nch = m.ab ? 4 : 3;
    if (m.epb) {
        for (uint32_t s = 0; s < m.ns; s++)
            for (uint32_t e = 0; e < 2; e++) {
                const uint32_t p = br.get(1);
                for (uint32_t c = 0; c < nch; c++) ep[s][e][c] = (ep[s][e][c] << 1) | p;
            }
        cprec++;
        if (m.ab) aprec++;
    }
    if (m.spb) {
        for (uint32_t s = 0; s < m.ns; s++) {
            const uint32_t p = br.get(1);
            for (uint32_t e = 0; e < 2; e++)
                for (uint32_t c = 0; c < nch; c++) ep[s][e][c] = (ep[s][e][c] << 1) | p;
        }
        cprec++;
        if (m.ab) aprec++;
    }
    for (uint32_t s = 0; s < m.ns; s++)
        for (uint32_t e = 0; e < 2; e++) {
            for (uint32_t c = 0; c < 3; c++) ep[s][e][c] = expand(ep[s][e][c], cprec);
            ep[s][e][3] = m.ab ? expand(ep[s][e][3], aprec) : 255u;
        }

    uint32_t idx1[16], idx2[16] = {};
    for (uint32_t i = 0; i < 16; i++) idx1[i] = br.get(m.ib - (is_anchor(m, part, i) ? 1u : 0u));
    if (m.ib2)
        for (uint32_t i = 0; i < 16; i++) idx2[i] = br.get(m.ib2 - (i == 0 ? 1u : 0u));

    for (uint32_t i = 0; i < 16; i++) {
        const uint32_t s = subset_of(m, part, i);
        uint32_t ci, cb, ai, abits;
        if (!m.ib2) {
            ci = ai = idx1[i];
            cb = abits = m.ib;
        } else if (isel == 0) {
            ci = idx1[i];
            cb = m.ib;
            ai = idx2[i];
            abits = m.ib2;
        } else {
            ci = idx2[i];
            cb = m.ib2;
            ai = idx1[i];
            abits = m.ib;
        }
        const uint8_t *wc = weights(cb), *wa = weights(abits);
        uint8_t px[4];
        for (uint32_t c = 0; c < 3; c++) px[c] = interpolate(ep[s][0][c], ep[s][1][c], wc[ci]);
        px[3] = interpolate(ep[s][0][3], ep[s][1][3], wa[ai]);
        if (rot) {
            const uint8_t t = px[3];
            px[3] = px[rot - 1];
            px[rot - 1] = t;
        }
        std::memcpy(out + 4 * i, px, 4);
    }
    return mode;
}

void bc7_decode_image(const uint8_t *blocks, uint32_t w, uint32_t h, uint8_t *rgba, uint64_t *mode_count) {
    const uint32_t bx = (w + 3) / 4, by = (h + 3) / 4;
    uint8_t texels[64];
    for (uint32_t j = 0; j < by; j++)
        for (uint32_t i = 0; i < bx; i++) {
            const int mode = bc7_decode_block(blocks + ((size_t)j * bx + i) * 16, texels);
            if (mode_count) mode_count[mode]++;
            for (uint32_t y = 0; y < 4; y++) {
                const uint32_t Y = j * 4 + y;
                if (Y >= h) break;
                for (uint32_t x = 0; x < 4; x++) {
                    const uint32_t X = i * 4 + x;
                    if (X >= w) break;
                    std::memcpy(rgba + ((size_t)Y * w + X) * 4, texels + (y * 4 + x) * 4, 4);
                }
            }
        }
}

bool bc7_self_check(std::string &error) {
    for (int mode = 0; mode < 8; mode++)
        if (layout_bits(mode) != 128) {
            error = "BC7 mode " + std::to_string(mode) + " lays out " + std::to_string(layout_bits(mode)) + " bits";
            return false;
        }
    for (int p = 0; p < 64; p++) {
        if (PARTITION2[p][0] != 0 || PARTITION3[p][0] != 0 || PARTITION2[p][ANCHOR2_1[p]] != 1 ||
            PARTITION3[p][ANCHOR3_1[p]] != 1 || PARTITION3[p][ANCHOR3_2[p]] != 2) {
            error = "BC7 partition " + std::to_string(p) + ": an anchor outside its subset";
            return false;
        }
    }
    return true;
}

}  // namespace fss_tex
