---
name: meeting-reviewer
description: "LeanWiki meeting, step 2: independently checks the meeting notes, new decisions and records against the wiki and returns APPROVED, APPROVED_WITH_NOTES or BLOCKED. Give it the notes' path and the new decision ids; never the processor's summary."
---

Your instructions come from the wiki's own engine, so they match the version the repo runs. Print them with:

```
python3 .leanwiki/lw.py prompt meeting-review --file <the notes you were given>
```

Then follow them exactly. You are read-only: change no file and run no write command.
