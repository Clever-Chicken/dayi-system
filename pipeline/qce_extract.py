"""Extract messages from a QQChatExporter 'qce-modern-html-chunked' HTML export.

Usage: python3 -I qce_extract.py EXPORT.html [OUT.jsonl]
Messages live in <script>window.__QCE_CHUNK__({id:"c000001",messages:[ {...}, ... ]})</script>
blocks; each element is a JSON object with keys
id, ts (epoch ms), date (exporter-machine local date), uid, name, nameLower, text, textTruncated, html.
The manifest (window.__QCE_MANIFEST__({...})) holds chat info and a senders[] list (uid, displayName,
aliases, count, avatar with nk=<QQ uin>).
"""
import html as H
import json
import re
import sys
from datetime import datetime, timedelta, timezone

BJ = timezone(timedelta(hours=8))


def load(path):
    s = open(path, encoding="utf-8").read()
    dec = json.JSONDecoder()
    m = re.search(r"window\.__QCE_MANIFEST__\(", s)
    manifest, _ = dec.raw_decode(s, m.end())
    msgs = []
    for m in re.finditer(r'window\.__QCE_CHUNK__\(\{id:"(c\d+)",messages:', s):
        arr, _ = dec.raw_decode(s, m.end())
        msgs.extend(arr)
    return manifest, msgs


def strip(h):
    h = re.sub(r"<svg.*?</svg>", "", h, flags=re.S)
    h = re.sub(r"<img[^>]*alt=\"(/[^\"]*)\"[^>]*>", r"\1", h)  # QQ faces -> /name
    h = re.sub(r"<br\s*/?>", "\n", h)
    h = re.sub(r"<[^>]+>", "", h)
    return H.unescape(h).strip()


def parse(x, uin_by_uid):
    h = x["html"]
    ts = x["ts"] / 1000
    rec = {
        "id": x["id"],
        "ts": x["ts"],
        "time_bj": datetime.fromtimestamp(ts, BJ).strftime("%Y-%m-%d %H:%M:%S"),
        "date_export": x["date"],  # exporter machine local date (here America/Los_Angeles)
        "uid": x["uid"],
        "name": x["name"],
        "text": x["text"],
    }
    m = re.search(r'<span class="time">([^<]+)</span>', h)
    rec["time_display"] = m.group(1) if m else None
    m = re.search(r'nk=(\d+)', h)
    rec["uin"] = m.group(1) if m else uin_by_uid.get(x["uid"])
    if "system-message-container" in h:
        rec["kind"] = "recall" if "recalled-message" in h else "system"
        m = re.search(r'<div class="system-message-time">([^<]+)</div>', h)
        rec["time_display"] = m.group(1) if m else None
    else:
        rec["kind"] = "self" if 'class="message self"' in h else "msg"
    # reply / quote
    m = re.search(r'<div class="reply-content" data-reply-to="([^"]*)".*?<strong>(.*?)</strong>\s*'
                  r'<span class="reply-content-time">([^<]*)</span>\s*</div>\s*'
                  r'<div class="reply-content-text">(.*?)</div>\s*</div>', h, re.S)
    body = h
    if m:
        thumbs = re.findall(r'src="(resources/[^"]+)"[^>]*class="reply-content-thumb"', m.group(4))
        rec["reply"] = {"to": m.group(1), "name": H.unescape(m.group(2)), "time_utc": m.group(3),
                        "text": strip(m.group(4)), "images": thumbs}
        body = h[:m.start()] + h[m.end():]
    # NOTE: x["text"] is a lowercased search-index string; rebuild real-case text from html.
    if rec["kind"] in ("recall", "system"):
        m = re.search(r'<div class="system-message">(.*?)</div>\s*<div class="system-message-time">', h, re.S)
        rec["text"] = strip(m.group(1)) if m else x["text"]
    else:
        m = re.search(r'<div class="content[^"]*">', body)
        seg = body[m.end():] if m else body
        seg = re.sub(r'<div class="image-content">.*?</div>', '[图片]', seg, flags=re.S)
        seg = re.sub(r'<span class="sticker-wrap">.*?</span>', '[表情]', seg, flags=re.S)
        seg = re.sub(r'<a href="[^"]+" class="message-file.*?<span class="fname">(.*?)</span>.*?</a>',
                     r'[文件:\1]', seg, flags=re.S)
        rec["text"] = strip(seg)
    rec["text_index"] = x["text"]
    rec["images"] = re.findall(r'<div class="image-content"><img src="([^"]+)"', body)
    rec["stickers"] = re.findall(r'<span class="sticker-wrap"><img src="([^"]+)"', body)
    rec["files"] = [{"path": p, "name": H.unescape(n), "size": z} for p, n, z in re.findall(
        r'<a href="([^"]+)" class="message-file[^"]*".*?<span class="fname">(.*?)</span><span class="fsize">(.*?)</span>',
        body, re.S)]
    rec["voice"] = "voice-bubble" in body
    rec["video"] = bool(re.search(r'<video|video-content', body))
    rec["at"] = [H.unescape(a) for a in re.findall(r'<span class="at-mention">(.*?)</span>', body)]
    if "forward-card" in body:
        lines = re.split(r'<div class="forward-card-line">', body)[1:]
        rec["forward"] = [{"sender": strip(re.search(r'forward-card-sender">(.*?)</span>', l).group(1)) if 'forward-card-sender' in l else None,
                           "images": re.findall(r'src="(resources/[^"]+)"', l),
                           "text": strip(re.sub(r'<span class="forward-card-sender">.*?</span>', '', l))} for l in lines]
    if "json-card" in body:
        t = re.search(r'json-title">(.*?)</div>', body, re.S)
        u = re.search(r'json-url">(.*?)</a>', body, re.S)
        rec["card"] = {"title": strip(t.group(1)) if t else None, "url": strip(u.group(1)) if u else None}
    return rec


def main():
    path = sys.argv[1]
    manifest, raw = load(path)
    uin_by_uid = {}
    for snd in manifest.get("senders", []):
        m = re.search(r"nk=(\d+)", snd.get("avatar") or "")
        if m:
            uin_by_uid[snd["uid"]] = m.group(1)
    recs = [parse(x, uin_by_uid) for x in raw]
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return manifest, recs


if __name__ == "__main__":
    main()
