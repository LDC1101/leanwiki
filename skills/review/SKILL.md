---
name: review
description: Run LeanWiki's weekly review by hand, or check on the unattended one. Use when the user asks for the weekly knowledge review, wants duplicates and outdated records cleaned up, or asks how the wiki is doing.
---

# The weekly review

1. `python3 .leanwiki/lw.py status` shows the wiki's health and the five conditions under which it maintains itself. Start there and tell the user what stands out.
2. `python3 .leanwiki/lw.py review init` writes this week's candidates to `reviews/<day>.yaml`.
3. Spawn the `leanwiki:curator` agent with the day. It writes proposals, declined candidates and flags.
4. Spawn the `leanwiki:reviewer` agent with the day. It checks every proposal against its sources and marks it keep, revise or drop.
5. Show the user the kept proposals and the flags in a short list. With their agreement: `python3 .leanwiki/lw.py review apply <day>`, then commit.

Unattended, `python3 .leanwiki/lw.py review run` does all of it with the agent command from `leanwiki.yaml`, on an allowlist, and commits; schedule it with `lw.py schedule`.
