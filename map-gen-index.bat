@echo off
chcp 65001 >nul
setlocal
rem 项目目录写死：这个 bat 可以放到任意目录（例如已加入 PATH 的文件夹）
cd /d "D:\AI\AI_Projects\Map-gen"

set "PYTHONIOENCODING=utf-8"

where python >nul 2>nul
if errorlevel 1 (
  echo 未找到 python 命令，请先安装 Python 3.10 及以上版本并加入 PATH。
  pause
  exit /b 1
)

python main.py index %*
if errorlevel 1 pause
