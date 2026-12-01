@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo [错误] 未找到虚拟环境 .venv，请先运行部署脚本
  pause
  exit /b 1
)
start "XianyuBridge" /min ".venv\Scripts\pythonw.exe" scripts\bridge_server.py
echo 桥已启动：ws://localhost:9444
echo 请保持 Chrome 打开并已加载 Xianyu Bridge 扩展。
timeout /t 3 >nul
exit /b 0