"""Claude, IMAP and SMTP with the network faked: checks what we send and how we read answers."""
import json

import anthropic
import httpx2
import pytest

from honeydo import brain, mail
from honeydo.config import Config


def claude(monkeypatch, reply):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content), beta=request.headers.get("anthropic-beta"))
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}, **reply})
    monkeypatch.setattr(brain, "keychain", lambda _: "test-key")
    b = brain.ClaudeBrain(Config())
    b.client = anthropic.Anthropic(api_key="test-key", http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler)))
    return b, seen


def test_claude_request_and_answer(monkeypatch):
    answer = {"kind": "chore", "reason": "r", "tasks": [{"title": "Fix gate", "due": "2026-05-01"}], "reply": "Sure"}
    b, seen = claude(monkeypatch, {"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(answer)}]})
    assert b.think("Can you fix the gate?", []) == answer
    assert seen["model"] == "claude-opus-5-6" and seen["output_config"]["format"]["type"] == "json_schema"
    assert "tools" not in seen and "fallback" in seen["beta"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_unfinished_answers_are_not_used(monkeypatch, stop):
    b, _ = claude(monkeypatch, {"stop_reason": stop, "content": []})
    with pytest.raises(brain.BrainError):
        b.think("hi", [])


RAW = (b"From: Sam <sam@example.com>\r\nReply-To: evil@example.net\r\nSubject: Gutters\r\nMessage-ID: <1@x>\r\n"
       b"Date: Fri, 01 May 2026 10:00:00 -0500\r\n\r\nCan you clean the gutters?\r\n")
FAKE = RAW.replace(b"Sam <sam@example.com>", b'"sam@example.com" <evil@example.net>')


class Box:
    def __init__(self, *a, **k): pass
    def login(self, *a): pass
    def logout(self): pass
    def response(self, _): return "UIDVALIDITY", [b"7"]
    def select(self, box, readonly=False):
        assert readonly
    def uid(self, cmd, *args):
        if cmd == "search":
            return "OK", [b"4 5 6"]
        assert "PEEK" in args[1]
        return "OK", [(b"", RAW if args[0] == "5" else FAKE)]


def test_mail_reads_new_partner_mail_and_replies_to_configured_address(monkeypatch):
    sent = []

    class Smtp:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, *a): pass
        def send_message(self, m): sent.append(m)
    monkeypatch.setattr(mail, "keychain", lambda _: "pw")
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", Box)
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", Smtp)
    m = mail.Mail(Config(email=True, addresses=["sam@example.com"], username="alex@example.com"))
    assert m.latest() == "7:6"
    got, cursor = m.fetch("7:4")
    assert cursor == "7:6" and len(got) == 1 and "gutters" in got[0]["text"]
    assert m.fetch("6:4") == ([], "7:6")
    m.send(got[0], "Saturday")
    assert sent[0]["To"] == "sam@example.com" and sent[0]["Subject"] == "Re: Gutters" and sent[0]["In-Reply-To"] == "<1@x>"
