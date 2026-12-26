"""The approval page. Listens on this Mac only."""
from __future__ import annotations

import secrets
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from . import db

CSS = """
:root{--bg:#f6f7f4;--card:#fff;--ink:#1e2a24;--mute:#5d6b63;--line:#d9dfd9;--go:#1f6b4a;--warn:#a33b20;--soft:#e6efe9}
@media(prefers-color-scheme:dark){:root{--bg:#151b18;--card:#1e2622;--ink:#e8eee9;--mute:#9dada4;--line:#34403a;--go:#5fbf92;--warn:#f0906f;--soft:#26332c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:1060px;margin:0 auto;padding:24px 16px 64px}h1{font-size:1.5rem;margin:0}h2{font-size:1.1rem;margin:0 0 12px}
header{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between;margin-bottom:20px}
.cols{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:28px}@media(max-width:760px){.cols{grid-template-columns:minmax(0,1fr)}}
.card,.bar{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:14px}
.bar{padding:10px 14px}.err{border-color:var(--warn)}.mute{color:var(--mute);font-size:.9rem}.tag{font-weight:600}
.urgent,.sensitive,.err b{color:var(--warn)}.said{white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0 12px}
textarea,input[type=text]{width:100%;font:inherit;color:inherit;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:9px}
label{display:block;font-size:.9rem;color:var(--mute);margin-bottom:4px}
button{font:inherit;min-height:40px;padding:6px 16px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}
button.go{background:var(--go);border-color:var(--go);color:var(--card);font-weight:600}
:focus-visible{outline:3px solid var(--go);outline-offset:2px}.row{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
ul{list-style:none;padding:0;margin:0}li{border-bottom:1px solid var(--line);padding:4px 0}
li form{margin:0}li button{border:0;background:none;text-align:left;width:100%;padding:6px 0;overflow-wrap:anywhere}.done{text-decoration:line-through;color:var(--mute)}
details{margin-top:20px}summary{cursor:pointer;padding:6px 0}
"""
KIND = {"chore": "Chore", "question": "Question", "schedule": "Schedule", "urgent": "Urgent",
        "sensitive": "Personal", "fyi": "FYI"}
STATUS = {"sent": "You sent", "auto_sent": "Bot sent", "answered": "You answered yourself", "dismissed": "Dismissed",
          "noted": "No reply needed", "sending": "Sending"}


def when(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %b %-d, %-I:%M %p")


def render(eng, token: str, message: str = "", typed: tuple = (0, "")) -> str:
    c, con = eng.cfg, eng.con
    hid = f'<input type="hidden" name="token" value="{token}">'

    def form(action, inner, ident=""):
        i = f'<input type="hidden" name="id" value="{ident}">' if ident != "" else ""
        return f'<form method="post" action="/{action}">{hid}{i}{inner}</form>'

    with eng.lock:
        waiting = con.execute("""select * from items where status in ('waiting','failed')
            order by case kind when 'urgent' then 0 else 1 end, last_ts desc""").fetchall()
        tasks = con.execute("select * from tasks order by done, due='', due, id desc limit 60").fetchall()
        past = con.execute("""select * from items where status not in ('waiting','failed')
            order by coalesce(closed, created) desc limit 15""").fetchall()
        errors = con.execute("select k, v from state where k like 'error:%' and v != ''").fetchall()
        paused, last = db.get(con, "paused") == "1", db.get(con, "last_check")
        learned = con.execute("select count(*) from examples").fetchone()[0]
        auto = eng.auto_status()[1]
    name = escape(c.partner_name)
    out = [f'<header><div><h1>Honey-do</h1><div class="mute">{"Last checked " + when(float(last)) if last else "Not checked yet"}</div></div>',
           form("resume" if paused else "pause", f'<button>{"Resume" if paused else "Pause"} automatic replies</button>'), "</header>"]
    if c.demo:
        out.append(f'<div class="bar"><b>Demo.</b> Made-up messages, simple keyword rules instead of Claude, and nothing is really sent.'
                   + form("demo", f'<div class="row"><input type="text" name="text" aria-label="Text as {name}" placeholder="Text yourself as {name}, e.g. Can you fix the gate?" maxlength="500" style="flex:1 1 240px"><button>Send as {name}</button></div>') + "</div>")
    if message:
        out.append(f'<div class="bar err" role="status"><b>{escape(message)}</b></div>')
    for e in errors:
        out.append(f'<div class="bar err"><b>Problem with {escape(e["k"][6:])}:</b> {escape(e["v"])}</div>')
    out.append(f'<div class="bar mute">Automatic replies: {escape(auto)} Learned from {learned} {"reply" if learned == 1 else "replies"}.</div>')
    out.append('<div class="cols"><section><h2>Needs you</h2>')
    for i in waiting:
        note = f'<p class="urgent">{escape(i["note"])}</p>' if i["note"] else ""
        hint = "Your reply" if not i["draft"] else "Suggested reply"
        out.append(f'<article class="card"><div class="mute"><span class="tag {i["kind"]}">{KIND[i["kind"]]}</span> by {i["source"]}, {when(i["last_ts"])}</div>'
                   f'<div class="said">{escape(i["incoming"])}</div><div class="mute">{escape(i["reason"])}</div>{note}'
                   + form("approve", f'<label for="r{i["id"]}" style="margin-top:10px">{hint}</label><textarea id="r{i["id"]}" name="text" rows="3">{escape(typed[1] if typed[0] == i["id"] else i["final"] or i["draft"])}</textarea>'
                          '<div class="row"><button class="go">Send</button><button formaction="/dismiss">Dismiss</button></div>', i["id"]) + "</article>")
    if not waiting:
        out.append(f'<div class="card mute">Nothing from {name} is waiting for you.</div>')
    out.append('</section><section><h2>To-do list</h2><div class="card"><ul>')
    for t in tasks:
        due = f' <span class="mute">due {escape(t["due"])}</span>' if t["due"] else ""
        out.append("<li>" + form("toggle", f'<button aria-pressed="{"true" if t["done"] else "false"}">{"☑" if t["done"] else "☐"} <span class="{"done" if t["done"] else ""}">{escape(t["title"])}</span>{due}</button>', t["id"]) + "</li>")
    out.append("</ul>" + form("task", '<div class="row"><input type="text" name="text" aria-label="New to-do" placeholder="Add a to-do" maxlength="140" style="flex:1 1 140px"><button>Add</button></div>') + "</div></section></div>")
    out.append("<details><summary>Recently closed</summary>")
    for i in past:
        final = f': {escape(i["final"])}' if i["final"] else ""
        out.append(f'<div class="card"><div class="said">{escape(i["incoming"])}</div><div class="mute">{STATUS[i["status"]]}{final}</div></div>')
    out.append("</details>")
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Honey-do</title><style>{CSS}</style></head><body><main>{''.join(out)}</main></body></html>")


def make_server(eng, demo_say=None) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24)
    hosts = {"localhost", "127.0.0.1", *(h.lower() for h in eng.cfg.allowed_hosts)}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # request logs would only add noise
            pass

        def _host_ok(self) -> bool:  # blocks other sites that point their name at this Mac
            return (self.headers.get("Host") or "").rsplit(":", 1)[0].lower() in hosts

        def _page(self, code: int, html: str):
            data = html.encode()
            self.send_response(code)
            for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(data)),
                         "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                                    "frame-ancestors 'none'; base-uri 'none'"}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._host_ok():
                return self._page(403, "Host not allowed. See allowed_hosts in config.toml.")
            if self.path != "/":
                return self._page(404, "Not found")
            self._page(200, render(eng, token))

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if not self._host_ok() or not 0 <= size <= 50_000:
                return self._page(403, "Not allowed")
            f = {k: v[0] for k, v in parse_qs(self.rfile.read(size).decode("utf-8", "replace")).items()}
            if not secrets.compare_digest(f.get("token", "").encode(), token.encode()):
                return self._page(403, 'This page is out of date. <a href="/">Reload it</a>.')
            ident = int(f["id"]) if f.get("id", "").isdigit() else 0
            text, error = f.get("text", "").replace("\r\n", "\n"), ""
            if self.path == "/approve":
                error = eng.approve(ident, text)
            elif self.path == "/dismiss":
                eng.dismiss(ident)
            elif self.path == "/toggle":
                eng.toggle(ident)
            elif self.path == "/task":
                eng.add_task(text)
            elif self.path in ("/pause", "/resume"):
                eng.pause(self.path == "/pause")
            elif self.path == "/demo" and demo_say and text.strip():
                demo_say(text.strip())
            else:
                return self._page(404, "Not found")
            if error:
                return self._page(200, render(eng, token, error, (ident, text)))
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()

    return ThreadingHTTPServer(("127.0.0.1", eng.cfg.port), Handler)
