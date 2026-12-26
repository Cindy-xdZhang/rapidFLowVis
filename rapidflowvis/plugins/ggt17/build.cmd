@echo off
setlocal
pushd "%~dp0"
if not defined VSCMD_VER call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1
if not defined EIGEN_DIR set "EIGEN_DIR=..\..\..\tmp\eigen-9441d94dccccd5db8d64179516fdc5b53994a047"
if not exist "%EIGEN_DIR%\Eigen\Dense" (
  echo Set EIGEN_DIR to the directory containing Eigen\Dense.
  exit /b 1
)
set "OUT=..\..\..\tmp\ggt17"
if not exist "%OUT%" mkdir "%OUT%"
cl /nologo /std:c++20 /O2 /fp:precise /openmp /EHsc /bigobj /DNDEBUG /DEIGEN_NO_DEBUG /DEIGEN_DONT_PARALLELIZE /DNOMINMAX /utf-8 /I"%EIGEN_DIR%" /LD ggt17.cpp /Fo:"%OUT%\ggt17.obj" /Fe:"%OUT%\ggt17.dll" /link /IMPLIB:"%OUT%\ggt17.lib"
if errorlevel 1 exit /b 1
popd
