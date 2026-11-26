"""查卡片里被裁掉的公式：render_reply 的 report.json 只记 KaTeX 报错，公式比卡片宽、右边被 overflow:hidden 裁掉时照样报正常。

    python3 -I 群聊/回放/check_clip.py train-s1 [train-s2 …]   → 打印每张卡片超宽的公式，写 runs/<label>/clip.json

做法：只读调用会话 1 的 render/card.py、reply_format.py（不改它们），照样拼出卡片 HTML（图不放，图不影响公式宽），
在页面脚本里等字体加载完后，量每个公式（.katex-html）的右边界有没有超出它所在那一步的文字栏，再用 Chrome --dump-dom 读回来。
超出的就是截图里被裁掉的。2026-11-27 用 train-s1 校准：审查时肉眼发现被裁的 5 张卡片（train-07、train-13、sim-02、sim-05 第 2 轮、sim-08）都查出来了。
"""
import json, re, sys, html
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "群聊/render"))
import card  # noqa: E402
import reply_format  # noqa: E402

MEASURE = (
    "var ov=[];var ks=document.querySelectorAll('.katex-html');"
    "for(var j=0;j<ks.length;j++){var k=ks[j];var box=k.closest('li > div')||document.querySelector('.card');"
    "var r=k.getBoundingClientRect(),b=box.getBoundingClientRect();"
    # 单独一行的公式：.katex-html 的盒子被夹到栏宽，内容比盒子宽（scrollWidth）就是被裁；行内公式：右边界超出栏
    "var over=Math.max(k.scrollWidth-k.clientWidth,r.right-b.right);"
    "if(over>1){var t=k.closest('.tex');ov.push({display:!!(t&&t.classList.contains('display')),"
    "over_px:Math.round(over),width_px:Math.max(k.scrollWidth,Math.round(r.width)),box_px:Math.round(b.width),"
    "text:(k.textContent||'').slice(0,50)});}}"
    "document.body.setAttribute('data-ov',JSON.stringify(ov));"
)


def clipped(reply: str) -> list[dict]:
    parsed = reply_format.parse(reply)
    if not parsed.steps:
        return []
    texs = []
    for s in parsed.steps:   # 记下原始公式，按出现顺序和量出来的对上
        texs += [m.group(1) or m.group(2) for m in re.finditer(r"\\\[(.*?)\\\]|\\\((.*?)\\\)", s.text, re.S)]
    page = card.build_html(parsed, [{"ok": False} for _ in parsed.figures()], [])
    page = page.replace("function done(){", "function done(){" + MEASURE, 1)
    dom = card.rendered_dom(page)
    m = re.search(r'data-ov="([^"]*)"', dom)
    if not m:
        return [{"error": "Chrome 没读回测量结果"}]
    return json.loads(html.unescape(m.group(1)))


def main():
    for label in sys.argv[1:]:
        d = HERE / "runs" / label
        res = {}
        for meta in sorted(d.glob("*/meta.json")):
            m = json.loads(meta.read_text(encoding="utf-8"))
            for i, t in enumerate(m["turns"], 1):
                if not t.get("render", {}).get("has_card"):
                    continue
                reply = (meta.parent / f"t{i}" / "reply.txt").read_text(encoding="utf-8")
                ov = clipped(reply)
                key = f"{m['id']}#t{i}"
                res[key] = ov
                if ov:
                    print(label, key, json.dumps(ov, ensure_ascii=False))
        (d / "clip.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(label, f"卡片 {len(res)} 张，有公式超宽的 {sum(1 for v in res.values() if v)} 张")


if __name__ == "__main__":
    main()
