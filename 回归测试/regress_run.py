"""Run the regression questions headless with claude -p (stream-json, multi-turn, real image blocks).

python3 -I regress_run.py --variant mac|hermes --label old|new [--soul FILE] [--only q1,q3] [--model M]
- mac:    cwd /Users/shaohongji/Documents/日常对话/答疑 (its output style, skill switches, local CLAUDE.md apply),
          default Claude Code system prompt, default tools.
- hermes: cwd = this folder's runs dir, --system-prompt-file SOUL, no tools (Hermes answers from the prompt alone).
Sessions are not persisted. Output: runs/<label>-<variant>/<qid>.md and .jsonl
"""
import argparse, base64, json, mimetypes, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
R = Path(__file__).resolve().parent
DAYI = Path("/Users/shaohongji/Documents/日常对话/答疑")

def msg(turn):
    content = []
    for p in turn["images"]:
        b = (R / p).read_bytes()
        mt = mimetypes.guess_type(p)[0] or "image/png"
        content.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": base64.b64encode(b).decode()}})
    if turn["text"]:
        content.append({"type": "text", "text": turn["text"]})
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}, ensure_ascii=False)

def run(q, a, outdir):
    turns = q["turns"][a.variant]
    stdin = "\n".join(msg(t) for t in turns) + "\n"
    cmd = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--model", a.model, "--no-session-persistence"]
    if a.variant == "hermes":
        cmd += ["--system-prompt-file", str(Path(a.soul).resolve()), "--tools", ""]
        cwd = outdir
    else:
        cwd = DAYI
    errf = open(outdir / f"{q['id']}.stderr", "w")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errf, text=True, cwd=cwd)
    lines, results, tools = [], [], []
    for t in turns:  # one turn at a time: send, then read until its result event
        proc.stdin.write(msg(t) + "\n"); proc.stdin.flush()
        for l in proc.stdout:
            lines.append(l)
            try: r = json.loads(l)
            except Exception: continue
            if r.get("type") == "assistant":
                for c in r["message"]["content"]:
                    if c.get("type") == "tool_use": tools.append(c["name"] + ":" + json.dumps(c["input"], ensure_ascii=False)[:60])
            if r.get("type") == "result":
                results.append(r.get("result") or ""); break
    proc.stdin.close()
    lines.append(proc.stdout.read())
    proc.wait(timeout=600); errf.close()
    err = (outdir / f"{q['id']}.stderr").read_text()
    class P: pass
    p = P(); p.returncode = proc.returncode; p.stderr = err
    (outdir / f"{q['id']}.jsonl").write_text("".join(lines), encoding="utf-8")
    md = [f"# {q['id']} {q['title']}（{a.label} · {a.variant}）", "", f"来源：{q['source']}", f"工具调用：{'; '.join(tools) or '无'}", ""]
    for i, t in enumerate(turns):
        md += [f"## 第 {i+1} 轮 · 输入", "", "```text", (t["text"] or "（只有图）") + ("\n" + "\n".join("[图] " + x for x in t["images"]) if t["images"] else ""), "```", "",
               f"## 第 {i+1} 轮 · 回答", "", results[i] if i < len(results) else f"（没有输出，退出码 {p.returncode}：{p.stderr[-300:]}）", ""]
    (outdir / f"{q['id']}.md").write_text("\n".join(md), encoding="utf-8")
    return q["id"], len(results), len(turns), p.returncode

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", required=True, choices=["mac", "hermes"])
    ap.add_argument("--label", required=True)
    ap.add_argument("--soul")
    ap.add_argument("--only")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    a = ap.parse_args()
    if a.variant == "hermes" and not a.soul: sys.exit("--soul required for hermes")
    outdir = R / "runs" / f"{a.label}-{a.variant}"; outdir.mkdir(parents=True, exist_ok=True)
    qs = [json.loads(f.read_text()) for f in sorted((R / "inputs").glob("q*.json"))]
    if a.only: qs = [q for q in qs if q["id"] in a.only.split(",")]
    with ThreadPoolExecutor(5) as ex:
        for res in ex.map(lambda q: run(q, a, outdir), qs):
            print(json.dumps(res), flush=True)

if __name__ == "__main__":
    main()
