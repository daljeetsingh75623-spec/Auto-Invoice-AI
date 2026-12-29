@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   2. Generate invoices (Excel + PDF)
echo ============================================

if not exist venv\Scripts\python.exe (
    echo Creating virtual environment...
    python -m venv venv
    if errorlevel 1 goto failed
)

venv\Scripts\python.exe -c "import openpyxl, PIL, win32com" 2>nul
if errorlevel 1 (
    venv\Scripts\python.exe -m pip install -r requirements_2.txt
    if errorlevel 1 goto failed
)

echo Running 2_main.py...
venv\Scripts\python.exe 2_main.py %*
if errorlevel 2 goto warn
if errorlevel 1 goto failed

echo.
echo DONE! Invoices are in the "Final Invoice" folder.
pause
exit /b 0

:warn
echo.
echo DONE, but some rows were skipped. Please read the messages above.
pause
exit /b 0

:failed
echo.
echo FAILED. Please check the message above.
pause
exit /b 1
