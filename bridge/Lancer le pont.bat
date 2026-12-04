@echo off
chcp 65001 >nul
title Pont MT5 - Big Benj Charts
cd /d "%~dp0"
echo.
echo  ===  Pont MT5 - Big Benj Charts  ===
echo  Relie ton MetaTrader 5 (Exness, XM...) au site. Laisse cette fenetre ouverte.
echo.

where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
  echo  Python n'est pas installe sur cet ordinateur.
  echo  Installe-le depuis https://www.python.org/downloads/ en cochant "Add Python to PATH",
  echo  puis relance ce fichier.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo  Premiere installation (une minute)...
  %PY% -m venv .venv || (echo  Echec de la creation de l'environnement Python. & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check MetaTrader5 websockets numpy || (echo  Echec de l'installation. Verifie ta connexion internet. & pause & exit /b 1)
)

".venv\Scripts\python.exe" pont_mt5.py
pause
