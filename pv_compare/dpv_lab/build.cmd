@echo off
setlocal
pushd "%~dp0"
if not defined VSCMD_VER call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1
if not defined EIGEN_DIR set EIGEN_DIR=..\..\tmp\eigen-9441d94dccccd5db8d64179516fdc5b53994a047
if not exist ..\..\tmp\dpv_lab mkdir ..\..\tmp\dpv_lab
cl /nologo /std:c++20 /O2 /EHsc /bigobj /DNDEBUG /utf-8 /I"%EIGEN_DIR%" /LD search.cpp /Fo:..\..\tmp\dpv_lab\search_pair.obj /Fe:..\..\tmp\dpv_lab\search_pair.dll
if errorlevel 1 exit /b 1
popd
