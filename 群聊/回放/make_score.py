"""新测试集的单模型打分页（决策第 66、109 条）：每道一份回复，三档加批注。

    python3 -I 群聊/回放/make_score.py --label newtest-s10      → 群聊/回放/打分-新测试集.html
    python3 -I 群聊/回放/make_score.py --label newtest-gpt --tag gpt   → 打分-新测试集-gpt.html、新测试集-gpt/（会话 10）
    python3 -I 群聊/回放/make_score.py --set accept --label accept-b3 --tag accept   → 换版验收 30 道（决策第 157、167 条）

--tag 让第二次验收另用一套文件（页面、卡片目录、来源、分数），不覆盖前一次的；不带 --tag 照旧。--set 不是 test 时不带 --tag 就用 set 名当 tag。

- 题取 群聊/题集/<set>.jsonl（默认 test，会话 9 起是新测试集 test-31～test-60；accept 是换版验收 test-61～test-90），
  回复取 runs/<label>/<id>/ 最后一轮。
- 学生看到的是什么，页面就放什么：第 1 条是 render_reply 拆出来的 text.txt；卡片出成了才放卡片。
- 卡片 PNG 拷成 新测试集/img/<id>.png（不进 git，重跑本脚本可重建），页面只引用这些；来源（label、模型、提示词 md5）写进 新测试集/来源.json。
- 页面里不放模型名、用时和 token，免得影响打分；这些在 stats.py 出的 回放-<label>.md 里。
- 由 serve.py --single 在 127.0.0.1 上打开，分数由页面 POST 给 serve.py，写进 打分-新测试集.json。
  页面有学生照片、昵称和原话，只在本机看，不传任何外部网站。
"""
import argparse, json, shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def paths(tag=None):
    """不带 tag 是会话 9 那一套；带 tag（会话 10 起）各文件名后面加 -<tag>。serve.py、summarize.py 共用。"""
    suf = f"-{tag}" if tag else ""
    return {"out_dir": HERE / f"新测试集{suf}", "page": HERE / f"打分-新测试集{suf}.html",
            "scores": HERE / f"打分-新测试集{suf}.json", "url_dir": f"/群聊/回放/新测试集{suf}/img/"}


def answer(label, qid):
    d = HERE / "runs" / label / qid
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    t = meta["turns"][-1]
    if len(meta["turns"]) != meta["turns_sent"] or t.get("error") or t.get("is_error"):
        raise SystemExit(f"{label}/{qid} 没跑完或报错（{t.get('error') or t.get('api_error')}），先用 replay.py --only {qid} 重跑")
    rdir = d / f"t{len(meta['turns'])}" / "render"
    text = (rdir / "text.txt").read_text(encoding="utf-8") if (rdir / "text.txt").exists() else ""
    if not text:
        raise SystemExit(f"{label}/{qid} 拆不出第 1 条文字（render 报错 {t['render'].get('errors')}），先看回复再决定")
    card = rdir / "card.png"
    return {"text": text, "card": card if card.exists() and t["render"].get("card_ok") else None,
            "card_broken": bool(t["render"].get("has_card") and not t["render"].get("card_ok"))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--tag", help="另用一套文件（会话 10 的 GPT 重跑用 gpt），不覆盖会话 9 的打分页")
    ap.add_argument("--set", default="test", choices=["test", "accept"], help="群聊/题集/<set>.jsonl")
    a = ap.parse_args()
    if a.set != "test" and not a.tag:
        a.tag = a.set   # 免得覆盖会话 9 那套（打分-新测试集.html、新测试集/）
    P = paths(a.tag)
    OUT_DIR, PAGE = P["out_dir"], P["page"]
    qs = [json.loads(l) for l in open(ROOT / f"群聊/题集/{a.set}.jsonl", encoding="utf-8")]
    run = json.loads((HERE / "runs" / a.label / "run.json").read_text(encoding="utf-8"))
    img = OUT_DIR / "img"
    if img.exists():
        shutil.rmtree(img)
    img.mkdir(parents=True)
    items = []
    for q in qs:
        s = answer(a.label, q["id"])
        url = None
        if s["card"]:
            shutil.copyfile(s["card"], img / f"{q['id']}.png")
            url = f"{P['url_dir']}{q['id']}.png"
        items.append({"id": q["id"], "intent": q["intent"], "source": q.get("thread_id"),
                      "student": q["student_text"], "images": ["/" + p for p in q["images"]],
                      "senior": [{"role": r["role"], "time": r["time"][5:16], "text": r["text"], "images": ["/" + p for p in r["images"]]}
                                 for r in q["senior_reply"]],
                      "followups": [{"time": r["time"][5:16], "text": r["text"], "images": ["/" + p for p in r["images"]]}
                                    for r in q.get("followups") or []],
                      "reply": {"text": s["text"], "card": url, "card_broken": s["card_broken"]}})
    (OUT_DIR / "来源.json").write_text(json.dumps({"set": a.set, "label": a.label, "model": run["model"], "effort": run["effort"],
                                                   "soul_md5": run.get("soul_md5"), "skill_head": run.get("skill_head"),
                                                   "ids": [q["id"] for q in qs]}, ensure_ascii=False, indent=1), encoding="utf-8")
    title = "换版验收打分" if a.set == "accept" else "新测试集打分" + ("（第二次）" if a.tag else "")
    PAGE.write_text(TEMPLATE.replace("新测试集打分", title).replace("__DATA__", json.dumps(items, ensure_ascii=False).replace("</", "<\\/")),
                    encoding="utf-8")
    print(PAGE.name, len(items), f"道；来源在 {OUT_DIR.name}/来源.json")


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>新测试集打分</title>
<style>
  :root { --ink:#2f2e44; --muted:#6b6a80; --line:#dcd8e6; --bg:#f7f6fa; --card:#ffffff; --accent:#5a6f99;
          --ok:#2e7d4f; --fix:#b7791f; --bad:#c0392b; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--ink); font: 15px/1.6 -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; }
  header { position:sticky; top:0; z-index:5; background:#fff; border-bottom:1px solid var(--line); padding:10px 16px; display:flex; gap:16px; align-items:center; flex-wrap:wrap; }
  header h1 { font-size:17px; margin:0; }
  #progress { color:var(--muted); }
  #tally { color:var(--muted); font-size:13px; }
  #saved { color:var(--ok); font-size:13px; }
  #err { color:var(--bad); font-size:13px; }
  .bar { flex:1; min-width:120px; height:6px; background:var(--line); border-radius:3px; overflow:hidden; }
  .bar i { display:block; height:100%; background:var(--accent); width:0; }
  nav { padding:8px 16px; display:flex; flex-wrap:wrap; gap:4px; }
  nav a { font-size:12px; padding:2px 6px; border-radius:4px; background:#fff; border:1px solid var(--line); color:var(--ink); text-decoration:none; }
  nav a.g-ok { background:#e5efe8; border-color:#b9d6c3; }
  nav a.g-fix { background:#f6ecd9; border-color:#e2c99a; }
  nav a.g-bad { background:#f5dcd9; border-color:#e0a9a2; }
  main { max-width:1500px; margin:0 auto; padding:0 16px 80px; }
  section.q { background:var(--card); border:1px solid var(--line); border-radius:10px; margin:18px 0; padding:14px 16px; }
  .qhead { display:flex; gap:10px; align-items:baseline; flex-wrap:wrap; margin-bottom:8px; }
  .qhead b { font-size:16px; }
  .tag { font-size:12px; color:var(--muted); border:1px solid var(--line); border-radius:4px; padding:0 6px; }
  .cols { display:grid; grid-template-columns: 1fr 1fr 1fr; gap:14px; }
  .box { border:1px solid var(--line); border-radius:8px; padding:10px 12px; background:#fcfbfe; min-width:0; }
  .box h3 { margin:0 0 6px; font-size:13px; color:var(--muted); font-weight:600; }
  .ans { background:#fff; }
  .ans h3 { color:var(--ink); font-size:15px; }
  .pre { white-space:pre-wrap; word-break:break-word; }
  .imgs img { max-width:100%; max-height:520px; display:block; margin:6px 0; border:1px solid var(--line); border-radius:4px; cursor:zoom-in; }
  .sr { margin:4px 0; }
  .sr small { color:var(--muted); }
  details { margin-top:6px; color:var(--muted); }
  .msg { background:#f2f1f6; border-radius:8px; padding:8px 10px; white-space:pre-wrap; word-break:break-word; }
  .cardimg { max-width:375px; width:100%; display:block; margin-top:10px; border:1px solid var(--line); border-radius:6px; cursor:zoom-in; }
  .nocard { margin-top:8px; font-size:13px; color:var(--muted); }
  .grade { margin-top:10px; display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
  .grade button { font:inherit; font-size:14px; padding:4px 10px; border-radius:6px; border:1px solid var(--line); background:#fff; cursor:pointer; color:var(--ink); }
  .grade button.on[data-g="能直接发"] { background:var(--ok); border-color:var(--ok); color:#fff; }
  .grade button.on[data-g="要小改"] { background:var(--fix); border-color:var(--fix); color:#fff; }
  .grade button.on[data-g="答错了"] { background:var(--bad); border-color:var(--bad); color:#fff; }
  .grade label { font-size:14px; margin-left:6px; }
  textarea { width:100%; margin-top:8px; font:inherit; font-size:13px; border:1px solid var(--line); border-radius:6px; padding:6px; min-height:34px; }
  #zoom { position:fixed; inset:0; background:rgba(20,20,30,.85); display:none; align-items:center; justify-content:center; z-index:9; cursor:zoom-out; }
  #zoom img { max-width:96vw; max-height:96vh; background:#fff; }
  @media (max-width: 1100px) { .cols { grid-template-columns: 1fr 1fr; } .ans { grid-column: 1 / -1; } }
  @media (max-width: 700px) { .cols { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<header>
  <h1>新测试集打分</h1>
  <span id="progress"></span>
  <div class="bar"><i id="barfill"></i></div>
  <span id="tally"></span>
  <span id="saved"></span><span id="err"></span>
</header>
<nav id="nav"></nav>
<main id="main"></main>
<div id="zoom"><img alt=""></div>
<script>
const DATA = __DATA__;
const GRADES = ["能直接发", "要小改", "答错了"];
const GCLS = {"能直接发": "g-ok", "要小改": "g-fix", "答错了": "g-bad"};
let SCORES = {};
const $ = (t, attrs = {}, kids = []) => { const e = document.createElement(t); for (const [k, v] of Object.entries(attrs)) { if (k === "text") e.textContent = v; else if (k === "cls") e.className = v; else e.setAttribute(k, v); } for (const k of kids) e.appendChild(k); return e; };
function imgs(list) { const d = $("div", {cls: "imgs"}); for (const u of list) { const i = $("img", {src: u, alt: "图", loading: "lazy"}); i.onclick = () => zoom(u); i.onerror = () => i.replaceWith($("div", {cls: "nocard", text: "（这张图 QQ 导出里没有）"})); d.appendChild(i); } return d; }
function zoom(u) { const z = document.getElementById("zoom"); z.querySelector("img").src = u; z.style.display = "flex"; }
document.getElementById("zoom").onclick = () => { document.getElementById("zoom").style.display = "none"; };
function grade(id) { return (SCORES[id] || {}).grade; }
function refresh() {
  const n = DATA.filter(q => grade(q.id)).length;
  document.getElementById("progress").textContent = `已打 ${n}/${DATA.length} 道`;
  document.getElementById("barfill").style.width = (100 * n / DATA.length) + "%";
  document.getElementById("tally").textContent = GRADES.map(g => `${g} ${DATA.filter(q => grade(q.id) === g).length}`).join("　");
  for (const a of document.querySelectorAll("nav a")) { a.className = GCLS[grade(a.dataset.id)] || ""; }
  for (const q of DATA) {
    const cur = SCORES[q.id] || {};
    for (const b of document.querySelectorAll(`[data-q="${q.id}"] button`)) b.classList.toggle("on", b.dataset.g === cur.grade);
    const cb = document.querySelector(`[data-q="${q.id}"] input`); if (cb) cb.checked = !!cur.misread;
    const t = document.querySelector(`textarea[data-q="${q.id}"]`); if (t && document.activeElement !== t) t.value = cur.note || "";
  }
}
async function save(id, patch) {
  try {
    const r = await fetch("/api/score", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(Object.assign({id}, patch))});
    if (!r.ok) throw new Error(await r.text());
    SCORES = (await r.json()).scores;
    document.getElementById("saved").textContent = "已保存 " + new Date().toLocaleTimeString();
    document.getElementById("err").textContent = "";
    refresh();
  } catch (e) { document.getElementById("err").textContent = "没保存上：" + e.message; }
}
function build() {
  const nav = document.getElementById("nav"), main = document.getElementById("main");
  for (const q of DATA) {
    nav.appendChild($("a", {href: "#" + q.id, "data-id": q.id, text: q.id.replace("test-", "")}));
    const stu = $("div", {cls: "box"}, [$("h3", {text: "学生原话和题图"}), $("div", {cls: "pre", text: q.student || "（只有图）"}), imgs(q.images)]);
    const sen = $("div", {cls: "box"}, [$("h3", {text: "学长当时的回答"})]);
    for (const r of q.senior) { sen.appendChild($("div", {cls: "sr"}, [$("small", {text: `${r.role} ${r.time}　`}), document.createTextNode(r.text || (r.images.length ? "" : "（空）"))])); if (r.images.length) sen.appendChild(imgs(r.images)); }
    if (q.followups.length) { const det = $("details", {}, [$("summary", {text: `学生后来的追问（${q.followups.length} 条）`})]); for (const r of q.followups) { det.appendChild($("div", {cls: "sr"}, [$("small", {text: r.time + "　"}), document.createTextNode(r.text)])); if (r.images.length) det.appendChild(imgs(r.images)); } sen.appendChild(det); }
    const a = q.reply;
    const ans = $("div", {cls: "box ans"}, [$("h3", {text: "机器人的回复"}), $("div", {cls: "msg", text: a.text})]);
    if (a.card) { const i = $("img", {cls: "cardimg", src: a.card, alt: "卡片", loading: "lazy"}); i.onclick = () => zoom(a.card); ans.appendChild(i); }
    else ans.appendChild($("div", {cls: "nocard", text: a.card_broken ? "（写了卡片但没渲染出来，学生只收到上面这条文字）" : "（没有卡片，只发这条文字）"}));
    const g = $("div", {cls: "grade", "data-q": q.id});
    for (const gr of GRADES) { const b = $("button", {"data-g": gr, text: gr}); b.onclick = () => save(q.id, {grade: gr}); g.appendChild(b); }
    const cb = $("input", {type: "checkbox", id: `mis-${q.id}`});
    cb.onchange = () => save(q.id, {misread: cb.checked});
    g.appendChild($("label", {for: `mis-${q.id}`}, [cb, document.createTextNode(" 看错图")]));
    ans.appendChild(g);
    const note = $("textarea", {"data-q": q.id, placeholder: "批注（可不填）：哪一步错了、哪里要改"});
    note.onchange = () => save(q.id, {note: note.value});
    ans.appendChild(note);
    main.appendChild($("section", {cls: "q", id: q.id}, [
      $("div", {cls: "qhead"}, [$("b", {text: q.id}), $("span", {cls: "tag", text: q.intent}), $("span", {cls: "tag", text: "线程 " + q.source})]),
      $("div", {cls: "cols"}, [stu, sen, ans])]));
  }
}
build();
fetch("/api/scores").then(r => r.json()).then(j => { SCORES = j.scores || {}; refresh(); }).catch(e => { document.getElementById("err").textContent = "读不到已打的分：" + e.message; refresh(); });
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
