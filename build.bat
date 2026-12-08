@echo off
setlocal
cd /d "%~dp0"

echo ==============================
echo Step 1/6: Checking Python
echo ==============================
py --version >nul 2>&1
if errorlevel 1 goto NO_PYTHON
py -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>&1
if errorlevel 1 goto OLD_PYTHON
for /f "delims=" %%v in ('py --version') do echo Found %%v
py -c "import tkinter" >nul 2>&1
if errorlevel 1 goto NO_TK

echo.
echo ==============================
echo Step 2/6: Checking fishingmacro.py
echo ==============================
if not exist fishingmacro.py goto NO_SCRIPT
py -m py_compile fishingmacro.py
if errorlevel 1 goto BAD_SCRIPT
if not exist fishing\gui\app.py goto NO_SCRIPT
py -m compileall -q fishing
if errorlevel 1 goto BAD_SCRIPT
echo fishingmacro.py found and has no syntax errors.

echo.
echo ==============================
echo Step 3/6: Installing libraries
echo ==============================
py -m pip --version >nul 2>&1
if errorlevel 1 goto NO_PIP
for %%p in (mss numpy keyboard pydirectinput pillow pyinstaller) do (
    echo Installing %%p ...
    py -m pip install --upgrade %%p
    if errorlevel 1 (
        set "BADMOD=%%p"
        goto PIP_FAIL
    )
)

echo.
echo ==============================
echo Step 4/6: Verifying libraries
echo ==============================
for %%m in (mss numpy keyboard pydirectinput PIL PyInstaller) do (
    py -c "import %%m" >nul 2>&1
    if errorlevel 1 (
        set "BADMOD=%%m"
        goto MODULE_FAIL
    )
    echo OK: %%m
)

echo.
echo ==============================
echo Step 5/6: Cleaning old build
echo ==============================
call :STOP_MACRO
if exist build rmdir /S /Q build
if exist fishingmacro.spec del /Q fishingmacro.spec
set "TRIES=0"
:CLEAN_DIST
if exist dist rmdir /S /Q dist >nul 2>&1
if not exist dist goto CLEAN_OK
set /a TRIES+=1
if %TRIES% GEQ 10 goto LOCKED
if %TRIES%==1 echo The old "dist" folder is still in use. Retrying for a few seconds...
ping -n 2 127.0.0.1 >nul
goto CLEAN_DIST
:CLEAN_OK
echo Old build removed.

echo.
echo ==============================
echo Step 6/6: Building fishingmacro.exe
echo ==============================
set "OPTS=--onefile --windowed --clean"
set "OPTS=%OPTS% --uac-admin --name fishingmacro"
py -m PyInstaller %OPTS% fishingmacro.py
if errorlevel 1 goto BUILD_FAIL
if not exist dist\fishingmacro.exe goto BUILD_FAIL

echo.
echo ==============================
echo BUILD SUCCESSFUL
echo ==============================
echo.
echo EXE: %CD%\dist\fishingmacro.exe
echo.
echo Opening fishingmacro.exe... (click Yes when Windows asks for administrator rights)
start "" "%CD%\dist\fishingmacro.exe"
echo.
echo Tips:
echo  - The exe asks for administrator rights on launch. Click Yes,
echo    otherwise the game may ignore the inputs.
echo  - If it closes instantly, test with:  py fishingmacro.py   to see the
echo    error message.
echo  - If antivirus deletes the exe, add the dist folder as an exclusion.
echo    Macro tools are often flagged wrongly.
echo.
pause
exit /b 0

:NO_PYTHON
echo.
echo [ERROR] Python was not found.
echo.
echo How to fix:
echo  1. Go to https://www.python.org/downloads/ and download the latest
echo    Python 3 for Windows.
echo  2. Run the installer and TICK "Add python.exe to PATH" on the first
echo    screen.
echo  3. Leave "py launcher" ticked under Customize installation.
echo  4. When it finishes, CLOSE this window and run this script again.
echo.
echo If typing "python" opens the Microsoft Store, install Python from
echo   python.org instead,
echo or turn off the Store aliases: Settings - Apps - Advanced app settings
echo   - App execution aliases.
goto FAIL

:OLD_PYTHON
echo.
echo [ERROR] Your Python is too old. This needs Python 3.9 or newer.
echo Your version:
py --version
echo.
echo How to fix: install a newer Python from https://www.python.org/downloads/
echo then close this window and run this script again.
goto FAIL

:NO_TK
echo.
echo [ERROR] Python is installed but tkinter (the GUI library) is missing.
echo.
echo How to fix:
echo  1. Open "Apps - Installed apps", find Python, choose Modify.
echo  2. Click Modify again, tick "tcl/tk and IDLE", and finish.
echo  3. Run this script again.
goto FAIL

:NO_SCRIPT
echo.
echo [ERROR] fishingmacro.py was not found in this folder:
echo   %CD%
echo.
echo How to fix: put this .bat file in the SAME folder as fishingmacro.py.
echo If your script has another name, rename it to fishingmacro.py.
goto FAIL

:BAD_SCRIPT
echo.
echo [ERROR] fishingmacro.py has a syntax error (shown above).
echo.
echo How to fix: the file is probably incomplete or was edited by mistake.
echo Re-copy the full script into fishingmacro.py, including the last line,
echo   and try again.
goto FAIL

:NO_PIP
echo.
echo [ERROR] pip (Python's package installer) is missing.
echo.
echo How to fix: run this in a Command Prompt, then run this script again:
echo   py -m ensurepip --upgrade
goto FAIL

:PIP_FAIL
echo.
echo [ERROR] Installing the library "%BADMOD%" failed. Read the red text
echo   above. Common causes:
echo  - If you saw "Argument expected for the -m option": a line of this
echo    .bat file got split in two when it was
echo    copied or saved. Download the .bat file again instead of copy-pasting
echo      its text, and do not edit it.
echo  - No internet connection, or a VPN/proxy/firewall is blocking pip.
echo    Check your connection.
echo  - Python is brand new and a library has no version for it yet.
echo    Fix: install Python 3.12 or 3.13 from python.org and run this script
echo      again.
echo  - Permission problem. Right-click this .bat and choose Run as
echo    administrator.
echo  - Old pip. Try:  py -m pip install --upgrade pip
goto FAIL

:MODULE_FAIL
echo.
echo [ERROR] The library "%BADMOD%" did not install correctly.
echo.
echo How to fix: run this, then run the script again:
if /I "%BADMOD%"=="PIL" (
    echo   py -m pip install --force-reinstall pillow
) else (
    echo   py -m pip install --force-reinstall %BADMOD%
)
echo If it keeps failing, send me the full error text.
goto FAIL

:STOP_MACRO
rem Closes fishingmacro.exe if it is running, so the old exe in "dist" can be deleted.
tasklist /FI "IMAGENAME eq fishingmacro.exe" 2>nul | find /I "fishingmacro.exe" >nul
if errorlevel 1 exit /b 0
echo fishingmacro.exe is running. Closing it...
rem first a normal close (it lets go of the mouse and keys), then force it
taskkill /IM fishingmacro.exe >nul 2>&1
ping -n 3 127.0.0.1 >nul
taskkill /F /IM fishingmacro.exe >nul 2>&1
for /L %%i in (1,1,3) do (
    ping -n 2 127.0.0.1 >nul
    tasklist /FI "IMAGENAME eq fishingmacro.exe" 2>nul | find /I "fishingmacro.exe" >nul
    if errorlevel 1 (
        echo Closed.
        exit /b 0
    )
)
rem It runs as administrator, so closing it needs administrator rights too.
echo It runs as administrator, so Windows will ask for permission to close it.
echo Click Yes.
powershell -NoProfile -Command "try { Start-Process cmd -ArgumentList '/c taskkill /IM fishingmacro.exe & ping -n 3 127.0.0.1 >nul & taskkill /F /IM fishingmacro.exe' -Verb RunAs -WindowStyle Hidden -Wait } catch { exit 1 }" >nul 2>&1
ping -n 2 127.0.0.1 >nul
tasklist /FI "IMAGENAME eq fishingmacro.exe" 2>nul | find /I "fishingmacro.exe" >nul
if errorlevel 1 (
    echo Closed.
) else (
    echo Could not close fishingmacro.exe. Was "No" clicked?
)
exit /b 0

:LOCKED
echo.
echo [ERROR] Could not delete the old "dist" folder. Something is still
echo   using it.
echo.
echo How to fix:
echo  - If fishingmacro.exe is still open, close it (F7, or Task Manager), or
echo    run this script again and click Yes when Windows asks.
echo  - Close any Explorer window open in "dist".
echo  - Pause OneDrive/antivirus scanning for this folder, or move the
echo    project to C:\fishing
echo  - Then run this script again.
goto FAIL

:BUILD_FAIL
echo.
echo [ERROR] The exe build failed. Read the last lines above the error.
echo   Common causes:
echo  - Antivirus blocked or deleted the file. Add this folder as an
echo    exclusion and retry.
echo  - The project is inside OneDrive or a protected folder. Move it to
echo    C:\fishing and retry.
echo  - The exe is still running. Close it and retry.
echo Send me the last 15 lines of output if you need help.
goto FAIL

:FAIL
echo.
echo ==============================
echo BUILD FAILED
echo ==============================
echo.
pause
exit /b 1