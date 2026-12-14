@echo off
rem Compatibility entrypoint; preserve hook ancestry and stdin.
python "%~dp0launch.py" %*
exit /b %errorlevel%
