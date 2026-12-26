"""A pretend phone, so anyone can try the bot with no setup."""
from __future__ import annotations

import time

SCRIPT = ["Can you take the bins out tonight?", "Are you free Thursday at 4 for the plumber?",
          "I'm a bit upset about this weekend", "Did you call the roofer back?", "Made soup, it's in the fridge"]


class FakePhone:
    source = "text"

    def __init__(self):
        self.box = []

    def say(self, text: str, from_me: bool = False):
        self.box.append(dict(ext_id=str(len(self.box) + 1), text=text, ts=time.time(), from_me=from_me,
                             # each demo line is its own thread, so five lines don't merge into one item
                             reply_ref=f"demo-{len(self.box)}", subject=""))

    def latest(self) -> str:
        return "0"

    def fetch(self, cursor: str):
        return self.box[int(cursor):], str(len(self.box))

    def send(self, item, text: str):
        print(f"[demo, not really sent] {text}")
