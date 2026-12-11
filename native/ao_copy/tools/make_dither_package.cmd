@echo off
rem Builds the occlusion dither's test package for MSFS (occlusion-dither journal, hand-off 2, step 3) into
rem tests\_work\dither_package (git-ignored): texture\ the synthetic ORM undithered and dithered and the E2 overhead
rem ORM dithered (16-bit PNGs, each with its .png.xml), report.txt (the dither in the model of MSFS's conversion) and
rem README.md (what to build in MSFS and how to measure it). The overhead ORM is read only from E2's project.
rem First native\ao_copy\tools\build.cmd. On the maintainer's PC after the heavy-job gate, through the CPU cap:
rem   C:\Users\uray\.claude\tools\cpucap\cpucap.exe 50 cmd /c native\ao_copy\tools\make_dither_package.cmd
setlocal
set "T=%~dp0..\build\tools"
set "OUT=%~dp0..\..\..\tests\_work\dither_package"
set "S=G:\e-jets-e2\msfs24-projects\fss-aircraft-e2-190\SimObjects\Airplanes\E2-190\texture"
if not exist "%OUT%" mkdir "%OUT%"
"%T%\fss_dither_package.exe" "%OUT%" "%S%\MAT_STD_COCKPIT_OVHD_ORM.png" > "%OUT%\package_stdout.txt"
set "RC=%ERRORLEVEL%"
copy /y "%~dp0dither_package_README.md" "%OUT%\README.md" >nul || exit /b 1
echo package: %OUT% (report.txt)
exit /b %RC%
