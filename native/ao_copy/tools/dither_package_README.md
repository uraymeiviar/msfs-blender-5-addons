# Occlusion Dither: Test Package for MSFS 2024

The files of hand-off 2 of the occlusion dither
([docs/journal/20261210.occlusion-dither.md](../../../docs/journal/20261210.occlusion-dither.md) in the add-ons
repository). They answer one question the model cannot: does the dither survive MSFS's own conversion of the
texture (BC7 and its mip levels), so the soft bands of the occlusion are gone in the simulator?

Made by `native\ao_copy\tools\make_dither_package.cmd` (the images are written by the C++ tool
`fss_dither_package.exe`; no image is processed in Python).

## What Is in It

| File | What it is |
| :--- | :--- |
| `texture\FSS_DITHER_SYNTH_ORM.png` | A synthetic ORM texture, 1024 x 1024, 16-bit. The occlusion (red) in eight bands of 128 rows, from the top: ramps at 2, 4, 7 and 16 texels per 8-bit step, a ramp at 64 texels per step, a radial fall-off at 7 per step, a step edge between two gentle ramps, and checkers of two near levels. Roughness (green) a ramp from left to right, metal (blue) from top to bottom |
| `texture\FSS_DITHER_SYNTH_DITHERED_ORM.png` | The same texture, its occlusion dithered as Apply's Dither does it. Green and blue byte for byte the same |
| `texture\FSS_DITHER_OVHD_DITHERED_ORM.png` | E2's overhead panel ORM (`MAT_STD_COCKPIT_OVHD_ORM.png`), its occlusion dithered. Green and blue byte for byte E2's |
| `texture\*.png.xml` | Each texture's configuration: the slot `MTL_BITMAP_METAL_ROUGH_AO` with the overhead ORM's own flags (`+QUALITYHIGH+NOREDUCE+ANISOTROPIC=16`, no alpha) |
| `report.txt` | The dither measured in the model of MSFS's conversion (square-root curve, 8-bit rounding, box mips): per texture and mip 0 to 2, the longest band and the error of the local mean, undithered against dithered |

The dither moves an occlusion texel by at most one 8-bit level, only where the model shows a band (a run of texels
at one level whose 16-bit values change). Flat areas stay as they are.

## What to Build in MSFS

1. Copy the six files of `texture\` into the texture folder of a package project, for example E2's
   `msfs24-projects\fss-aircraft-e2-190\SimObjects\Airplanes\E2-190\texture\`. The names start with `FSS_DITHER_`,
   so they replace nothing.
2. Build the package in MSFS 2024's Project Editor as usual. MSFS converts every texture of the folder, used or not,
   into a `.PNG.KTX2` file in the package's output texture folder (for E2:
   `msfs24-projects\Packages\fss-aircraft-e2-190\SimObjects\Airplanes\E2-190\texture\`).
3. To see the overhead in the simulator: back up E2's `MAT_STD_COCKPIT_OVHD_ORM.png`, put
   `FSS_DITHER_OVHD_DITHERED_ORM.png` in its place under that name, build again, and look at the overhead panel where
   the bands showed. Put the original back afterwards.
4. Afterwards remove the `FSS_DITHER_` files from the project and the package.

## How to Measure the Build

After the build, with the folder of the KTX2 files MSFS wrote (after the heavy-job gate, through the CPU cap):

```bat
C:\Users\uray\.claude\tools\cpucap\cpucap.exe 50 cmd /c native\ao_copy\tools\measure_package.cmd <KTX2 folder>
```

It runs `fss_bc7_d3d_check` and `fss_tex_measure` (hand-off 1's tools) on the three package textures and their
KTX2 files, beside E2's own overhead pair. The report is `measure\report.txt`. Compare:

- **The bands in the decoded KTX2:** the occlusion's band widths of `SYNTH` against `SYNTH_DITHERED`, and of `OVHD`
  against `OVHD_DITHERED`. Shorter bands in the dithered ones mean the dither survived BC7.
- **The mips:** the share of texels each mip model gives exactly, dithered against undithered: whether MSFS's mips
  still follow the box of the 16-bit values, and what BC7 adds on the busier blocks of a dithered texture.
- **The curve:** the occlusion's curve fitted from the dithered textures should still be the square root.
