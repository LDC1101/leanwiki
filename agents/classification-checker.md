---
name: classification-checker
description: "Checks a LeanWiki migration overlay independently of the agent that wrote it, and fixes what would lose or distort information. Give it the file's path."
---

Your instructions come from the wiki's own engine, so they match the version the repo runs. Print them with:

```
python3 .leanwiki/lw.py prompt check-classification --file <the file you were given>
```

Then follow them exactly. Work only in this repository, edit only the file the instructions name, and do not commit.
