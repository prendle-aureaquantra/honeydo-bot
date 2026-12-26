import http.client
import sqlite3
import threading
from email.message import EmailMessage
from urllib.parse import urlencode

import pytest

from honeydo import db
from honeydo.brain import BrainError, DemoBrain, clean, user_prompt
from honeydo.config import Config
from honeydo.engine import Engine, looks_routine
from honeydo.imessage import APPLE_EPOCH, IMessage, decode_body
from honeydo.mail import body_text
from honeydo.web import make_server

NOON = 1_800_000_000 - (1_800_000_000 % 86400) + 18 * 3600


class Phone:
    source = "text"

    def __init__(self):
        self.box, self.sent, self.fail = [], [], False

    def add(self, text, ts, me=False):
        self.box.append(dict(ext_id=str(len(self.box)), text=text, ts=ts, from_me=me, reply_ref="chat", subject=""))

    def latest(self):
        return "0"

    def fetch(self, cursor):
        return self.box[int(cursor):], str(len(self.box))

    def send(self, item, text):
        if self.fail:
            raise RuntimeError("no network")
        self.sent.append(text)


class Rig:
    def __init__(self, brain=None, **cfg):
        self.t, self.phone, self.con = NOON, Phone(), db.connect(":memory:")
        cfg = {"start_hour": 0, "end_hour": 24, "min_reviewed": 2, **cfg}
        self.eng = Engine(Config(**cfg), self.con, [self.phone], brain or DemoBrain(), now=lambda: self.t)
        self.eng.tick()

    def say(self, text, me=False):
        self.t += 100
        self.phone.add(text, self.t, me)
        self.t += 100
        self.eng.tick()
        return self.last()

    def last(self):
        return self.con.execute("select * from items order by id desc limit 1").fetchone()

    def train(self):
        for i in range(2):
            self.eng.approve(self.say(f"Can you water plant {i}?")["id"], "Sure")
        self.phone.sent.clear()


AUTO = dict(auto=True, partner_agreed=True)


def test_burst_becomes_one_item_after_a_pause():
    r = Rig()
    r.phone.add("Hey", r.t)
    r.phone.add("Can you fix the gate?", r.t + 5)
    r.t += 20
    r.eng.tick()
    assert r.last() is None
    r.t += 60
    r.eng.tick()
    assert r.last()["incoming"] == "Hey\nCan you fix the gate?"
    assert r.con.execute("select title from tasks").fetchone()[0] == "Fix the gate"


def test_nothing_sends_without_approval_by_default():
    r = Rig()
    r.train()
    r.say("Can you sweep the porch?")
    assert r.phone.sent == [] and r.last()["status"] == "waiting"


def test_approve_sends_once_and_learns():
    r = Rig()
    i = r.say("Can you sweep the porch?")["id"]
    assert r.eng.approve(i, "On it tonight") == ""
    assert r.eng.approve(i, "On it tonight") != ""
    assert r.phone.sent == ["On it tonight"]
    assert r.say("Can you sweep the porch?")["draft"] == "On it tonight"


def test_blanks_must_be_filled():
    r = Rig()
    i = r.say("Are you free Thursday?")["id"]
    assert "blank" in r.eng.approve(i, "I can do [time]")
    assert r.phone.sent == []


def test_answering_yourself_closes_and_learns():
    r = Rig()
    r.say("Did you call the roofer?")
    r.say("Yep, he comes Friday", me=True)
    assert r.last()["status"] == "answered"
    assert r.con.execute("select final from examples").fetchone()[0] == "Yep, he comes Friday"


def test_bots_own_message_is_not_learned_twice():
    r = Rig()
    r.eng.approve(r.say("Can you sweep?")["id"], "Sure")
    r.phone.add("Sure", r.t, True)
    r.say("Did you call the roofer?")
    assert r.last()["status"] == "waiting"
    assert r.con.execute("select count(*) from examples").fetchone()[0] == 1


def test_answer_given_before_the_bot_looked():
    r = Rig()
    r.phone.add("Can you sweep?", r.t)
    r.phone.add("Yes!", r.t + 5, True)
    r.t += 100
    r.eng.tick()
    assert r.last()["status"] == "answered"


def test_auto_reply_only_after_training_and_with_consent():
    r = Rig(auto=True, partner_agreed=False)
    r.train()
    assert r.say("Can you sweep the porch?")["status"] == "waiting"
    r = Rig(**AUTO)
    assert r.say("Can you sweep the porch?")["status"] == "waiting"
    r = Rig(**AUTO)
    r.train()
    assert r.say("Can you sweep the porch?")["status"] == "auto_sent"
    assert "Sweep the porch" in r.phone.sent[0] and "automatic reply" in r.phone.sent[0]


def test_dismissal_resets_trust():
    r = Rig(**AUTO)
    r.train()
    r.eng.pause(True)
    r.eng.dismiss(r.say("Can you sweep?")["id"])
    r.eng.pause(False)
    assert r.say("Can you mop?")["status"] == "waiting"


@pytest.mark.parametrize("text", ["Can you pick up the kids?", "Can you pay the bill?", "Can you get here right now?",
                                  "Can you talk tonight?", "Can you grab medicine?", "Can you find $40?",
                                  "¿Puedes comprar pan?", "Can you check the stove? I smell gas",
                                  "The sink needs fixing"])
def test_risky_words_never_auto(text):
    class Always:
        def think(self, *_):
            return clean({"kind": "chore", "reason": "", "tasks": [{"title": "x", "due": ""}], "reply": "ok"})
    r = Rig(brain=Always(), **AUTO)
    r.train()
    assert not looks_routine(text)
    assert r.say(text)["status"] == "waiting" and r.phone.sent == []


def test_pause_cap_and_hours():
    r = Rig(**AUTO, max_per_day=1)
    r.train()
    r.eng.pause(True)
    assert r.say("Can you sweep?")["status"] == "waiting"
    r.eng.pause(False)
    r.eng.approve(r.last()["id"], "ok")
    assert r.say("Can you mop?")["status"] == "auto_sent"
    assert r.say("Can you dust?")["status"] == "waiting"
    r = Rig(**{**AUTO, "start_hour": 0, "end_hour": 0})
    r.train()
    assert r.say("Can you sweep?")["status"] == "waiting"


def test_failed_send_is_kept_and_not_retried():
    r = Rig()
    i = r.say("Can you sweep?")["id"]
    r.phone.fail = True
    assert r.eng.approve(i, "Sure")
    r.eng.tick()
    assert r.last()["status"] == "failed" and "no network" in r.last()["note"]


def test_crash_while_sending_is_never_resent():
    r = Rig()
    r.say("Can you sweep?")
    r.con.execute("update items set status='sending'")
    Engine(Config(), r.con, [r.phone], DemoBrain()).tick()
    assert r.last()["status"] == "failed" and r.phone.sent == []


def test_claude_failure_still_surfaces_the_message():
    class Down:
        def think(self, *_):
            raise BrainError("offline")
    r = Rig(brain=Down())
    r.say("Can you sweep?")
    assert r.last() is None
    r.eng.tick()
    r.eng.tick()
    assert r.last()["status"] == "waiting" and "no draft" in r.last()["note"]


def test_model_output_is_checked():
    with pytest.raises(BrainError):
        clean({"kind": "delete_everything"})
    got = clean({"kind": "chore", "tasks": [{"title": " a\nb ", "due": "soon"}], "reply": "ok"})
    assert got["tasks"] == [{"title": "a b", "due": ""}]


def test_prompt_includes_past_replies():
    from datetime import datetime
    p = user_prompt("hi", [{"incoming": "a", "draft": "b", "final": "c"}], datetime(2026, 1, 1))
    assert '"actually_sent": "c"' in p


def blob(text):
    b = text.encode()
    n = bytes([len(b)]) if len(b) < 0x80 else b"\x81" + len(b).to_bytes(2, "little")
    return b"\x04\x0bstreamtyped NSString\x01\x94\x84\x01+" + n + b + b"\x86"


def test_imessage_reads_only_the_partners_one_to_one_chat(tmp_path):
    p = tmp_path / "chat.db"
    c = sqlite3.connect(p)
    c.executescript("""create table chat(ROWID integer primary key, guid, chat_identifier, style);
      create table message(ROWID integer primary key, guid, text, attributedBody, date, is_from_me,
                           cache_has_attachments, associated_message_type);
      create table chat_message_join(chat_id, message_id);
      insert into chat values(1,'any;-;+15555550123','+15555550123',45),(2,'g','chat99',43),(3,'x','+15555550999',45);""")
    long = "Can you " + "really " * 40 + "fix it?"
    rows = [(1, "a", "old", None, 0, 0), (2, "b", None, blob(long), 0, 0), (3, "c", "group", None, 0, 0),
            (4, "d", "stranger", None, 0, 0), (5, "e", "Liked", None, 0, 2001), (6, "f", "mine", None, 1, 0)]
    for (rid, g, t, b, me, assoc), chat in zip(rows, [1, 1, 2, 3, 1, 1]):
        c.execute("insert into message values(?,?,?,?,?,?,0,?)", (rid, g, t, b, 10**18, me, assoc))
        c.execute("insert into chat_message_join values(?,?)", (chat, rid))
    c.commit()
    got, cursor = IMessage(["(555) 555-0123"], p).fetch("1")
    assert [(m["text"], m["from_me"]) for m in got] == [(long, False), ("mine", True)]
    assert cursor == "6" and got[0]["ts"] == 10**9 + APPLE_EPOCH
    assert decode_body(b"junk") == ""


def test_email_text_drops_quotes():
    m = EmailMessage()
    m.set_content("Can you call them?\n\nOn Mon, Jan 1, 2026 at 9:00 AM Alex wrote:\n> old stuff\n")
    assert body_text(m) == "Can you call them?"


@pytest.fixture
def site():
    r = Rig(port=0)
    r.say("<script>alert(1)</script> can you sweep?")
    s = make_server(r.eng)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def ask(method, path, body=None, host="localhost"):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(method, path, urlencode(body) if body else None, {"Host": host})
        a = c.getresponse()
        return a.status, a.read().decode()
    yield r, ask
    s.shutdown()


def test_page_escapes_and_guards(site):
    r, ask = site
    code, html = ask("GET", "/")
    assert code == 200 and "<script>" not in html
    assert ask("GET", "/", host="evil.example")[0] == 403
    assert ask("POST", "/approve", {"id": 1, "text": "hi"})[0] == 403
    assert r.phone.sent == []
    token = html.split('name="token" value="')[1].split('"')[0]
    assert ask("POST", "/approve", {"id": 1, "text": "hi", "token": token})[0] == 303
    assert r.phone.sent == ["hi"]
    r.say("Are you free Thursday?")
    code, html = ask("POST", "/approve", {"id": 2, "text": "Thursday works, at [time]", "token": token})
    assert code == 200 and "Thursday works, at [time]" in html and "blank" in html
