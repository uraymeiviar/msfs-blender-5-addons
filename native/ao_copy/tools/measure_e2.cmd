@echo off
rem Runs the two tools on E2's four pairs (occlusion-dither journal, hand-off 1), read only from E2's package.
rem Report and per-pair levels CSVs into tests\_work\texture_measure (git-ignored); the curve table into
rem tests\data\msfs2024_texture_curve.csv (committed: a re-run that reproduces it leaves git diff empty).
rem On the maintainer's PC after the heavy-job gate, through the CPU cap:
rem   C:\Users\uray\.claude\tools\cpucap\cpucap.exe 50 cmd /c native\ao_copy\tools\measure_e2.cmd
setlocal
set "T=%~dp0..\build\tools"
set "OUT=%~dp0..\..\..\tests\_work\texture_measure"
set "S=G:\e-jets-e2\msfs24-projects\fss-aircraft-e2-190\SimObjects\Airplanes\E2-190\texture"
set "K=G:\e-jets-e2\msfs24-projects\Packages\fss-aircraft-e2-190\SimObjects\Airplanes\E2-190\texture"
if not exist "%OUT%" mkdir "%OUT%"
"%T%\fss_bc7_d3d_check.exe" "%K%\MAT_STD_COCKPIT_OVHD_ORM.PNG.KTX2" "%K%\MAT_STD_COCKPIT_REAR_COMP_RGB16.PNG.KTX2" ^
    "%K%\MAT_DETAIL_BRUSHSTRIP_COMP_ORM16.PNG.KTX2" "%K%\MAT_STD_COCKPIT_OVHD_ALBD_RGB16.PNG.KTX2" ^
    > "%OUT%\d3d_check.txt"
set "D3D=%ERRORLEVEL%"
type "%OUT%\d3d_check.txt"
"%T%\fss_tex_measure.exe" "%OUT%" "%~dp0..\..\..\tests\data\msfs2024_texture_curve.csv" ^
    OVHD_ORM ORM "%S%\MAT_STD_COCKPIT_OVHD_ORM.png" "%K%\MAT_STD_COCKPIT_OVHD_ORM.PNG.KTX2" ^
    REAR_COMP ORM "%S%\MAT_STD_COCKPIT_REAR_COMP_RGB16.png" "%K%\MAT_STD_COCKPIT_REAR_COMP_RGB16.PNG.KTX2" ^
    BRUSHSTRIP ORM "%S%\MAT_DETAIL_BRUSHSTRIP_COMP_ORM16.png" "%K%\MAT_DETAIL_BRUSHSTRIP_COMP_ORM16.PNG.KTX2" ^
    OVHD_ALBD ALBEDO "%S%\MAT_STD_COCKPIT_OVHD_ALBD_RGB16.png" "%K%\MAT_STD_COCKPIT_OVHD_ALBD_RGB16.PNG.KTX2" ^
    > "%OUT%\measure_stdout.txt" || exit /b 1
echo report: %OUT%\report.txt
exit /b %D3D%
