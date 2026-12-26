@echo off
setlocal
pushd "%~dp0" || exit /b 1
title Coreline Editor
echo Starting Coreline Editor. Keep this window open while editing.
python -B start_coreline.py --open
if errorlevel 1 (
    echo Unable to start the editor. See the message above and CORELINE.md.
    pause
    popd
    exit /b 1
)
popd
