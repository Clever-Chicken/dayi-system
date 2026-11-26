"""Administrator 这边（群聊插件、Hermes 自带的 Python）调用：把一段模型回复交给 texjail 渲染，等结果。只用标准库。

    from jail_client import render_in_jail
    res = render_in_jail(回复文本, timeout=120, dest_dir=插件自己的卡片目录)
    # res is None：超时或渲染进程不在，插件只发文字（第 1 条文字插件自己从流里已经有了，这里不回传）
    # res["card"]：校验过、拷进 dest_dir 的卡片 PNG 路径或 None；res["report"]：report.json 的内容（只记日志）

命令行自测：python jail_client.py 回复.txt

卡片 PNG 是 texjail 写的，spool 目录 texjail 也能改，所以：路径上任何一级是重解析点（junction、符号链接）都不认；
PNG 只读一次，对读到的字节校验（PNG 文件头、宽 1125、高不超过 MAX_HEIGHT_PX、大小不超过 MAX_BYTES），
再把这份字节写进 texjail 写不了的 dest_dir（插件自己的目录），交出去的是那份拷贝（第 55 条：只放行渲染器输出目录里的卡片 PNG）。
投递的任务文件用随机名、独占创建，不会顺着 texjail 预先放好的链接写到别处。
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
DEFAULT_DEST = Path(os.environ.get("LOCALAPPDATA", ".")) / "qq-group-cards"
REPARSE = 0x400   # FILE_ATTRIBUTE_REPARSE_POINT


def worker_alive(stale: float = 5.0) -> bool:
    try:
        return time.time() - float(ALIVE.read_text(encoding="utf-8")) < stale
    except (OSError, ValueError):
        return False


def ensure_worker() -> None:
    if not worker_alive():
        subprocess.run(["schtasks", "/run", "/tn", TASK], capture_output=True, timeout=15)


def plain(path: Path) -> bool:
    """path 和它在 SPOOL 下的每一级都不是重解析点、不是符号链接。"""
    p = path
    while True:
        try:
            st = os.lstat(p)
        except OSError:
            return False
        if getattr(st, "st_file_attributes", 0) & REPARSE or os.path.islink(p):
            return False
        if p == SPOOL or p.parent == p:
            return True
        p = p.parent


def png_ok(data: bytes) -> bool:
    if len(data) > MAX_BYTES or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return False
    w, h = struct.unpack(">II", data[16:24])
    return w == WIDTH_PX and 0 < h <= MAX_HEIGHT_PX


def read_small(path: Path, limit: int) -> bytes | None:
    if not plain(path):
        return None
    try:
        with open(path, "rb") as f:
            data = f.read(limit + 1)
    except OSError:
        return None
    return data if len(data) <= limit else None


def render_in_jail(reply: str, timeout: float = 120.0, dest_dir: Path = DEFAULT_DEST) -> dict | None:
    ensure_worker()
    jid = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(8)
    tmp = IN / f"{jid}.tmp"
    with open(tmp, "x", encoding="utf-8") as f:   # 独占创建：已经有同名的（链接）就失败
        f.write(reply)
    os.replace(tmp, IN / f"{jid}.txt")
    done, deadline, kicked = OUT / jid, time.time() + timeout, time.time()
    while time.time() < deadline:
        if done.is_dir():
            raw = read_small(done / "report.json", 2 * 1024 * 1024)
            try:
                report = json.loads(raw.decode("utf-8")) if raw else {}
            except ValueError:
                report = {}
            card = None
            data = read_small(done / "card.png", MAX_BYTES)
            if data and png_ok(data):
                dest_dir.mkdir(parents=True, exist_ok=True)
                card = dest_dir / f"{jid}.png"
                with open(card, "xb") as f:
                    f.write(data)
            return {"report": report, "card": str(card) if card else None}
        if time.time() - kicked > 3 and (IN / f"{jid}.txt").exists():   # 3 秒没人认领，再拉一次渲染进程
            ensure_worker()
            kicked = time.time()
        time.sleep(0.2)
    (IN / f"{jid}.txt").unlink(missing_ok=True)
    return None


if __name__ == "__main__":
    t0 = time.time()
    res = render_in_jail(Path(sys.argv[1]).read_text(encoding="utf-8"), dest_dir=Path(os.environ.get("TEMP", ".")) / "qq-group-cards-test")
    print(json.dumps({"seconds": round(time.time() - t0, 2), "ok": bool(res), "card": res and res["card"],
                      "report_ok": res and res["report"].get("ok")}, ensure_ascii=False))
