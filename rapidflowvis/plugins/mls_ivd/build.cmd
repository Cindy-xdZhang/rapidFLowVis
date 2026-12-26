@echo off
setlocal
pushd "%~dp0"
if defined VSCMD_VER goto compiler_ready
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto no_compiler
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "MSVC_ROOT=%%i"
if not defined MSVC_ROOT goto no_compiler
call "%MSVC_ROOT%\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1
:compiler_ready
if not defined EIGEN_DIR set "EIGEN_DIR=..\..\..\third_party\eigen"
if not exist "%EIGEN_DIR%\Eigen\Dense" (
  echo Set EIGEN_DIR to the directory containing Eigen\Dense.
  exit /b 1
)
set "OUT=..\..\..\tmp\mls_ivd"
if not exist "%OUT%" mkdir "%OUT%"
cl /nologo /std:c++20 /O2 /fp:precise /openmp /EHsc /bigobj /DNDEBUG /DEIGEN_NO_DEBUG /DEIGEN_DONT_PARALLELIZE /DNOMINMAX /utf-8 /I"%EIGEN_DIR%" /LD mls_ivd.cpp /Fo:"%OUT%\mls_ivd.obj" /Fe:"%OUT%\mls_ivd.dll" /link /IMPLIB:"%OUT%\mls_ivd.lib"
if errorlevel 1 exit /b 1
popd
exit /b 0
:no_compiler
echo Run this script from an x64 Visual Studio Developer Command Prompt.
popd
exit /b 1
