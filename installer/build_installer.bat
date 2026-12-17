@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"

where python >nul 2>nul
if errorlevel 1 (
  echo 未找到 python 命令，请先安装 Python 3.10 及以上版本。
  pause
  exit /b 1
)

python -m pip install --upgrade pyinstaller
if errorlevel 1 goto fail

python -m PyInstaller --noconfirm --onefile --windowed --name map-gen-installer ^
  --distpath "..\dist" --workpath "..\build" --specpath "..\build" install_agent.py
if errorlevel 1 goto fail

echo.
echo 生成完成：%~dp0..\dist\map-gen-installer.exe
echo 把 exe 上传到 GitHub Releases 即可供其他人一键安装。
pause
exit /b 0

:fail
echo.
echo 打包失败，请检查上面的错误信息。
pause
exit /b 1
