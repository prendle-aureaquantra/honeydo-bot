"""Read the partner's 1:1 texts from Messages (read-only) and send through Messages.app."""
from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

CHAT_DB = Path.home() / "Library/Messages/chat.db"
APPLE_EPOCH = 978307200  # 2001-01-01 in unix seconds

SEND = """
on run argv
  tell application "Messages" to send (item 2 of argv) to chat id (item 1 of argv)
end run
"""


def norm(handle: str) -> str:
    h = handle.strip().lower()
    return h if "@" in h else "".join(c for c in h if c.isdigit())[-10:]


def decode_body(blob: bytes | None) -> str:
    """Plain text from the attributedBody blob that newer macOS stores instead of message.text."""
    if not blob:
        return ""
    try:
        i = blob.index(b"+", blob.index(b"NSString")) + 1
        n, i = blob[i], i + 1
        if n in (0x81, 0x82):
            size = 2 if n == 0x81 else 4
            n, i = int.from_bytes(blob[i:i + size], "little"), i + size
        return blob[i:i + n].decode("utf-8", errors="replace")
    except (ValueError, IndexError):
        return ""


class IMessage:
    source = "text"

    def __init__(self, handles: list[str], path: Path = CHAT_DB):
        self.handles, self.path = {norm(h) for h in handles}, path

    def _open(self):
        con = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    def latest(self) -> str:
        con = self._open()
        try:
            return str(con.execute("select coalesce(max(ROWID),0) from message").fetchone()[0])
        finally:
            con.close()

    def fetch(self, cursor: str) -> tuple[list[dict], str]:
        """New messages, both directions, in the 1:1 chats with the partner. Groups are never read."""
        con = self._open()
        try:
            top = con.execute("select coalesce(max(ROWID),0) from message").fetchone()[0]
            chats = {r["ROWID"]: r["guid"] for r in con.execute(
                "select ROWID, guid, chat_identifier from chat where style = 45")
                if norm(r["chat_identifier"] or "") in self.handles}
            if not chats:
                return [], str(top)
            marks = ",".join("?" * len(chats))
            rows = con.execute(
                f"""select m.ROWID, m.guid, m.text, m.attributedBody, m.date, m.is_from_me,
                           m.cache_has_attachments, j.chat_id
                    from message m join chat_message_join j on j.message_id = m.ROWID
                    where m.ROWID > ? and m.ROWID <= ? and j.chat_id in ({marks})
                      and coalesce(m.associated_message_type, 0) = 0
                    order by m.ROWID""", (int(cursor or 0), top, *chats)).fetchall()
        finally:
            con.close()
        out = []
        for r in rows:
            text = (r["text"] or decode_body(r["attributedBody"])).replace("\ufffc", "").strip()
            if not text and r["cache_has_attachments"]:
                text = "[photo or attachment]"
            if text:
                secs = r["date"] / 1e9 if r["date"] > 1e11 else r["date"]
                out.append(dict(ext_id=r["guid"], text=text, ts=secs + APPLE_EPOCH,
                                from_me=bool(r["is_from_me"]), reply_ref=chats[r["chat_id"]], subject=""))
        return out, str(top)

    def send(self, item, text: str) -> None:
        # Chat and text travel as arguments, never pasted into the script.
        p = subprocess.run(["osascript", "-e", SEND, item["reply_ref"], text],
                           capture_output=True, text=True, timeout=60)
        if p.returncode:
            raise RuntimeError(p.stderr.strip() or "Messages could not send that.")
