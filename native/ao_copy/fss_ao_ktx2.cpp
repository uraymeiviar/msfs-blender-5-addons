// fss_ao_ktx2: a KTX2 reader (see fss_ao_ktx2.h).

#include "fss_ao_ktx2.h"

#include <cstdio>
#include <cstring>

namespace fss_tex {

namespace {

const uint8_t IDENTIFIER[12] = {0xAB, 0x4B, 0x54, 0x58, 0x20, 0x32, 0x30, 0xBB, 0x0D, 0x0A, 0x1A, 0x0A};

uint32_t le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

uint64_t le64(const uint8_t *p) {
    return (uint64_t)le32(p) | ((uint64_t)le32(p + 4) << 32);
}

}  // namespace

bool ktx2_read(const std::wstring &path, Ktx2 &out, std::string &error) {
    out = Ktx2();
    FILE *f = _wfopen(path.c_str(), L"rb");
    if (!f) {
        error = "cannot open the KTX2 file";
        return false;
    }
    _fseeki64(f, 0, SEEK_END);
    const int64_t size = _ftelli64(f);
    _fseeki64(f, 0, SEEK_SET);
    if (size < 80) {
        fclose(f);
        error = "KTX2 file shorter than its header";
        return false;
    }
    out.bytes.resize((size_t)size);
    const size_t got = fread(out.bytes.data(), 1, (size_t)size, f);
    fclose(f);
    if (got != (size_t)size) {
        error = "KTX2 file not read whole";
        return false;
    }
    const uint8_t *b = out.bytes.data();
    if (std::memcmp(b, IDENTIFIER, 12) != 0) {
        error = "not a KTX2 file";
        return false;
    }
    out.vk_format = le32(b + 12);
    out.type_size = le32(b + 16);
    out.width = le32(b + 20);
    out.height = le32(b + 24);
    out.depth = le32(b + 28);
    out.layers = le32(b + 32);
    out.faces = le32(b + 36);
    out.level_count = le32(b + 40);
    out.supercompression = le32(b + 44);
    const uint32_t dfd_off = le32(b + 48), dfd_len = le32(b + 52), kvd_off = le32(b + 56), kvd_len = le32(b + 60);
    const uint32_t n_levels = out.level_count ? out.level_count : 1;
    if (80 + (uint64_t)n_levels * 24 > (uint64_t)size) {
        error = "KTX2 level index beyond the file";
        return false;
    }
    for (uint32_t i = 0; i < n_levels; i++) {
        const uint8_t *e = b + 80 + (size_t)i * 24;
        Ktx2Level lv;
        lv.offset = le64(e);
        lv.length = le64(e + 8);
        lv.uncompressed = le64(e + 16);
        lv.width = out.width >> i ? out.width >> i : 1;
        lv.height = out.height >> i ? out.height >> i : 1;
        if (lv.offset + lv.length > (uint64_t)size) {
            error = "KTX2 level " + std::to_string(i) + " beyond the file";
            return false;
        }
        out.levels.push_back(lv);
    }
    if (dfd_len >= 4 + 24 && (uint64_t)dfd_off + dfd_len <= (uint64_t)size) {
        const uint8_t *d = b + dfd_off + 4;  // the first descriptor block, after the total size
        out.dfd_color_model = d[8];
        out.dfd_primaries = d[9];
        out.dfd_transfer = d[10];
        out.dfd_flags = d[11];
        out.dfd_block_w = (uint32_t)d[12] + 1;
        out.dfd_block_h = (uint32_t)d[13] + 1;
        out.dfd_bytes_plane0 = d[16];
    }
    if (kvd_len && (uint64_t)kvd_off + kvd_len <= (uint64_t)size) {
        uint64_t p = kvd_off;
        const uint64_t end = (uint64_t)kvd_off + kvd_len;
        while (p + 4 <= end) {
            const uint32_t n = le32(b + p);
            if (p + 4 + n > end) break;
            const uint8_t *kv = b + p + 4;
            uint32_t k = 0;
            while (k < n && kv[k]) k++;
            Ktx2KeyValue item;
            item.key.assign((const char *)kv, k);
            if (k + 1 <= n) item.value.assign(kv + k + 1, kv + n);
            out.kv.push_back(item);
            p += 4 + ((n + 3) & ~3u);
        }
    }
    return true;
}

}  // namespace fss_tex
