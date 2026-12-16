@echo off
setlocal
set "PYTHONUTF8=1"
pushd "%~dp0" || exit /b 1
if defined VIRTUAL_ENV if exist "%VIRTUAL_ENV%\Scripts\python.exe" goto active
where py >nul 2>&1
if errorlevel 1 (
    python -X utf8 -B start.py %*
) else (
    py -3 -X utf8 -B start.py %*
)
goto done
:active
"%VIRTUAL_ENV%\Scripts\python.exe" -X utf8 -B start.py %*
:done
set "status=%errorlevel%"
popd
if not "%status%"=="0" if not defined CI if "%~1"=="" pause
exit /b %status%
