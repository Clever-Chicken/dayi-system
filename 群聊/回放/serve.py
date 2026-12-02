"""打分页的本地服务：只监听 127.0.0.1。两种页：

    python3 -I 群聊/回放/serve.py [端口，默认 8772]               第一轮盲测（A、B 两份），分数写 打分.json
    python3 -I 群聊/回放/serve.py [端口，默认 8776] --single      新测试集单模型打分（会话 9，make_score.py 出的页），分数写 打分-新测试集.json
    python3 -I 群聊/回放/serve.py 8778 --single --tag gpt        第二次验收（会话 10，make_score.py --tag gpt 出的页），分数写 打分-新测试集-gpt.json
    python3 -I 群聊/回放/serve.py 8782 --single --tag accept     换版验收（make_score.py --set accept --tag accept 出的页），分数写 打分-新测试集-accept.json

然后在内置浏览器里开打印出来的地址（页面里有学生照片和昵称，只在本机看）。
--single 时：只给 打分-新测试集.html、新测试集/img/、data/days/resources/；题号取 make_score.py 写的 新测试集[-tag]/来源.json 的 ids；
POST /api/score 改一道题：{"id", "grade": 三档之一} 或 {"id", "misread": true/false} 或 {"id", "note"}，不分 A、B。
盲测那一页的题号改从 盲测/对应.json 读（会话 9 起 test.jsonl 换成了新测试集，旧题并进了训练集）。
- 只给这几处的文件：打分页本身、盲测/img/（按 A、B 命名的卡片）、data/days/resources/（题图和学长发的图）。
  对应表 盲测/对应.json、runs/ 下带模型名的目录都不给，别的路径一律 404，也不列目录。
- GET /api/scores 读已打的分；POST /api/score 改一道题：{"id", "side": "A"|"B", "grade": 三档之一, "misread": true/false} 或 {"id", "note"}。
  只收本机来的请求（Host 必须是 127.0.0.1 或 localhost），每次写完整个文件（先写临时文件再改名），可以随时关掉再接着打。
"""
import http.server, json, os, sys, threading, time
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SINGLE = "--single" in sys.argv[1:]
TAG = sys.argv[sys.argv.index("--tag") + 1] if "--tag" in sys.argv[1:-1] else None
if TAG and (not SINGLE or not TAG.replace("-", "").isalnum()):
    raise SystemExit("--tag 只配 --single 用，只能是字母数字")
if SINGLE:
    sys.path.insert(0, str(HERE))
    from make_score import paths   # noqa: E402
    P = paths(TAG)
    SCORES = P["scores"]
    ALLOWED_FILES = ("/" + P["page"].relative_to(ROOT).as_posix(),)
    ALLOWED_DIRS = (P["url_dir"], "/data/days/resources/")
    TEST_IDS = set(json.loads((P["out_dir"] / "来源.json").read_text(encoding="utf-8"))["ids"])
    NOTE = (f"单模型打分，serve.py --single{' --tag ' + TAG if TAG else ''} 写的。"
            f"回复出自哪一轮（label、模型、提示词）见 {P['out_dir'].name}/来源.json。")
else:
    SCORES = HERE / "打分.json"
    ALLOWED_FILES = ("/群聊/回放/打分.html",)
    ALLOWED_DIRS = ("/群聊/回放/盲测/img/", "/data/days/resources/")
    TEST_IDS = set(json.loads((HERE / "盲测/对应.json").read_text(encoding="utf-8"))["map"])
    NOTE = "盲测打分，serve.py 写的。A、B 对应哪个模型见 盲测/对应.json。"
GRADES = ("能直接发", "要小改", "答错了")
LOCK = threading.Lock()

def bj(fmt):
    """北京时间（这台 Mac 的时区不是北京）。"""
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone(timedelta(hours=8))).strftime(fmt)



def read_scores():
    if SCORES.exists():
        return json.loads(SCORES.read_text(encoding="utf-8"))
    return {"说明": NOTE, "scores": {}}


def write_scores(data):
    tmp = SCORES.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, SCORES)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def local_only(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            self.send_error(403)
            return False
        return True

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_head(self):
        if not self.local_only():
            return None
        path = unquote(urlsplit(self.path).path)
        if ".." in path or not (path in ALLOWED_FILES or path.startswith(ALLOWED_DIRS)):
            self.send_error(404)
            return None
        return super().send_head()

    def do_GET(self):
        if urlsplit(self.path).path == "/":
            # 预览按钮和直接敲端口打开的是根地址，跳到打分页
            if self.local_only():
                self.send_response(302)
                self.send_header("Location", quote(ALLOWED_FILES[0]))
                self.end_headers()
            return
        if urlsplit(self.path).path == "/api/scores":
            if self.local_only():
                with LOCK:
                    self.send_json(read_scores())
            return
        super().do_GET()

    def do_POST(self):
        if not self.local_only():
            return
        if urlsplit(self.path).path != "/api/score":
            self.send_error(404)
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10000:
                raise ValueError("太长")
            req = json.loads(self.rfile.read(n))
            qid = req.get("id")
            if qid not in TEST_IDS:
                raise ValueError("没有这道题")
            with LOCK:
                data = read_scores()
                rec = data["scores"].setdefault(qid, {})
                if "note" in req:
                    rec["note"] = str(req["note"])[:1000]
                if SINGLE:
                    if "grade" in req:
                        if req["grade"] not in GRADES:
                            raise ValueError("档不对")
                        rec["grade"] = req["grade"]
                    if "misread" in req:
                        rec["misread"] = bool(req["misread"])
                elif "side" in req:
                    s = req["side"]
                    if s not in ("A", "B"):
                        raise ValueError("side 只能是 A 或 B")
                    sd = rec.setdefault(s, {})
                    if "grade" in req:
                        if req["grade"] not in GRADES:
                            raise ValueError("档不对")
                        sd["grade"] = req["grade"]
                    if "misread" in req:
                        sd["misread"] = bool(req["misread"])
                rec["updated"] = bj("%Y-%m-%d %H:%M:%S")
                write_scores(data)
                self.send_json(data)
        except Exception as exc:   # noqa: BLE001
            self.send_json({"error": str(exc)}, 400)

    def list_directory(self, path):
        self.send_error(404)
        return None

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    args = [x for x in sys.argv[1:] if x not in ("--single", "--tag", TAG)]
    port = int(args[0]) if args else (8776 if SINGLE else 8772)
    print(f"http://127.0.0.1:{port}{ALLOWED_FILES[0]}", flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
