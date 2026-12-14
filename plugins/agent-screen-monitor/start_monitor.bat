@echo off
rem Launch the agent screen monitor with no visible console window.
rem The pythonw process keeps running in the background.
start "" pythonw "%~dp0..\main.py" %*
