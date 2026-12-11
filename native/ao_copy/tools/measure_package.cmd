@echo off
rem Measures MSFS's build of the occlusion dither's test package (occlusion-dither journal, hand-off 2, step 3):
rem fss_tex_measure on the package's three PNGs and the KTX2 files MSFS made of them, beside E2's own overhead pair
rem (read only), as measure_e2.cmd measures E2's pairs. Report into tests\_work\dither_package\measure\report.txt.
rem   measure_package.cmd <the folder of the KTX2 files MSFS built from the package's PNGs>
rem On the maintainer's PC after the heavy-job gate, through the CPU cap:
rem   C:\Users\uray\.claude\tools\cpucap\cpucap.exe 50 cmd /c native\ao_copy\tools\measure_package.cmd <folder>
setlocal
if "%~1"=="" (
    echo usage: measure_package.cmd ^<folder of the KTX2 files MSFS built^>
    exit /b 2
)
set "T=%~dp0..\build\tools"
set "P=%~dp0..\..\..\tests\_work\dither_package"
set "K=%~1"
set "OUT=%P%\measure"
set "S=G:\e-jets-e2\msfs24-projects\fss-aircraft-e2-190\SimObjects\Airplanes\E2-190\texture"
set "E=G:\e-jets-e2\msfs24-projects\Packages\fss-aircraft-e2-190\SimObjects\Airplanes\E2-190\texture"
if not exist "%OUT%" mkdir "%OUT%"
"%T%\fss_bc7_d3d_check.exe" "%K%\FSS_DITHER_SYNTH_ORM.PNG.KTX2" "%K%\FSS_DITHER_SYNTH_DITHERED_ORM.PNG.KTX2" ^
    "%K%\FSS_DITHER_OVHD_DITHERED_ORM.PNG.KTX2" > "%OUT%\d3d_check.txt"
"%T%\fss_tex_measure.exe" "%OUT%" "%OUT%\curve.csv" ^
    SYNTH ORM "%P%\texture\FSS_DITHER_SYNTH_ORM.png" "%K%\FSS_DITHER_SYNTH_ORM.PNG.KTX2" ^
    SYNTH_DITHERED ORM "%P%\texture\FSS_DITHER_SYNTH_DITHERED_ORM.png" "%K%\FSS_DITHER_SYNTH_DITHERED_ORM.PNG.KTX2" ^
    OVHD_DITHERED ORM "%P%\texture\FSS_DITHER_OVHD_DITHERED_ORM.png" "%K%\FSS_DITHER_OVHD_DITHERED_ORM.PNG.KTX2" ^
    OVHD ORM "%S%\MAT_STD_COCKPIT_OVHD_ORM.png" "%E%\MAT_STD_COCKPIT_OVHD_ORM.PNG.KTX2" ^
    > "%OUT%\measure_stdout.txt" || exit /b 1
echo report: %OUT%\report.txt
