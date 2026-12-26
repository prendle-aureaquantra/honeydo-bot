"""The loop: read, group, sort, draft, and (only with permission) acknowledge."""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime

from . import db
from .brain import BrainError
from .config import Config

MAX_ATTEMPTS = 3
EXAMPLES = 12
# Second check, independent of the model: any of these keeps a message out of automatic replies.
HANDS_OFF = re.compile(
    r"\b(urgent|emergency|asap|right now|hospital|doctor|er|911|hurt|sick|fever|allerg\w*|medicine|meds|"
    r"pick ?up|drop ?off|school|daycare|kids?|baby|locked out|stranded|accident|police|"
    r"leak\w*|flood\w*|smoke|smell|gas|fire|again|myself|for once|tired|"
    r"money|pay|paid|bill|bank|rent|budget|buy|\$|sorry|upset|angry|mad|sad|love|promise|talk|why|never|always)\b|\$",
    re.I)

# The checks above only know English, so anything else waits for you too.
PLAIN_REQUEST = re.compile(r"\b(can|could|would|will) you\b|\bplease\b", re.I)


def looks_routine(text: str) -> bool:
    return bool(PLAIN_REQUEST.search(text)) and not HANDS_OFF.search(text)


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z']{3,}", text.lower()))


class Engine:
    def __init__(self, cfg: Config, con, sources: list, brain, now=time.time):
        self.cfg, self.con, self.brain, self.now = cfg, con, brain, now
        self.sources = {s.source: s for s in sources}
        self.lock = threading.RLock()
        # A crash mid-send leaves the outcome unknown, so never resend by itself.
        con.execute("update items set status='failed', note=? where status='sending'",
                    ("The bot stopped while sending this. Check whether it went out before sending again.",))

    # ---- reading

    def ingest(self) -> None:
        for name, src in self.sources.items():
            try:
                cursor = db.get(self.con, f"cursor:{name}")
                if not cursor:  # first run: start from now, never dig through old messages
                    cursor = src.latest()
                    with self.lock:
                        db.put(self.con, f"cursor:{name}", cursor)
                        db.put(self.con, f"since:{name}", self.now())
                    continue
                messages, cursor = src.fetch(cursor)
                since = float(db.get(self.con, f"since:{name}", "0"))
                with self.lock:
                    for m in messages:
                        if m["ts"] < since - 60:  # old history arriving late through sync
                            continue
                        new = self.con.execute(
                            """insert or ignore into messages(source, ext_id, text, ts, from_me, reply_ref, subject)
                               values(?,?,?,?,?,?,?)""",
                            (name, m["ext_id"], m["text"], m["ts"], int(m["from_me"]), m["reply_ref"], m["subject"]))
                        if new.rowcount and m["from_me"]:
                            self._own_reply(name, m)
                    db.put(self.con, f"cursor:{name}", cursor)
                    db.put(self.con, f"error:{name}", "")
            except Exception as e:  # one broken source must not stop the other; shown on the page
                with self.lock:
                    db.put(self.con, f"error:{name}", f"{type(e).__name__}: {e}"[:300])

    def _is_bots(self, source: str, text: str) -> bool:
        return self.con.execute(
            """select 1 from items where source=? and trim(final)=? and closed > ?
               and status in ('sent','auto_sent','failed') limit 1""",
            (source, text.strip(), self.now() - 86400)).fetchone() is not None or self.con.execute(
            "select 1 from items where source=? and trim(final)=? and status='sending'",
            (source, text.strip())).fetchone() is not None

    def _own_reply(self, source: str, m: dict) -> None:
        """You answered by yourself: close the newest waiting item and learn from what you wrote."""
        if self._is_bots(source, m["text"]):
            return
        item = self.con.execute(
            """select * from items where source=? and reply_ref=? and status='waiting' and last_ts <= ?
               order by last_ts desc limit 1""", (source, m["reply_ref"], m["ts"])).fetchone()
        if item:
            self._close(item, "answered", m["text"])
            self._learn(item, m["text"])

    # ---- thinking

    def _groups(self) -> list[list]:
        """Texts in one burst become one item; each email stands alone."""
        rows = self.con.execute(
            "select * from messages where from_me=0 and item_id is null order by ts, id").fetchall()
        groups: dict = {}
        for r in rows:
            groups.setdefault((r["source"], r["reply_ref"] if r["source"] == "text" else r["id"]), []).append(r)
        return [g for g in groups.values() if self.now() - g[-1]["ts"] >= self.cfg.settle_seconds]

    def _examples(self, incoming: str) -> list:
        rows = self.con.execute("select * from examples order by id desc limit 300").fetchall()
        w = words(incoming)
        ranked = sorted(rows, key=lambda r: (-len(w & words(r["incoming"])), -r["id"]))[:EXAMPLES]
        return sorted(ranked, key=lambda r: r["id"])

    def process(self) -> None:
        with self.lock:
            groups = self._groups()
        for g in groups:
            incoming = "\n".join(r["text"] for r in g)
            with self.lock:
                examples = self._examples(incoming)
            note = ""
            try:
                got = self.brain.think(incoming, examples)
                with self.lock:
                    db.put(self.con, "error:claude", "")
            except BrainError as e:
                with self.lock:
                    db.put(self.con, "error:claude", str(e)[:300])
                    self.con.executemany("update messages set attempts=attempts+1 where id=?", [(r["id"],) for r in g])
                if g[0]["attempts"] + 1 < MAX_ATTEMPTS:
                    continue
                got = {"kind": "question", "reason": "", "tasks": [], "reply": ""}
                note = "Claude could not read this one, so it has no draft."
            item = self._add(g, incoming, got, note)
            if self._may_auto(item, got):
                self._auto(item, got["tasks"][0]["title"])

    def _add(self, g: list, incoming: str, got: dict, note: str):
        last, now = g[-1], self.now()
        status = "waiting" if got["reply"] or got["kind"] != "fyi" else "noted"
        with self.lock:
            self.con.execute("begin immediate")
            try:
                item_id = self.con.execute(
                    """insert into items(source, incoming, last_ts, reply_ref, subject, kind, reason, draft, note,
                       status, created) values(?,?,?,?,?,?,?,?,?,?,?)""",
                    (last["source"], incoming, last["ts"], last["reply_ref"], last["subject"], got["kind"],
                     got["reason"], got["reply"], note, status, now)).lastrowid
                self.con.executemany("update messages set item_id=? where id=?", [(item_id, r["id"]) for r in g])
                self.con.executemany("insert into tasks(item_id, title, due, created) values(?,?,?,?)",
                                     [(item_id, t["title"], t["due"], now) for t in got["tasks"]])
                self.con.execute("commit")
            except BaseException:
                self.con.execute("rollback")
                raise
            # Did you already answer while the bot was still waiting or thinking?
            mine = self.con.execute(
                """select * from messages where source=? and reply_ref=? and from_me=1 and ts >= ? order by ts limit 1""",
                (last["source"], last["reply_ref"], last["ts"])).fetchone()
            if mine and last["source"] == "text":
                self._own_reply(last["source"], dict(mine))
            return self.item(item_id)

    # ---- automatic acknowledgements

    def auto_status(self) -> tuple[bool, str]:
        c = self.cfg
        if db.get(self.con, "paused") == "1":
            return False, "Paused. Nothing goes out by itself."
        if not c.auto:
            return False, "Off. Every reply waits for you."
        if not c.partner_agreed:
            return False, f"Off until {c.partner_name} has agreed (partner_agreed in config.toml)."
        last = self.con.execute(
            """select status from items where kind='chore' and status in ('sent','answered','dismissed')
               order by closed desc limit ?""", (c.min_reviewed,)).fetchall()
        good = next((i for i, r in enumerate(last) if r["status"] == "dismissed"), len(last))
        if good < c.min_reviewed:
            return False, f"Still learning: {good} of {c.min_reviewed} chores in a row reviewed without a dismissal."
        return True, "On for plain chores only."

    def _may_auto(self, item, got: dict) -> bool:
        with self.lock:
            if not self.auto_status()[0]:
                return False
            midnight = datetime.fromtimestamp(self.now()).replace(hour=0, minute=0, second=0).timestamp()
            used = self.con.execute(
                "select count(*) from items where final like '%(automatic reply from the honey-do bot)' and closed >= ?",
                (midnight,)).fetchone()[0]
        hour = datetime.fromtimestamp(self.now()).hour
        return (item["source"] == "text" and item["status"] == "waiting" and got["kind"] == "chore"
                and len(got["tasks"]) == 1 and looks_routine(item["incoming"])
                and used < self.cfg.max_per_day and self.cfg.start_hour <= hour < self.cfg.end_hour)

    def _auto(self, item, title: str) -> None:
        self.ingest()  # last look: skip if you just answered or your partner wrote more
        with self.lock:
            newer = self.con.execute("select 1 from messages where source=? and reply_ref=? and item_id is null "
                                     "and from_me=0", (item["source"], item["reply_ref"])).fetchone()
            if newer or not self.auto_status()[0]:
                return
        self._send(item["id"], f"Got it, added to the list: {title}. (automatic reply from the honey-do bot)", "auto_sent")

    # ---- actions

    def item(self, item_id: int):
        return self.con.execute("select * from items where id=?", (item_id,)).fetchone()

    def _close(self, item, status: str, final: str = "") -> None:
        self.con.execute("update items set status=?, final=?, closed=? where id=?",
                         (status, final, self.now(), item["id"]))

    def _learn(self, item, final: str) -> None:
        self.con.execute("insert into examples(incoming, draft, final, created) values(?,?,?,?)",
                         (item["incoming"], item["draft"], final, self.now()))

    def _send(self, item_id: int, text: str, done: str) -> str:
        """Returns an error message, or ''. The status change claims the item, so it can't be sent twice."""
        with self.lock:
            claimed = self.con.execute(
                "update items set status='sending', final=?, closed=? where id=? and status in ('waiting','failed')",
                (text, self.now(), item_id)).rowcount
            item = self.item(item_id)
        if not claimed:
            return "That one is already closed."
        try:
            self.sources[item["source"]].send(item, text)
        except Exception as e:
            with self.lock:
                self.con.execute("update items set status='failed', note=? where id=?",
                                 (f"Sending failed: {e}"[:250] + " Check that it did not go out before trying again.",
                                  item_id))
            return "Sending failed."
        with self.lock:
            self.con.execute("update items set status=?, note='', closed=? where id=?", (done, self.now(), item_id))
        return ""

    def approve(self, item_id: int, text: str) -> str:
        text = text.strip()
        if not text:
            return "Write a reply first."
        if re.search(r"\[[^\]\n]*\]", text):
            return "Fill in the [blank] first."
        error = self._send(item_id, text, "sent")
        if not error:
            with self.lock:
                self._learn(self.item(item_id), text)
        return error

    def dismiss(self, item_id: int) -> None:
        with self.lock:
            self.con.execute("update items set status='dismissed', closed=? where id=? and status in ('waiting','failed')",
                             (self.now(), item_id))

    def toggle(self, task_id: int) -> None:
        with self.lock:
            self.con.execute("update tasks set done=1-done where id=?", (task_id,))

    def add_task(self, title: str) -> None:
        title = " ".join(title.split())[:140]
        if title:
            with self.lock:
                self.con.execute("insert into tasks(title, created) values(?,?)", (title, self.now()))

    def pause(self, on: bool) -> None:
        with self.lock:
            db.put(self.con, "paused", int(on))

    def tick(self) -> None:
        self.ingest()
        self.process()
        with self.lock:
            db.put(self.con, "last_check", self.now())
