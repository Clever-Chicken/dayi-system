"""台式机上以低权限账号 texjail 常驻的渲染进程。由计划任务 TexJailWorker 用 C:\\Python314\\python.exe 启动（只用标准库）。

texjail 读不到 C:\\Users\\Administrator（含 %LOCALAPPDATA%\\hermes），所以就算模型写出的 TikZ 绕过了白名单，也读不到 .env。
所有碰模型输出的事（拆格式、编 TeX、pdftocairo、Chrome 截图）都在这个进程里做，Administrator 那边只写一个文本文件、读回 PNG 和 JSON。

目录（setup_texjail.ps1 建好、设好权限）：
  C:\\texjail\\render\\        渲染代码，texjail 只读
  C:\\texjail\\spool\\in\\     待渲染的回复 <id>.txt（jail_client.py 写）
  C:\\texjail\\spool\\work\\   正在渲染的
  C:\\texjail\\spool\\out\\    结果 <id>\\{text.txt, card.png, report.json}
  C:\\texjail\\spool\\tmp\\    TeX 和 Chrome 的临时目录
  C:\\texjail\\spool\\worker.alive  心跳，每 0.5 秒刷新
    C:\\Python314\\python.exe -I C:\\texjail\\render\\windows\\jail_worker.py [--once]
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(os.environ.get("TEXJAIL_ROOT", r"C:\texjail"))
SPOOL = ROOT / "spool"
IN, WORK, OUT, TMP, ALIVE = SPOOL / "in", SPOOL / "work", SPOOL / "out", SPOOL / "tmp", SPOOL / "worker.alive"
JOB = re.compile(r"^[A-Za-z0-9_-]{1,64}\.txt$")
KEEP_SECONDS = 3600          # 结果留一小时
WORKERS = 2

RENDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RENDER))


def render_one(job: Path) -> None:
    from render_reply import render_reply
    jid = job.stem
    part, final = OUT / f"{jid}.part", OUT / jid
    try:
        text = job.read_text(encoding="utf-8")
        render_reply(text, part, checks=True)
    except Exception:   # noqa: BLE001
        part.mkdir(parents=True, exist_ok=True)
        (part / "error.txt").write_text(traceback.format_exc()[-2000:], encoding="utf-8")
    finally:
        job.unlink(missing_ok=True)
    shutil.rmtree(final, ignore_errors=True)
    os.replace(part, final)


def sweep() -> None:
    now = time.time()
    for d in OUT.iterdir():
        try:
            if now - d.stat().st_mtime > KEEP_SECONDS:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    for f in TMP.iterdir():
        try:
            if now - f.stat().st_mtime > KEEP_SECONDS:
                shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink()
        except OSError:
            pass


def main() -> int:
    once = "--once" in sys.argv
    for d in (IN, WORK, OUT, TMP):
        d.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = os.environ["TMP"] = str(TMP)
    import tempfile
    tempfile.tempdir = str(TMP)
    last_sweep = 0.0
    with ThreadPoolExecutor(WORKERS) as pool:
        while True:
            ALIVE.write_text(str(time.time()), encoding="utf-8")
            jobs = sorted((p for p in IN.iterdir() if JOB.match(p.name)), key=lambda p: p.stat().st_mtime)
            for job in jobs:
                claimed = WORK / job.name
                try:
                    os.replace(job, claimed)   # 认领；别的进程先拿走了就跳过
                except OSError:
                    continue
                pool.submit(render_one, claimed)
            if once and not jobs:
                break
            if time.time() - last_sweep > 300:
                sweep()
                last_sweep = time.time()
            time.sleep(0.5 if not jobs else 0.05)
    return 0


if __name__ == "__main__":
    sys.exit(main())
