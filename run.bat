@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto start
py -3.11 -c "import tkinter" >nul 2>&1
if not errorlevel 1 (
    py -3.11 -m venv .venv
    goto start
)
py -3.12 -c "import tkinter" >nul 2>&1
if not errorlevel 1 (
    py -3.12 -m venv .venv
    goto start
)
python -c "import tkinter, sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,12) else 1)" >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.11 or 3.12 x64 with Tcl/Tk and the Python launcher.
    goto fail
)
python -m venv .venv
:start
if not exist ".venv\Scripts\python.exe" goto fail
if not defined SAFESHARE_CACHE if exist "D:\AI\" set "SAFESHARE_CACHE=D:\AI"
if not defined SAFESHARE_CACHE set "SAFESHARE_CACHE=%CD%\.runtime"
if not defined PIP_CACHE_DIR set "PIP_CACHE_DIR=%SAFESHARE_CACHE%\PipCache"
if not defined EASYOCR_MODULE_PATH set "EASYOCR_MODULE_PATH=%SAFESHARE_CACHE%\EasyOCR"
if not defined HF_HOME set "HF_HOME=%SAFESHARE_CACHE%\HuggingFace"
if not defined TORCH_HOME set "TORCH_HOME=%SAFESHARE_CACHE%\Torch"
if not defined SAFESHARE_WHISPER_MODEL if exist "%SAFESHARE_CACHE%\WhisperSmall\model.bin" set "SAFESHARE_WHISPER_MODEL=%SAFESHARE_CACHE%\WhisperSmall"
".venv\Scripts\python.exe" launch.py %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo SafeShare could not start. Check the message above and docs\START_AR.md.
pause
exit /b 1
