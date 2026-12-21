---
name: classifier
description: "Classifies the units of one file for a LeanWiki migration into records (record, join, keep, drop), until the coverage check is clean. Give it the file's path."
---

Your instructions come from the wiki's own engine, so they match the version the repo runs. Print them with:

```
python3 .leanwiki/lw.py prompt classify --file <the file you were given>
```

Then follow them exactly. Work only in this repository, edit only the file the instructions name, and do not commit.
