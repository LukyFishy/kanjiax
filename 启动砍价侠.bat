@echo off
rem KanjiaX launcher: start the local web app and open the browser.
rem Tries "py" first, then "python", then the bundled interpreter.
cd /d "%~dp0"
py -c "print(1)" >nul 2>nul
if not errorlevel 1 (
  py web.py
  goto done
)
python -c "print(1)" >nul 2>nul
if not errorlevel 1 (
  python web.py
  goto done
)
if exist "%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe" (
  "%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe" web.py
  goto done
)
echo 未检测到可用的 Python 环境，请先安装 Python 3.10 或更高版本后再试。
:done
pause
