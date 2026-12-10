// fss_ao_ktx2: a KTX2 reader (the Khronos KTX 2.0 specification: the header, the level index, the basic data format
// descriptor, the key/value data), for the occlusion dither of Apply (occlusion-dither journal, hand-off 1). Not
// exported by the DLL yet; the measuring tools compile it in. Reads 2D textures without supercompression (what the
// MSFS 2024 package build writes); other files are read, their levels' data are not returned.
#ifndef FSS_AO_KTX2_H
#define FSS_AO_KTX2_H

#include <stdint.h>

#include <string>
#include <vector>

namespace fss_tex {

struct Ktx2Level {
    uint64_t offset = 0, length = 0, uncompressed = 0;  // as the level index gives them
    uint32_t width = 0, height = 0;                     // texels of the level
};

struct Ktx2KeyValue {
    std::string key;
    std::vector<uint8_t> value;
};

struct Ktx2 {
    uint32_t vk_format = 0, type_size = 0, width = 0, height = 0, depth = 0, layers = 0, faces = 0,
             level_count = 0, supercompression = 0;
    // the basic data format descriptor block (0 when the file has none)
    uint32_t dfd_color_model = 0, dfd_primaries = 0, dfd_transfer = 0, dfd_flags = 0;
    uint32_t dfd_block_w = 0, dfd_block_h = 0, dfd_bytes_plane0 = 0;
    std::vector<Ktx2Level> levels;  // level 0 (the largest) first
    std::vector<Ktx2KeyValue> kv;
    std::vector<uint8_t> bytes;  // the whole file

    const uint8_t *level_data(size_t i) const { return bytes.data() + levels[i].offset; }
};

// Reads the file at path. false and the reason in error when the file cannot be read, is not KTX2, is truncated, or a
// level lies outside the file.
bool ktx2_read(const std::wstring &path, Ktx2 &out, std::string &error);

// Bytes of a level of `w` x `h` texels in a block-compressed format of 16-byte 4 x 4 blocks (BC7).
inline uint64_t bc7_level_bytes(uint32_t w, uint32_t h) {
    return (uint64_t)((w + 3) / 4) * ((h + 3) / 4) * 16;
}

}  // namespace fss_tex

#endif
