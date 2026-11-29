"""会话 6、7、8（含会话 8 第二轮 s9）图集的本地服务：只监听 127.0.0.1，只读，只给图集页和它要用的图。

    python3 -I 群聊/回放/serve_gallery.py [端口，默认 8771]

然后在内置浏览器里开 http://127.0.0.1:8771/ （跳到最新的图集页：PAGES 里第一个存在的，会话 10 第二轮起是 图集-会话10-g2.html；
几页都能直接按路径开）。页面里有学生照片、昵称和原话，只在本机看。
只给：图集页本身（PAGES 里的几页）、data/days/resources/（题图）、群聊/题集/img/（模拟题的图）、群聊/回放/runs/*/…/render/card.png（卡片）。
别的路径一律 404，不列目录；只收 Host 是 127.0.0.1 或 localhost 的请求。没有写接口。
"""
import http.server, sys
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PAGES = ("/群聊/回放/图集-会话10-g2.html", "/群聊/回放/图集-会话9-s11.html", "/群聊/回放/图集-会话8-s9.html", "/群聊/回放/图集-会话8.html", "/群聊/回放/图集-会话7.html", "/群聊/回放/图集-会话6.html")   # 新的在前，/ 跳到第一个存在的


def latest():
    return next((p for p in PAGES if (ROOT / p.lstrip("/")).exists()), PAGES[-1])
ALLOWED_DIRS = ("/data/days/resources/", "/群聊/题集/img/")


def allowed(path):
    if ".." in path or "\\" in path:
        return False
    if path in PAGES or path.startswith(ALLOWED_DIRS):
        return True
    return path.startswith("/群聊/回放/runs/") and path.endswith("/render/card.png")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def local_only(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            self.send_error(403)
            return False
        return True

    def send_head(self):
        if not self.local_only():
            return None
        if not allowed(unquote(urlsplit(self.path).path)):
            self.send_error(404)
            return None
        return super().send_head()

    def do_GET(self):
        if urlsplit(self.path).path == "/":
            if self.local_only():
                self.send_response(302)
                self.send_header("Location", quote(latest()))
                self.end_headers()
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8771
    print(f"http://127.0.0.1:{port}{latest()}", flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
