#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
桥服务按需启停。设计原则：不常驻、不开机自启。

  start    用的时候拉起来（默认 15 分钟无脚本活动自动退出）
  ensure   没起就起，起了就复用
  stop     用完立刻关掉
  status   看端口 / 扩展连接 / 剩余空闲时间
  autostart-on / autostart-off   (Windows 开机自启开关，默认关闭)

用法
  python bridge_ctl.py start [--idle 900]
  python bridge_ctl.py status
  python bridge_ctl.py stop
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
PIDFILE = os.path.join(DATA, "bridge.pid")
SCRIPT = os.path.join(HERE, "bridge_server.py")
DEFAULT_PORT = 9444
DEFAULT_IDLE = int(os.environ.get("XY_BRIDGE_IDLE", "900"))
IS_WIN = os.name == "nt"


def port_open(port: int = DEFAULT_PORT, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def port_owner_pid(port: int = DEFAULT_PORT) -> int | None:
    if not IS_WIN:
        return None
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return None
    for line in out.splitlines():
        if (":%d" % port) in line and "LISTENING" in line.upper():
            parts = line.split()
            if len(parts) >= 5 and parts[-1].isdigit():
                return int(parts[-1])
    return None


def read_pid() -> int | None:
    try:
        with open(PIDFILE, encoding="utf-8") as f:
            return int(f.read().strip())
    except Exception:
        return None


def kill_pid(pid: int) -> bool:
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                           capture_output=True, timeout=15)
        else:
            os.kill(pid, 15)
        return True
    except Exception:
        return False


def write_pid(pid: int):
    os.makedirs(DATA, exist_ok=True)
    with open(PIDFILE, "w", encoding="utf-8") as f:
        f.write(str(pid))


def start(idle: int = DEFAULT_IDLE, port: int = DEFAULT_PORT, quiet: bool = False) -> dict:
    if port_open(port):
        pid = port_owner_pid(port)
        if pid:
            write_pid(pid)
        return {"started": False, "reason": "already_running", "pid": pid, "port": port}
    creation = 0
    if IS_WIN:
        creation = (getattr(subprocess, "DETACHED_PROCESS", 0)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | 0x08000000)   # CREATE_NO_WINDOW：不弹黑窗
    proc = subprocess.Popen(
        [sys.executable, SCRIPT, "--port", str(port), "--idle-exit", str(idle)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=creation, cwd=ROOT)
    write_pid(proc.pid)
    for _ in range(30):
        time.sleep(0.2)
        if port_open(port):
            return {"started": True, "pid": proc.pid, "port": port, "idle_exit_s": idle}
    return {"started": False, "reason": "timeout_waiting_port", "pid": proc.pid, "port": port}


def stop() -> dict:
    killed = []
    for pid in {read_pid(), port_owner_pid()}:
        if pid and kill_pid(pid):
            killed.append(pid)
    time.sleep(0.5)
    for _ in range(10):
        if not port_open():
            break
        time.sleep(0.3)
    try:
        os.remove(PIDFILE)
    except Exception:
        pass
    return {"stopped": not port_open(), "killed": killed}


def status() -> dict:
    sys.path.insert(0, HERE)
    up = port_open()
    info = {"server_running": up, "port": DEFAULT_PORT, "pid": port_owner_pid() if up else None}
    if up:
        import websockets.sync.client as ws_client
        try:
            with ws_client.connect("ws://localhost:%d" % DEFAULT_PORT, max_size=1024 * 1024) as ws:
                ws.send(json.dumps({"role": "cli", "method": "__status__"}))
                res = json.loads(ws.recv(timeout=5)).get("result", {})
            info.update(res)
        except Exception as exc:
            info["error"] = str(exc)[:120]
    return info


AUTOSTART_DIR = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                             "Start Menu", "Programs", "Startup")
AUTOSTART_LNK = os.path.join(AUTOSTART_DIR, "XianyuBridge.lnk")


def autostart(enable: bool) -> dict:
    if not IS_WIN:
        return {"ok": False, "error": "only windows"}
    if enable:
        ps = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
            "$s.TargetPath='%s';$s.Arguments='%s';$s.WindowStyle=7;$s.Save()"
            % (AUTOSTART_LNK, sys.executable, '"%s" --idle-exit 0' % SCRIPT))
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30)
        return {"autostart": os.path.exists(AUTOSTART_LNK)}
    try:
        os.remove(AUTOSTART_LNK)
    except Exception:
        pass
    return {"autostart": os.path.exists(AUTOSTART_LNK)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["start", "stop", "status", "ensure", "restart",
                                       "autostart-on", "autostart-off"])
    ap.add_argument("--idle", type=int, default=DEFAULT_IDLE, help="空闲多少秒自动退出，0=常驻")
    args = ap.parse_args()

    if args.action == "start":
        out = start(args.idle)
    elif args.action == "ensure":
        out = start(args.idle)
    elif args.action == "stop":
        out = stop()
    elif args.action == "restart":
        stop()
        out = start(args.idle)
    elif args.action == "status":
        out = status()
    elif args.action == "autostart-on":
        out = autostart(True)
    else:
        out = autostart(False)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
