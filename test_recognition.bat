@echo off
cd /d "%~dp0"
python bgm_switcher.py --dry-run --save-debug
pause
