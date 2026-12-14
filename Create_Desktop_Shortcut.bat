@echo off
setlocal
set "TARGET=%~dp0Setup_And_Run.bat"
set "WORKDIR=%~dp0"
set "SHORTCUT=%USERPROFILE%\Desktop\Liveon Pharma Billing.lnk"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s = (New-Object -COM WScript.Shell).CreateShortcut('%SHORTCUT%'); $s.TargetPath = '%TARGET%'; $s.WorkingDirectory = '%WORKDIR%'; $s.Description = 'Liveon Pharmaceutical GST Invoice & Billing'; $s.Save()"

if exist "%SHORTCUT%" (
    echo Desktop shortcut created: %SHORTCUT%
) else (
    echo Could not create Desktop shortcut automatically.
)
pause
