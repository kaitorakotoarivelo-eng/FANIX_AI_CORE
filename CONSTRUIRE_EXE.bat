@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Lance d'abord INSTALLER.bat
    pause
    exit /b 1
)
echo Installation de PyInstaller...
".venv\Scripts\python.exe" -m pip install pyinstaller
if errorlevel 1 goto fail
echo Construction de FANIX.exe...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --windowed --name FANIX --collect-submodules fanix main.py
if errorlevel 1 goto fail
if not exist dist\FANIX\engine mkdir dist\FANIX\engine
echo.
echo Termine : dist\FANIX\FANIX.exe
echo Place koboldcpp.exe dans dist\FANIX\engine (ou a cote de FANIX.exe).
echo Tu peux copier tout le dossier dist\FANIX ou tu veux.
pause
exit /b 0
:fail
echo La construction a echoue.
pause
exit /b 1
