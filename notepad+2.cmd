@echo off
rem Start notepad+2 without a console window. Files can be passed as arguments.
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0run.py" %*
