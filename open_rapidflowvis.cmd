@echo off
setlocal
pushd "%~dp0" || exit /b 1
title RapidFlowVis
echo Starting RapidFlowVis. Keep this window open during use.
python -B start_rapidflowvis.py --open
if errorlevel 1 pause
popd
