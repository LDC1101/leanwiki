# Hillside Roasters

We roast specialty coffee in a small roastery and sell to cafes (wholesale) and online (retail). Three of us: AB runs sales, CD runs the roastery, EF runs the shop and the books.

## How we work

- Answer customers in their language.
- Never promise a delivery date before CD confirmed the roast plan.
- Prices on the website are retail prices including VAT.

<!-- leanwiki:start -->
## Knowledge (LeanWiki)

@knowledge/MEMORY.md
@STATE.md

What this project knows is in records, `knowledge/<domain>/<id>.md`, one claim each; the two files above are generated from them, so change a record, never a generated file. Domains: sales, roastery, shop. Owners: AB, CD, EF.

- Before writing: `python3 .leanwiki/lw.py similar "<claim>"`. Then `add --title "<claim>" --domain <d> --source <src> --body "…"`, `supersede <id>`, `confirm <id>` or `retire <id> --why … --evidence <src>`. A source is a tracked file or `said: <who>, <date>`, `mail:`, `url:`, `commit:`.
- Not in the loaded files is not an answer: `python3 .leanwiki/lw.py search "<words>"` covers current and closed records.
- A new fact that contradicts a record is resolved now (supersede or retire); if unclear, ask an owner. Never leave both current.
- Tasks: `task add --done-when "file: …"` (or `commit:`, `decision:`, `said:`). Decisions: `decide`. Numbers: `fact set`; never removed without a replacement.
- Heavy files live in the storage folder, named as `storage:<path>`; open one only when a task needs it.
<!-- leanwiki:end -->
