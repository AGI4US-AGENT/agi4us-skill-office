@echo off
setlocal
python "%~dp0state_hook.py" "%~1" "%~2"
exit /b %errorlevel%
