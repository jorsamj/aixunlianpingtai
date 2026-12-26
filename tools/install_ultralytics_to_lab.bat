@echo off
chcp 65001 > nul
set BASE=D:\lab\yolosuanfa\Ultralytics
mkdir "%BASE%" 2>nul
cd /d "%BASE%"
where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 没有检测到 Python。
  pause
  exit /b 1
)
if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install -U pip
rem Keep the version pinned to requirements.txt; newer releases drift from the
rem platform contract (yolo checks and model loading are validated against it).
pip install "ultralytics==8.4.127" -i https://pypi.tuna.tsinghua.edu.cn/simple
yolo checks
pause
