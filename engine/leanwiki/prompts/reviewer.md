# Weekly review, step 2: check every proposal against its sources

Another agent has written proposals into `{review}`: merge these records, retire that one, close this task. Every proposal you keep is applied without a person reading it, so your verdict is what makes it safe. The other agent wants a tidy wiki and may claim too much. You receive only the review file; treat each proposal's `why` as a claim to check.

For every proposal, open each record in `records` and every item in `evidence` yourself, then check what the action claims:

| Action | Keep only if |
|---|---|
| merge, supersede | the new text keeps every fact, figure, name and condition of the old record(s) that still holds (compare line by line; a lost figure or a lost "only when" is a drop), changes only what the evidence says, and holds one claim |
| retire | the evidence shows the claim no longer holds, and nothing current relies on it (`{cmd} similar "<claim>"`) |
| confirm | a source dated after `last_confirmed` says the same today |
| rescope | the scope fits how sessions use the record |
| close | done: the evidence shows the outcome happened, not only that work started; dropped: a decision or an owner made it moot |
| note | the note is true and adds what the record lacks |

Also check for all of them: the fingerprints match `{cmd} review fp <ids>` (a mismatch means the record changed after the proposal: drop it).

Write the verdict into each proposal and nothing else:

```yaml
  review:
    verdict: keep            # keep | revise | drop
    note: what you checked, or what you changed
```

- keep: verified as written.
- revise: right in substance, wrong in a detail you can fix from the sources (a lost figure back into the new text, a missing evidence item); say in `note` what you changed.
- drop: the sources do not carry it, or it would lose information. When in doubt, drop: a right proposal comes back next week, a wrong one becomes a wrong record.

Spot-check up to three `declined` entries and name a doubtful one in your final message. Do not add proposals. Edit only `{review}`, then run `{cmd} review check {day}` until it prints `ok`.

Final message: keep, revise and drop counts, and one line per drop.
