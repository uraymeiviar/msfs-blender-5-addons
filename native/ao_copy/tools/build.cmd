@echo off
rem Builds the measuring tools of the occlusion dither (occlusion-dither journal, hand-off 1) into
rem native\ao_copy\build\tools (git-ignored): fss_tex_measure.exe (MSFS's texture conversion measured from a 16-bit PNG
rem and its KTX2), fss_bc7_d3d_check.exe (fss_ao_bc7's decode against Direct3D 11's) and fss_dither_package.exe
rem (hand-off 2: the dither's test package for MSFS and its measurement in the model).
rem On the maintainer's PC through the CPU cap (one compiler process at a time, no /MP):
rem   C:\Users\uray\.claude\tools\cpucap\cpucap.exe 50 cmd /c native\ao_copy\tools\build.cmd
rem The tools compile the DLL's PNG reader (fss_ao_png.cpp, with zlib) and the KTX2 reader and BC7 decoder
rem (fss_ao_ktx2.cpp, fss_ao_bc7.cpp) in; the DLL itself is not touched.
setlocal
set "HERE=%~dp0"
set "SRC=%HERE%.."
set "OBJ=%HERE%..\build\tools"
set "ZLIB=%HERE%..\..\third_party\zlib"
if not defined VCINSTALLDIR (
    call "C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
)
if not exist "%OBJ%\zlib" mkdir "%OBJ%\zlib"
cl /nologo /c /O2 /MT /W3 /DNDEBUG /D_CRT_SECURE_NO_WARNINGS "%ZLIB%\adler32.c" "%ZLIB%\crc32.c" ^
    "%ZLIB%\inflate.c" "%ZLIB%\inffast.c" "%ZLIB%\inftrees.c" "%ZLIB%\zutil.c" "%ZLIB%\deflate.c" ^
    "%ZLIB%\trees.c" /Fo"%OBJ%\zlib\\" || exit /b 1
cl /nologo /c /O2 /fp:precise /MT /EHsc /std:c++17 /W4 /WX /DNDEBUG /D_CRT_SECURE_NO_WARNINGS ^
    "%SRC%\fss_ao_png.cpp" "%SRC%\fss_ao_ktx2.cpp" "%SRC%\fss_ao_bc7.cpp" "%SRC%\fss_ao_dither.cpp" /Fo"%OBJ%\\" ^
    || exit /b 1
cl /nologo /O2 /fp:precise /MT /EHsc /std:c++17 /W4 /WX /DNDEBUG /D_CRT_SECURE_NO_WARNINGS ^
    "%HERE%fss_tex_measure.cpp" "%OBJ%\fss_ao_png.obj" "%OBJ%\fss_ao_ktx2.obj" "%OBJ%\fss_ao_bc7.obj" ^
    "%OBJ%\zlib\adler32.obj" "%OBJ%\zlib\crc32.obj" "%OBJ%\zlib\inflate.obj" "%OBJ%\zlib\inffast.obj" ^
    "%OBJ%\zlib\inftrees.obj" "%OBJ%\zlib\zutil.obj" "%OBJ%\zlib\deflate.obj" "%OBJ%\zlib\trees.obj" ^
    /Fo"%OBJ%\\" /Fe"%OBJ%\fss_tex_measure.exe" /link /NOLOGO /INCREMENTAL:NO || exit /b 1
cl /nologo /O2 /MT /EHsc /std:c++17 /W4 /WX /DNDEBUG /D_CRT_SECURE_NO_WARNINGS "%HERE%fss_bc7_d3d_check.cpp" ^
    "%OBJ%\fss_ao_ktx2.obj" "%OBJ%\fss_ao_bc7.obj" /Fo"%OBJ%\\" /Fe"%OBJ%\fss_bc7_d3d_check.exe" ^
    /link /NOLOGO /INCREMENTAL:NO d3d11.lib dxgi.lib d3dcompiler.lib || exit /b 1
cl /nologo /O2 /fp:precise /MT /EHsc /std:c++17 /W4 /WX /DNDEBUG /D_CRT_SECURE_NO_WARNINGS ^
    "%HERE%fss_dither_package.cpp" "%OBJ%\fss_ao_png.obj" "%OBJ%\fss_ao_dither.obj" "%OBJ%\zlib\adler32.obj" ^
    "%OBJ%\zlib\crc32.obj" "%OBJ%\zlib\inflate.obj" "%OBJ%\zlib\inffast.obj" "%OBJ%\zlib\inftrees.obj" ^
    "%OBJ%\zlib\zutil.obj" "%OBJ%\zlib\deflate.obj" "%OBJ%\zlib\trees.obj" /Fo"%OBJ%\\" ^
    /Fe"%OBJ%\fss_dither_package.exe" /link /NOLOGO /INCREMENTAL:NO || exit /b 1
echo built %OBJ%\fss_tex_measure.exe, %OBJ%\fss_bc7_d3d_check.exe and %OBJ%\fss_dither_package.exe
