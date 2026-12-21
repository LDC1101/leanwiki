# Write the question set for this repo

Write `{questions}`: 20 to 40 questions with known answers, the answer key that every change to this wiki is measured against. A fresh agent session answers each question from the repo; a script grades the answer with regular expressions. A question that was answered correctly before a change and wrongly after it blocks the change. So the key must be correct, and stable for the next months.

Format:

```yaml
cases:
  - id: wholesale-shipping-day          # kebab-case, unique
    kind: fact                          # fact | decision | learning | task | history
    q: "On which day do wholesale orders ship?"
    gold: [knowledge/logistics/wholesale-orders-ship-on-tuesdays.md]   # the files that hold the answer
    expect: ['tuesday']                 # regexes matched case-insensitively; ALL must match
    forbid: ['thursday']                # optional: regexes that must NOT match (an outdated answer)
    quote: "the sentence in a gold file that settles it, copied verbatim"
```

Rules:

1. Verify every answer by reading its gold file yourself, and copy the settling sentence into `quote`.
2. Stable only: no balance, no count, nothing a job rewrites daily.
3. Phrase each question the way a person on the team would ask it, without naming the file.
4. A mix: stable facts, decisions and why they were made (include some where a later decision replaced an earlier one, with the old answer in `forbid`), learnings from the documents this wiki migrates (these matter most), and "what did we believe in month X" questions whose answer is the old belief.
5. Regexes tolerant of wording and strict on the fact: two to four per case, each pinning one fact. Never a pattern a wrong answer would also match. Test each against its `quote` and a plausible paraphrase.
6. `gold`: one to three existing files, the most specific first (they also drive a check of whether the search finds them).

When done, run `{cmd} eval check`: it parses the file, checks ids, gold paths and regexes. Report the number of cases per kind and any contradiction between files you found on the way.
