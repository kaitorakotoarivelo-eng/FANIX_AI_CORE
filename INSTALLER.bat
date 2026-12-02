@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title FANIX AI CORE - Installation
echo ==========================================
echo   FANIX AI CORE - Installation
echo ==========================================
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopython

%PY% -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,13) else 1)"
if errorlevel 1 goto badpython

echo [1/3] Creation de l'environnement Python...
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if errorlevel 1 goto fail

echo [2/3] Installation des composants (PySide6, environ 150 Mo)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail

echo [3/3] Moteur KoboldCpp...
if not exist engine mkdir engine
if exist engine\koboldcpp*.exe goto haveengine
if exist koboldcpp*.exe goto haveengine
echo KoboldCpp n'a pas ete trouve (ni dans le dossier engine, ni a cote de FANIX).
set "ANS="
set /p ANS="Le telecharger maintenant depuis GitHub (environ 70 Mo, version sans CUDA, compatible Vulkan) ? O/N : "
if /i not "%ANS%"=="O" goto skipengine
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://github.com/LostRuins/koboldcpp/releases/latest/download/koboldcpp_nocuda.exe' -OutFile 'engine\koboldcpp_nocuda.exe.part'; Move-Item -Force 'engine\koboldcpp_nocuda.exe.part' 'engine\koboldcpp_nocuda.exe'; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
if errorlevel 1 goto enginefail
echo KoboldCpp telecharge dans le dossier engine.
goto done

:haveengine
echo KoboldCpp deja present.
goto done

:skipengine
echo Ok. Place koboldcpp.exe dans le dossier engine, ou choisis-le dans FANIX.
goto done

:enginefail
echo Le telechargement a echoue. Telecharge koboldcpp a la main sur
echo https://github.com/LostRuins/koboldcpp/releases et place le .exe dans le dossier engine.
goto done

:done
echo.
echo ==========================================
echo   Installation terminee. Lance LANCER.bat
echo ==========================================
pause
exit /b 0

:nopython
echo Python n'est pas installe. Installe Python 3.12 depuis https://www.python.org/downloads/
echo et COCHE la case "Add python.exe to PATH" pendant l'installation. Puis relance ce fichier.
start https://www.python.org/downloads/
pause
exit /b 1

:badpython
echo Ta version de Python n'est pas compatible. Installe Python 3.12 (versions 3.10 a 3.13 acceptees).
start https://www.python.org/downloads/
pause
exit /b 1

:fail
echo.
echo L'installation a echoue. Verifie ta connexion internet puis relance INSTALLER.bat.
pause
exit /b 1
