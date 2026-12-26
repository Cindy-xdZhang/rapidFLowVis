@echo off
setlocal
pushd "%~dp0"
if not defined VSCMD_VER call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1
if not exist ..\..\tmp\build_pvb mkdir ..\..\tmp\build_pvb
pushd ..\..\tmp\build_pvb
set src=..\..\pv_compare\bezier
if not defined EIGEN_DIR set EIGEN_DIR=..\eigen-9441d94dccccd5db8d64179516fdc5b53994a047
set flags=/nologo /O2 /EHsc /bigobj /std:c++latest /utf-8 /DNDEBUG /I"%EIGEN_DIR%" /I%src%\upstream /I%src%\upstream\pvBezier\include /DEIGEN_MATRIXBASE_PLUGIN=\"matrix_addons.hpp\"
cl %flags% %src%\upstream\pvBezier\src\bernstein_basis.cpp %src%\upstream\main.cpp /Fe:author.exe /link /STACK:33554432
if errorlevel 1 exit /b 1
cl %flags% /LD %src%\bridge.cpp bernstein_basis.obj /Fe:pvb.dll
if errorlevel 1 exit /b 1
popd
popd
