"""Administrator 这边（群聊插件、Hermes 自带的 Python）调用：把一段模型回复交给 texjail 渲染，等结果。只用标准库。

    from jail_client import render_in_jail
    res = render_in_jail(回复文本, timeout=120)
    # res is None：超时或渲染进程不在，插件只发文字
    # res["text"]：第 1 条文字；res["card"]：校验过的卡片 PNG 路径或 None；res["report"]：report.json 的内容

命令行自测：python jail_client.py 回复.txt

卡片 PNG 是 texjail 写的，这里先校验（PNG 文件头、宽 1125、高不超过 MAX_HEIGHT_PX、大小不超过 MAX_BYTES）再交出去，
插件只发这个路径（第 55 条：只放行渲染器输出目录里的卡片 PNG）。
"""
from __future__ import annotations

import json
import os
import secrets
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("TEXJAIL_ROOT", r"C:\texjail"))
SPOOL = ROOT / "spool"
IN, OUT, ALIVE = SPOOL / "in", SPOOL / "out", SPOOL / "worker.alive"
TASK = "TexJailWorker"
WIDTH_PX, MAX_HEIGHT_PX, MAX_BYTES = 1125, 18000, 15 * 1024 * 1024


def worker_alive(stale: float = 5.0) -> bool:
    try:
        return time.time() - float(ALIVE.read_text(encoding="utf-8")) < stale
    except (OSError, ValueError):
        return False


def ensure_worker() -> None:
    if not worker_alive():
        subprocess.run(["schtasks", "/run", "/tn", TASK], capture_output=True, timeout=15)


def check_png(path: Path) -> bool:
    try:
        if path.stat().st_size > MAX_BYTES:
            return False
        head = path.read_bytes()[:24]
        if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
            return False
        w, h = struct.unpack(">II", head[16:24])
        return w == WIDTH_PX and 0 < h <= MAX_HEIGHT_PX
    except OSError:
        return False


def render_in_jail(reply: str, timeout: float = 120.0) -> dict | None:
    ensure_worker()
    jid = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4)
    tmp = IN / f"{jid}.tmp"
    tmp.write_text(reply, encoding="utf-8")
    os.replace(tmp, IN / f"{jid}.txt")
    done, deadline, kicked = OUT / jid, time.time() + timeout, time.time()
    while time.time() < deadline:
        if done.is_dir():
            report = {}
            try:
                report = json.loads((done / "report.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            text_file = done / "text.txt"
            card = done / "card.png"
            return {"dir": str(done), "report": report,
                    "text": text_file.read_text(encoding="utf-8") if text_file.is_file() else None,
                    "card": str(card) if card.is_file() and check_png(card) else None}
        if time.time() - kicked > 3 and (IN / f"{jid}.txt").exists():   # 3 秒没人认领，再拉一次渲染进程
            ensure_worker()
            kicked = time.time()
        time.sleep(0.2)
    (IN / f"{jid}.txt").unlink(missing_ok=True)
    return None


if __name__ == "__main__":
    t0 = time.time()
    res = render_in_jail(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps({"seconds": round(time.time() - t0, 2), "ok": bool(res), "card": res and res["card"],
                      "report_ok": res and res["report"].get("ok")}, ensure_ascii=False))
