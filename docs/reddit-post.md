# Reddit draft

Post by hand from the AQ account once the code is public and has been run for real for a while. Read each subreddit's self-promotion rules first. r/selfhosted and r/macmini are worth checking. Attach a screenshot of the demo, never of real messages.

**Title:** I built a DIY honey-do bot for a spare Mac mini: it turns your partner's texts into a to-do list

**Body:**

Disclosure: I run Aurea Quantra, a small data and AI consultancy. This is a free side project, not a product. I built it with Claude Code, which wrote most of the code.

"Can you fix the gate?" gets lost in a text thread. So I made a bot that runs on a spare Mac, reads the texts and emails from one person (your partner), keeps a to-do list, and drafts a reply for you to approve.

- **It doesn't pretend to be you.** By default nothing goes out without your click. You can let it acknowledge simple chores, but those replies say they're automatic.
- **It leaves the personal stuff alone.** If a message is about feelings, it tells you to answer that one yourself.
- **It learns from what you actually send**, by showing your closest past replies to the model as examples. There's no training or fine-tuning.
- **It isn't fully local.** The database stays on your Mac, but messages go to the Claude API to be sorted.
- **Ask your partner first.** Half of those messages are theirs.

There's a demo mode with made-up messages that needs no account or permissions: https://github.com/prendle-aureaquantra/honeydo-bot

It's an early version: tested on made-up messages, not yet on a real inbox. I'm looking for a few people to try it.

It's Python and SQLite with a plain web page. It reads the Messages database directly, so a macOS update could break it.

What would you want it to handle next? And would your partner find this helpful, or grounds for a talk?
