@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"

where python >nul 2>nul
if errorlevel 1 (
  echo 未找到 python 命令，请先安装 Python 3.10 及以上版本并加入 PATH。
  pause
  exit /b 1
)

python -c "import jinja2, pydantic, webview" >nul 2>nul
if errorlevel 1 (
  echo 首次运行，正在安装依赖（jinja2 / pydantic / pywebview）...
  python -m pip install -r "%~dp0requirements.txt"
  if errorlevel 1 (
    echo.
    echo 依赖安装失败，请检查网络后手动执行：python -m pip install -r requirements.txt
    pause
    exit /b 1
  )
)

if "%~1"=="" (
  python main.py gui
) else (
  python main.py %*
)
if errorlevel 1 pause
