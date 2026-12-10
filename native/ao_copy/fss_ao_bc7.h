// fss_ao_bc7: a BC7 decoder (the Direct3D 11 block compression specification), for the occlusion dither of Apply
// (occlusion-dither journal, hand-off 1). Not exported by the DLL yet; the measuring tools compile it in.
//
// A block is 16 bytes, read as one 128-bit little-endian number (bit 0 is the low bit of byte 0). It decodes to 4 x 4
// texels of RGBA, 8 bits per channel, row-major (texel i at x = i % 4, y = i / 4, the top row first). A block whose
// first byte is 0 has the reserved mode 8 and decodes to 0 in every channel, as Direct3D 11 specifies.
#ifndef FSS_AO_BC7_H
#define FSS_AO_BC7_H

#include <stdint.h>

#include <string>

namespace fss_tex {

// Decodes one block into out_rgba (64 bytes). Returns its mode, 0 to 7, or 8 for the reserved mode.
int bc7_decode_block(const uint8_t block[16], uint8_t out_rgba[64]);

// Decodes a level of w x h texels from its blocks (ceil(w / 4) x ceil(h / 4), row-major, the top row of blocks first)
// into rgba (w x h x 4 bytes, the top row first; the texels of a partial block beyond w or h are left out).
// mode_count (9 entries, may be null) gets the number of blocks of each mode added to it.
void bc7_decode_image(const uint8_t *blocks, uint32_t w, uint32_t h, uint8_t *rgba, uint64_t *mode_count);

// The decoder's own consistency: the bits of every mode add up to 128, every anchor lies in its subset. false and the
// reason in error when not.
bool bc7_self_check(std::string &error);

}  // namespace fss_tex

#endif
