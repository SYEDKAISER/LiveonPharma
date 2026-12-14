@echo off
setlocal
cd /d "%~dp0"
python -c "import db; b = db.create_backup('manual'); print('Backup saved:', b['filename'], '(' + str(b['size_bytes']) + ' bytes)')"
pause
