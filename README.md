# Honey-do bot

A do-it-yourself bot for a spare Mac. It reads the texts and emails your partner sends you, keeps a to-do list from them, and drafts replies in your style for you to approve. By default it never sends anything on its own.

By [Aurea Quantra](https://aureaquantra.com).

> **Early version.** The automated tests pass, and the reply drafts were tried with real Claude calls on made-up messages. It has not yet been used with real texts or email, or as a background service on a Mac mini. Start with the demo, leave automatic replies off, and please open an issue if something breaks.

![The demo page: made-up messages with suggested replies on the left, and a to-do list on the right](docs/demo.png)

## Try it in a minute

The demo needs no account, no permissions and no network. All messages are made up and nothing is sent.

```bash
python3 -m honeydo demo
```

Open http://localhost:8377. You need Python 3.11 or newer.

## Talk to your partner first

This reads your own messages, but your partner wrote half of them. Tell them it exists and that their messages are sent to Claude to be sorted. If they don't like it, don't run it.

## What it does

1. **Reads** new messages from your one-to-one chat with your partner, and email from their address. It never reads group chats or anyone else's messages, and it starts from the moment you set it up.
2. **Sorts** each one: chore, question, schedule, urgent, personal or FYI. To-dos go on the list.
3. **Drafts** a reply. Personal messages get no draft. Those are yours to write.
4. **Waits** for you to send, edit or dismiss it.
5. **Learns** from what you really sent, including texts you answered from your own phone. The closest past replies are shown to Claude as examples next time.

### Automatic replies (off by default)

The bot can answer simple chores with one fixed line: "Got it, added to the list: Fix the gate. (automatic reply from the honey-do bot)". All of these must be true:

- you turned on both `enabled` and `partner_agreed`
- you reviewed enough chores in a row without dismissing one (`min_reviewed`)
- it is a text with exactly one chore, and none of the risky words in a separate check (kids, health, money, feelings and so on)
- it is within your hours and under your daily limit, and you haven't pressed Pause

## Set it up on a Mac mini

You need an [Anthropic API account](https://platform.claude.com), which bills per use, and a Mac signed in to Messages with the Apple account your partner texts.

1. Install:
   ```bash
   python3 -m venv .venv
   ```
   ```bash
   .venv/bin/pip install -r requirements.txt
   ```
2. Create your settings, then edit `config.toml`:
   ```bash
   cp config.example.toml config.toml
   ```
3. Put your API key in the Keychain. It asks for the key, so it stays out of your shell history:
   ```bash
   security add-generic-password -a "$USER" -s honeydo-anthropic -w
   ```
4. For email, create an app password with your provider and store it the same way:
   ```bash
   security add-generic-password -a "$USER" -s honeydo-email -w
   ```
5. In System Settings > Privacy & Security > Full Disk Access, allow the app you run this from (Terminal, for example). The background service needs the Python program itself added; the check prints its path if reading fails.
6. Check the setup. This only reads:
   ```bash
   .venv/bin/python -m honeydo check
   ```
7. Run it in the window first. The first time you send a text, macOS asks to let it control Messages.
   ```bash
   .venv/bin/python -m honeydo run
   ```
8. When you're happy, run it in the background at every login:
   ```bash
   .venv/bin/python -m honeydo install
   ```

The Mac must stay awake and logged in, because Messages only sends from a logged-in desktop.

### Approve from your phone

The page only answers on the Mac itself. To reach it from your phone, use a private network such as [Tailscale](https://tailscale.com/kb/1312/serve) and add the Mac's Tailscale name to `allowed_hosts`. The page has no password, so anyone who can reach it can read the messages and send replies. Never put it on the public internet.

## Privacy

- Messages, drafts and the to-do list stay in `data/honeydo.db` on your Mac, readable only by your user account.
- Each new message and up to 12 similar past ones are sent to the Claude API. The default model, Claude Opus 5.6, needs 30-day data retention.
- The Claude call has no tools. It can only return a category, to-dos and a draft, so a message can't make the bot do anything else.
- To erase everything, uninstall and delete the `data` folder.

## Limits

- Mac only. Apple has no official way to read Messages, so a macOS update could break it.
- Photos and voice messages show up as "[photo or attachment]".
- Phone calls aren't covered. Some places, Illinois among them, need everyone's consent to record or transcribe a call.
- It can misread a message. Don't rely on it for emergencies.

## Tests

```bash
.venv/bin/pip install pytest
```
```bash
.venv/bin/python -m pytest
```

To check real drafts on made-up messages (costs about 20 cents of API use):

```bash
.venv/bin/python -m tests.live_drafts
```

## License

[MIT](LICENSE)
