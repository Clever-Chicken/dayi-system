"""把测试集两个模型的回放打乱成 A、B，生成打分页。

    python3 -I 群聊/回放/make_blind.py --labels test-sonnet,test-opus [--seed 20261127]

- 每道题用固定种子决定哪份是 A、哪份是 B，对应关系只写进 盲测/对应.json，页面里没有模型名、用时和 token。
- 卡片 PNG 拷成 盲测/img/<id>-A.png、<id>-B.png（文件名不带模型），页面只引用这些；盲测/img/ 不进 git，重跑本脚本可重建。
- 学生看到的是什么，页面就放什么：第 1 条是 render_reply 拆出来的 text.txt；卡片出成了才放卡片。
- 输出 打分.html（数据内嵌），由 serve.py 在 127.0.0.1 上打开；分数由页面 POST 给 serve.py，写进 打分.json。
"""
import argparse, html, json, random, shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BLIND = HERE / "盲测"


def side(label, qid):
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
    ap.add_argument("--labels", default="test-sonnet,test-opus")
    ap.add_argument("--seed", type=int, default=20261127)
    a = ap.parse_args()
    labels = a.labels.split(",")
    assert len(labels) == 2
    qs = [json.loads(l) for l in open(ROOT / "群聊/题集/test.jsonl", encoding="utf-8")]
    rng = random.Random(a.seed)
    img = BLIND / "img"
    if img.exists():
        shutil.rmtree(img)
    img.mkdir(parents=True)
    mapping, items = {}, []
    for q in qs:
        order = labels[:] if rng.random() < 0.5 else labels[::-1]
        mapping[q["id"]] = {"A": order[0], "B": order[1]}
        ab = {}
        for name, lab in zip("AB", order):
            s = side(lab, q["id"])
            url = None
            if s["card"]:
                shutil.copyfile(s["card"], img / f"{q['id']}-{name}.png")
                url = f"/群聊/回放/盲测/img/{q['id']}-{name}.png"
            ab[name] = {"text": s["text"], "card": url, "card_broken": s["card_broken"]}
        items.append({"id": q["id"], "intent": q["intent"], "source": q.get("thread_id"),
                      "student": q["student_text"], "images": ["/" + p for p in q["images"]],
                      "senior": [{"role": r["role"], "time": r["time"][5:16], "text": r["text"], "images": ["/" + p for p in r["images"]]}
                                 for r in q["senior_reply"]],
                      "followups": [{"time": r["time"][5:16], "text": r["text"], "images": ["/" + p for p in r["images"]]} for r in q.get("followups") or []],
                      "A": ab["A"], "B": ab["B"]})
    (BLIND / "对应.json").write_text(json.dumps({"seed": a.seed, "labels": labels, "map": mapping}, ensure_ascii=False, indent=1), encoding="utf-8")
    page = TEMPLATE.replace("__DATA__", json.dumps(items, ensure_ascii=False).replace("</", "<\\/"))
    (HERE / "打分.html").write_text(page, encoding="utf-8")
    print("打分.html", len(items), "道；对应关系在 盲测/对应.json")


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>群聊盲测打分</title>
<style>
  :root { --ink:#2f2e44; --muted:#6b6a80; --line:#dcd8e6; --bg:#f7f6fa; --card:#ffffff; --accent:#5a6f99;
          --ok:#2e7d4f; --fix:#b7791f; --bad:#c0392b; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--ink); font: 15px/1.6 -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; }
  header { position:sticky; top:0; z-index:5; background:#fff; border-bottom:1px solid var(--line); padding:10px 16px; display:flex; gap:16px; align-items:center; flex-wrap:wrap; }
  header h1 { font-size:17px; margin:0; }
  #progress { color:var(--muted); }
  #saved { color:var(--ok); font-size:13px; }
  #err { color:var(--bad); font-size:13px; }
  .bar { flex:1; min-width:120px; height:6px; background:var(--line); border-radius:3px; overflow:hidden; }
  .bar i { display:block; height:100%; background:var(--accent); width:0; }
  nav { padding:8px 16px; display:flex; flex-wrap:wrap; gap:4px; }
  nav a { font-size:12px; padding:2px 6px; border-radius:4px; background:#fff; border:1px solid var(--line); color:var(--ink); text-decoration:none; }
  nav a.done { background:#e5efe8; border-color:#b9d6c3; }
  main { max-width:1500px; margin:0 auto; padding:0 16px 80px; }
  section.q { background:var(--card); border:1px solid var(--line); border-radius:10px; margin:18px 0; padding:14px 16px; }
  .qhead { display:flex; gap:10px; align-items:baseline; flex-wrap:wrap; margin-bottom:8px; }
  .qhead b { font-size:16px; }
  .tag { font-size:12px; color:var(--muted); border:1px solid var(--line); border-radius:4px; padding:0 6px; }
  .ctx { display:grid; grid-template-columns: 1fr 1fr; gap:14px; }
  .box { border:1px solid var(--line); border-radius:8px; padding:10px 12px; background:#fcfbfe; min-width:0; }
  .box h3 { margin:0 0 6px; font-size:13px; color:var(--muted); font-weight:600; }
  .pre { white-space:pre-wrap; word-break:break-word; }
  .imgs img { max-width:100%; max-height:520px; display:block; margin:6px 0; border:1px solid var(--line); border-radius:4px; cursor:zoom-in; }
  .sr { margin:4px 0; }
  .sr small { color:var(--muted); }
  details { margin-top:6px; color:var(--muted); }
  .ab { display:grid; grid-template-columns: 1fr 1fr; gap:14px; margin-top:14px; }
  .ans { border:1px solid var(--line); border-radius:8px; padding:10px 12px; min-width:0; }
  .ans h3 { margin:0 0 6px; font-size:15px; }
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
  @media (max-width: 900px) { .ctx, .ab { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<header>
  <h1>群聊盲测打分</h1>
  <span id="progress"></span>
  <div class="bar"><i id="barfill"></i></div>
  <span id="saved"></span><span id="err"></span>
</header>
<nav id="nav"></nav>
<main id="main"></main>
<div id="zoom"><img alt=""></div>
<script>
const DATA = __DATA__;
const GRADES = ["能直接发", "要小改", "答错了"];
let SCORES = {};
const $ = (t, attrs = {}, kids = []) => { const e = document.createElement(t); for (const [k, v] of Object.entries(attrs)) { if (k === "text") e.textContent = v; else if (k === "cls") e.className = v; else e.setAttribute(k, v); } for (const k of kids) e.appendChild(k); return e; };
function imgs(list) { const d = $("div", {cls: "imgs"}); for (const u of list) { const i = $("img", {src: u, alt: "图", loading: "lazy"}); i.onclick = () => zoom(u); i.onerror = () => i.replaceWith($("div", {cls: "nocard", text: "（这张图 QQ 导出里没有）"})); d.appendChild(i); } return d; }
function zoom(u) { const z = document.getElementById("zoom"); z.querySelector("img").src = u; z.style.display = "flex"; }
document.getElementById("zoom").onclick = () => { document.getElementById("zoom").style.display = "none"; };
function done(id) { const s = SCORES[id]; return s && s.A && s.A.grade && s.B && s.B.grade; }
function refresh() {
  const n = DATA.filter(q => done(q.id)).length;
  document.getElementById("progress").textContent = `已打 ${n}/${DATA.length} 道（A、B 都选了档才算）`;
  document.getElementById("barfill").style.width = (100 * n / DATA.length) + "%";
  for (const a of document.querySelectorAll("nav a")) a.classList.toggle("done", !!done(a.dataset.id));
  for (const q of DATA) for (const s of ["A", "B"]) {
    const cur = ((SCORES[q.id] || {})[s] || {});
    for (const b of document.querySelectorAll(`[data-q="${q.id}"][data-s="${s}"] button`)) b.classList.toggle("on", b.dataset.g === cur.grade);
    const cb = document.querySelector(`[data-q="${q.id}"][data-s="${s}"] input`); if (cb) cb.checked = !!cur.misread;
  }
  for (const q of DATA) { const t = document.querySelector(`textarea[data-q="${q.id}"]`); if (t && document.activeElement !== t) t.value = (SCORES[q.id] || {}).note || ""; }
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
function answer(q, s) {
  const a = q[s];
  const box = $("div", {cls: "ans"}, [$("h3", {text: "回答 " + s}), $("div", {cls: "msg", text: a.text})]);
  if (a.card) { const i = $("img", {cls: "cardimg", src: a.card, alt: "卡片 " + s, loading: "lazy"}); i.onclick = () => zoom(a.card); box.appendChild(i); }
  else box.appendChild($("div", {cls: "nocard", text: a.card_broken ? "（写了卡片但没渲染出来，学生只收到上面这条文字）" : "（没有卡片）"}));
  const g = $("div", {cls: "grade", "data-q": q.id, "data-s": s});
  for (const gr of GRADES) { const b = $("button", {"data-g": gr, text: gr}); b.onclick = () => save(q.id, {side: s, grade: gr}); g.appendChild(b); }
  const cb = $("input", {type: "checkbox", id: `mis-${q.id}-${s}`});
  cb.onchange = () => save(q.id, {side: s, misread: cb.checked});
  g.appendChild($("label", {for: `mis-${q.id}-${s}`}, [cb, document.createTextNode(" 看错图")]));
  box.appendChild(g);
  return box;
}
function build() {
  const nav = document.getElementById("nav"), main = document.getElementById("main");
  for (const q of DATA) {
    nav.appendChild($("a", {href: "#" + q.id, "data-id": q.id, text: q.id.replace("test-", "")}));
    const stu = $("div", {cls: "box"}, [$("h3", {text: "学生原话和题图"}), $("div", {cls: "pre", text: q.student || "（只有图）"}), imgs(q.images)]);
    const sen = $("div", {cls: "box"}, [$("h3", {text: "学长当时的回答"})]);
    for (const r of q.senior) { const d = $("div", {cls: "sr"}, [$("small", {text: `${r.role} ${r.time}　`}), document.createTextNode(r.text || (r.images.length ? "" : "（空）"))]); sen.appendChild(d); if (r.images.length) sen.appendChild(imgs(r.images)); }
    if (q.followups.length) { const det = $("details", {}, [$("summary", {text: `学生后来的追问（${q.followups.length} 条）`})]); for (const r of q.followups) { det.appendChild($("div", {cls: "sr"}, [$("small", {text: r.time + "　"}), document.createTextNode(r.text)])); if (r.images.length) det.appendChild(imgs(r.images)); } sen.appendChild(det); }
    const note = $("textarea", {"data-q": q.id, placeholder: "备注（可不填）：比如哪份哪一步错了"});
    note.onchange = () => save(q.id, {note: note.value});
    const sec = $("section", {cls: "q", id: q.id}, [
      $("div", {cls: "qhead"}, [$("b", {text: q.id}), $("span", {cls: "tag", text: q.intent}), $("span", {cls: "tag", text: "线程 " + q.source})]),
      $("div", {cls: "ctx"}, [stu, sen]),
      $("div", {cls: "ab"}, [answer(q, "A"), answer(q, "B")]),
      note]);
    main.appendChild(sec);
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
