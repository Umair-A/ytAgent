@echo off
REM AI Video Agent launcher - usage: run.bat [research|download|edit|upload|monitor|run-once|start|dashboard]
cd /d "%~dp0"
call venv\Scripts\activate.bat
python main.py %*
