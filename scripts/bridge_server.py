#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地 WebSocket 桥：一端接 Chrome 扩展（role=extension），一端接本仓库脚本（role=cli）。

协议（JSON 文本帧）
  cli  -> server : {"role":"cli","method":"evaluate","params":{...}}
  server -> ext  : {"id":"<uuid>","method":"evaluate","params":{...}}
  ext  -> server : {"id":"<uuid>","result"|"error":...}
  server -> cli  : {"result":...} 或 {"error":...}

用法：python bridge_server.py [--port 9444]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import time
import uuid

import websockets

HOST = "localhost"
PORT = 9444
TIMEOUT = 120

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("xianyu-bridge")

extension_ws = None
pending: dict[str, asyncio.Future] = {}
active_cli = 0
last_cli_at = time.monotonic()
started_at = time.time()
IDLE_EXIT = 0


async def handle_extension(ws):
    global extension_ws
    extension_ws = ws
    log.info("extension connected")
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            mid = msg.get("id")
            fut = pending.pop(mid, None) if mid else None
            if fut and not fut.done():
                fut.set_result({"error": msg["error"]} if msg.get("error") else {"result": msg.get("result")})
    finally:
        if extension_ws is ws:
            extension_ws = None
        log.info("extension disconnected")


async def handle_cli(ws, first):
    global active_cli, last_cli_at
    last_cli_at = time.monotonic()
    if first.get("method") == "__status__":
        await ws.send(json.dumps({"result": {
            "extension_connected": extension_ws is not None,
            "pid": os.getpid(),
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started_at)),
            "idle_exit_s": IDLE_EXIT,
            "idle_for_s": int(time.monotonic() - last_cli_at),
            "active_cli": active_cli,
        }}))
        return
    if extension_ws is None:
        await ws.send(json.dumps({"error": "extension not connected"}))
        return

    mid = str(uuid.uuid4())
    fut = asyncio.get_running_loop().create_future()
    pending[mid] = fut
    active_cli += 1
    try:
        await extension_ws.send(json.dumps(
            {"id": mid, "method": first.get("method"), "params": first.get("params", {})},
            ensure_ascii=False))
        try:
            resp = await asyncio.wait_for(fut, timeout=TIMEOUT)
        except asyncio.TimeoutError:
            pending.pop(mid, None)
            resp = {"error": "extension command timeout"}
    finally:
        active_cli -= 1
        last_cli_at = time.monotonic()
    await ws.send(json.dumps(resp, ensure_ascii=False))


async def handler(ws):
    try:
        first = json.loads(await ws.recv())
    except Exception:
        return
    role = first.get("role")
    if role == "extension":
        await handle_extension(ws)
    elif role == "cli":
        await handle_cli(ws, first)
    else:
        await ws.send(json.dumps({"error": f"unknown role: {role}"}))


async def idle_watchdog(idle_s: int):
    """没有任何脚本活动超过 idle_s 秒就自行退出，扩展会自动重连，下次用到再拉起。"""
    while True:
        await asyncio.sleep(5)
        if idle_s <= 0:
            continue
        idle_for = time.monotonic() - last_cli_at
        if active_cli == 0 and not pending and idle_for >= idle_s:
            log.info("空闲 %d 秒，桥自动退出", int(idle_for))
            os._exit(0)


async def main(port: int):
    log.info("listening on ws://%s:%s (idle-exit=%ss)", HOST, port, IDLE_EXIT or "off")
    async with websockets.serve(handler, HOST, port, max_size=80 * 1024 * 1024):
        asyncio.create_task(idle_watchdog(IDLE_EXIT))
        await asyncio.Future()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--idle-exit", type=int, default=int(os.environ.get("XY_BRIDGE_IDLE", "0")),
                    help="无脚本活动多少秒后自动退出；0 = 常驻")
    args = ap.parse_args()
    IDLE_EXIT = max(0, args.idle_exit)
    try:
        asyncio.run(main(args.port))
    except KeyboardInterrupt:
        pass