// fss_bc7_d3d_check: fss_ao_bc7's decode against the GPU's own (occlusion-dither journal, hand-off 1, finish line 1).
//
//   fss_bc7_d3d_check.exe <ktx2> [<ktx2> ...]
//
// For each KTX2 (BC7): a Direct3D 11 texture of its mips 0 and 1 (DXGI_FORMAT_BC7_UNORM, the file's blocks as they
// are) on the adapter with the most video memory; each mip is drawn into an R8G8B8A8_UNORM target of its size by a
// pixel shader that samples the texel centres with point filtering (SampleLevel, MIN_MAG_MIP_POINT), read back and
// compared byte for byte (R, G, B and A) with fss_ao_bc7's decode of the same blocks. Then the same for synthetic
// blocks: 4096 random blocks of each mode 0 to 7 (a fixed seed), so every mode, partition and rotation is covered.
// Exit code 0 only when every byte is equal.

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <dxgi1_2.h>

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "../fss_ao_bc7.h"
#include "../fss_ao_ktx2.h"

using namespace fss_tex;

namespace {

template <class T>
struct Com {
    T *p = nullptr;
    ~Com() {
        if (p) p->Release();
    }
    T **operator&() { return &p; }
    T *operator->() const { return p; }
    operator T *() const { return p; }
};

const char *SHADER = R"(
Texture2D<float4> tex : register(t0);
SamplerState pt : register(s0);
cbuffer C : register(b0) { float2 size; float level; float pad; };
float4 vs(uint id : SV_VertexID) : SV_Position {
    float2 uv = float2((id << 1) & 2, id & 2);
    return float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
}
float4 ps(float4 pos : SV_Position) : SV_Target {
    return tex.SampleLevel(pt, pos.xy / size, level);
}
)";

struct Gpu {
    Com<ID3D11Device> dev;
    Com<ID3D11DeviceContext> ctx;
    Com<ID3D11VertexShader> vs;
    Com<ID3D11PixelShader> ps;
    Com<ID3D11SamplerState> sampler;
    Com<ID3D11Buffer> cb;
    std::string adapter;

    bool init() {
        Com<IDXGIFactory1> factory;
        if (FAILED(CreateDXGIFactory1(__uuidof(IDXGIFactory1), (void **)&factory))) return false;
        Com<IDXGIAdapter1> best;
        SIZE_T best_mem = 0;
        for (UINT i = 0;; i++) {
            IDXGIAdapter1 *a = nullptr;
            if (factory->EnumAdapters1(i, &a) == DXGI_ERROR_NOT_FOUND) break;
            DXGI_ADAPTER_DESC1 d;
            a->GetDesc1(&d);
            if (!(d.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) && d.DedicatedVideoMemory > best_mem) {
                if (best.p) best.p->Release();
                best.p = a;
                best_mem = d.DedicatedVideoMemory;
            } else {
                a->Release();
            }
        }
        if (!best.p) return false;
        DXGI_ADAPTER_DESC1 d;
        best->GetDesc1(&d);
        char name[256];
        WideCharToMultiByte(CP_UTF8, 0, d.Description, -1, name, sizeof(name), nullptr, nullptr);
        adapter = name;
        D3D_FEATURE_LEVEL fl = D3D_FEATURE_LEVEL_11_0;
        if (FAILED(D3D11CreateDevice(best, D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0, &fl, 1, D3D11_SDK_VERSION, &dev, nullptr,
                                     &ctx)))
            return false;
        Com<ID3DBlob> vsb, psb, errb;
        if (FAILED(D3DCompile(SHADER, strlen(SHADER), "check", nullptr, nullptr, "vs", "vs_5_0", 0, 0, &vsb, &errb)) ||
            FAILED(D3DCompile(SHADER, strlen(SHADER), "check", nullptr, nullptr, "ps", "ps_5_0", 0, 0, &psb, &errb))) {
            if (errb.p) fprintf(stderr, "%s\n", (const char *)errb->GetBufferPointer());
            return false;
        }
        if (FAILED(dev->CreateVertexShader(vsb->GetBufferPointer(), vsb->GetBufferSize(), nullptr, &vs)) ||
            FAILED(dev->CreatePixelShader(psb->GetBufferPointer(), psb->GetBufferSize(), nullptr, &ps)))
            return false;
        D3D11_SAMPLER_DESC sd = {};
        sd.Filter = D3D11_FILTER_MIN_MAG_MIP_POINT;
        sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
        sd.MaxLOD = D3D11_FLOAT32_MAX;
        if (FAILED(dev->CreateSamplerState(&sd, &sampler))) return false;
        D3D11_BUFFER_DESC bd = {};
        bd.ByteWidth = 16;
        bd.Usage = D3D11_USAGE_DEFAULT;
        bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        return SUCCEEDED(dev->CreateBuffer(&bd, nullptr, &cb));
    }

    // Decodes mips [0, levels) of a BC7 texture of W x H (the blocks of each level given) into rgba per level.
    bool decode(uint32_t W, uint32_t H, const std::vector<const uint8_t *> &blocks,
                std::vector<std::vector<uint8_t>> &rgba) {
        const UINT levels = (UINT)blocks.size();
        D3D11_TEXTURE2D_DESC td = {};
        td.Width = W;
        td.Height = H;
        td.MipLevels = levels;
        td.ArraySize = 1;
        td.Format = DXGI_FORMAT_BC7_UNORM;
        td.SampleDesc.Count = 1;
        td.Usage = D3D11_USAGE_IMMUTABLE;
        td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        std::vector<D3D11_SUBRESOURCE_DATA> init(levels);
        for (UINT k = 0; k < levels; k++) {
            const uint32_t w = std::max(1u, W >> k);
            init[k].pSysMem = blocks[k];
            init[k].SysMemPitch = ((w + 3) / 4) * 16;
        }
        Com<ID3D11Texture2D> tex;
        Com<ID3D11ShaderResourceView> srv;
        if (FAILED(dev->CreateTexture2D(&td, init.data(), &tex)) ||
            FAILED(dev->CreateShaderResourceView(tex, nullptr, &srv)))
            return false;
        rgba.assign(levels, {});
        for (UINT k = 0; k < levels; k++) {
            const uint32_t w = std::max(1u, W >> k), h = std::max(1u, H >> k);
            D3D11_TEXTURE2D_DESC rd = {};
            rd.Width = w;
            rd.Height = h;
            rd.MipLevels = 1;
            rd.ArraySize = 1;
            rd.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
            rd.SampleDesc.Count = 1;
            rd.Usage = D3D11_USAGE_DEFAULT;
            rd.BindFlags = D3D11_BIND_RENDER_TARGET;
            Com<ID3D11Texture2D> rt, staging;
            Com<ID3D11RenderTargetView> rtv;
            if (FAILED(dev->CreateTexture2D(&rd, nullptr, &rt)) ||
                FAILED(dev->CreateRenderTargetView(rt, nullptr, &rtv)))
                return false;
            rd.Usage = D3D11_USAGE_STAGING;
            rd.BindFlags = 0;
            rd.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
            if (FAILED(dev->CreateTexture2D(&rd, nullptr, &staging))) return false;
            const float consts[4] = {(float)w, (float)h, (float)k, 0};
            ctx->UpdateSubresource(cb, 0, nullptr, consts, 0, 0);
            D3D11_VIEWPORT vp = {0, 0, (float)w, (float)h, 0, 1};
            ID3D11RenderTargetView *rtvs[1] = {rtv};
            ID3D11ShaderResourceView *srvs[1] = {srv};
            ID3D11SamplerState *ss[1] = {sampler};
            ID3D11Buffer *cbs[1] = {cb};
            ctx->OMSetRenderTargets(1, rtvs, nullptr);
            ctx->RSSetViewports(1, &vp);
            ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
            ctx->IASetInputLayout(nullptr);
            ctx->VSSetShader(vs, nullptr, 0);
            ctx->PSSetShader(ps, nullptr, 0);
            ctx->PSSetShaderResources(0, 1, srvs);
            ctx->PSSetSamplers(0, 1, ss);
            ctx->PSSetConstantBuffers(0, 1, cbs);
            ctx->Draw(3, 0);
            ID3D11ShaderResourceView *none[1] = {nullptr};
            ctx->PSSetShaderResources(0, 1, none);
            ctx->OMSetRenderTargets(0, nullptr, nullptr);
            ctx->CopyResource(staging, rt);
            D3D11_MAPPED_SUBRESOURCE m;
            if (FAILED(ctx->Map(staging, 0, D3D11_MAP_READ, 0, &m))) return false;
            rgba[k].resize((size_t)w * h * 4);
            for (uint32_t y = 0; y < h; y++)
                std::memcpy(rgba[k].data() + (size_t)y * w * 4, (const uint8_t *)m.pData + (size_t)y * m.RowPitch,
                            (size_t)w * 4);
            ctx->Unmap(staging, 0);
        }
        return true;
    }
};

// Compares one level: texels and blocks that differ, the largest channel difference.
bool compare(const char *what, const uint8_t *blocks, uint32_t w, uint32_t h, const std::vector<uint8_t> &gpu,
             uint64_t *mode_count) {
    std::vector<uint8_t> ours((size_t)w * h * 4);
    bc7_decode_image(blocks, w, h, ours.data(), mode_count);
    uint64_t texels = 0, bad_bytes = 0, bad_texels = 0;
    int largest = 0;
    const uint32_t bx = (w + 3) / 4, by = (h + 3) / 4;
    std::vector<char> bad_block((size_t)bx * by, 0);
    for (uint32_t y = 0; y < h; y++)
        for (uint32_t x = 0; x < w; x++) {
            const size_t i = ((size_t)y * w + x) * 4;
            bool bad = false;
            for (int c = 0; c < 4; c++)
                if (ours[i + c] != gpu[i + c]) {
                    bad = true;
                    bad_bytes++;
                    largest = std::max(largest, std::abs((int)ours[i + c] - (int)gpu[i + c]));
                }
            texels++;
            if (bad) bad_texels++, bad_block[(size_t)(y / 4) * bx + x / 4] = 1;
        }
    uint64_t bad_blocks = 0;
    for (char b : bad_block) bad_blocks += (uint64_t)b;
    printf("  %-34s %5u x %-5u %9llu texels, %8llu blocks: %llu texels (%llu bytes, %llu blocks) differ, largest "
           "difference %d\n",
           what, w, h, (unsigned long long)texels, (unsigned long long)bx * by, (unsigned long long)bad_texels,
           (unsigned long long)bad_bytes, (unsigned long long)bad_blocks, largest);
    return bad_bytes == 0;
}

}  // namespace

int wmain(int argc, wchar_t **argv) {
    std::string err;
    if (!bc7_self_check(err)) {
        fprintf(stderr, "%s\n", err.c_str());
        return 1;
    }
    Gpu gpu;
    if (!gpu.init()) {
        fprintf(stderr, "Direct3D 11 could not be set up\n");
        return 1;
    }
    printf("fss_bc7_d3d_check: fss_ao_bc7 against Direct3D 11 on %s\n", gpu.adapter.c_str());
    bool all = true;
    for (int i = 1; i < argc; i++) {
        Ktx2 k;
        char name[1024];
        WideCharToMultiByte(CP_UTF8, 0, argv[i], -1, name, sizeof(name), nullptr, nullptr);
        if (!ktx2_read(argv[i], k, err)) {
            printf("%s: %s\n", name, err.c_str());
            all = false;
            continue;
        }
        printf("%s\n", name);
        if (k.vk_format != 145 || k.supercompression != 0 || k.levels.size() < 2) {
            printf("  not an uncompressed BC7 KTX2 of two levels or more (vkFormat %u)\n", k.vk_format);
            all = false;
            continue;
        }
        std::vector<const uint8_t *> blocks = {k.level_data(0), k.level_data(1)};
        std::vector<std::vector<uint8_t>> out;
        if (!gpu.decode(k.width, k.height, blocks, out)) {
            printf("  the GPU decode failed\n");
            all = false;
            continue;
        }
        for (int lv = 0; lv < 2; lv++) {
            uint64_t modes[9] = {};
            const std::string what = "mip " + std::to_string(lv);
            all &= compare(what.c_str(), k.level_data(lv), k.levels[lv].width, k.levels[lv].height, out[lv], modes);
            printf("    modes:");
            for (int m = 0; m < 9; m++)
                if (modes[m]) printf(" %d:%llu", m, (unsigned long long)modes[m]);
            printf("\n");
        }
    }
    // synthetic blocks: 4096 random blocks per mode, a 512 x 1024 texture (128 x 256 blocks), mode m in block rows
    // 32m to 32m + 31
    {
        const uint32_t W = 512, H = 1024, bx = W / 4, by = H / 4;
        std::vector<uint8_t> blocks((size_t)bx * by * 16);
        uint64_t s = 0x9E3779B97F4A7C15ull;
        for (uint32_t j = 0; j < by; j++)
            for (uint32_t i = 0; i < bx; i++) {
                uint8_t *b = blocks.data() + ((size_t)j * bx + i) * 16;
                for (int q = 0; q < 16; q++) {
                    s ^= s << 13;
                    s ^= s >> 7;
                    s ^= s << 17;
                    b[q] = (uint8_t)(s >> 24);
                }
                const int mode = (int)(j / 32);
                b[0] = (uint8_t)((b[0] & (0xFE << mode)) | (1 << mode));
            }
        // mip 1 of the synthetic texture: its own random blocks (256 x 512 texels)
        std::vector<uint8_t> blocks1((size_t)(bx / 2) * (by / 2) * 16);
        for (size_t q = 0; q < blocks1.size(); q += 16) {
            for (int r = 0; r < 16; r++) {
                s ^= s << 13;
                s ^= s >> 7;
                s ^= s << 17;
                blocks1[q + r] = (uint8_t)(s >> 24);
            }
            const int mode = (int)((q / 16) % 8);
            blocks1[q] = (uint8_t)((blocks1[q] & (0xFE << mode)) | (1 << mode));
        }
        std::vector<std::vector<uint8_t>> out;
        printf("synthetic random blocks (seed fixed), every mode\n");
        if (!gpu.decode(W, H, {blocks.data(), blocks1.data()}, out)) {
            printf("  the GPU decode failed\n");
            all = false;
        } else {
            uint64_t modes[9] = {};
            all &= compare("mip 0", blocks.data(), W, H, out[0], modes);
            all &= compare("mip 1", blocks1.data(), W / 2, H / 2, out[1], modes);
            printf("    modes:");
            for (int m = 0; m < 9; m++)
                if (modes[m]) printf(" %d:%llu", m, (unsigned long long)modes[m]);
            printf("\n");
        }
    }
    printf(all ? "ALL EQUAL\n" : "DIFFERENCES FOUND\n");
    return all ? 0 : 1;
}
