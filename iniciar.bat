@echo off
REM Abre o Explicador (fica na bandeja do sistema). Atalho: Ctrl+Shift+X
set VENV=%USERPROFILE%\.assistente_pdf\venv
if not exist "%VENV%\Scripts\pythonw.exe" (
  echo Criando ambiente Python pela primeira vez...
  python -m venv "%VENV%"
  "%VENV%\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
)
start "" "%VENV%\Scripts\pythonw.exe" "%~dp0app.py"
