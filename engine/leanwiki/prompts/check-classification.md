# Check the classification of {file}

Another agent classified the units of `{file}` in `{overlay}` for its migration into records. You check its work independently. Read the file itself and the overlay; nothing else from that agent.

For every unit, check:

- `drop`: the content really exists elsewhere (open the record named in `reason`, or search: `{cmd} search "<words>"`). A dropped unit whose content exists nowhere else is a loss: change it to `record` or `keep`.
- `record`: the title states what the unit says, no more and no less; the domain fits; `scope: core` is only for what every session must know; a weak `authority` (counterpart, observation, inference) has `review_after_days`; `governs` is set only for a question with one current answer.
- `join`: the unit belongs to the record it joins, and the joined record still holds one claim.
- `task`: it is a to-do, its owner is right, and `done_when` names what really shows it is done.
- A stale statement in a unit's text is corrected with `note`, never by changing `text`.
- `keep`: the unit is not a claim that should be a record, and it is true as it stands.

Fix what is wrong directly in the overlay, then run `{cmd} migrate check {file}` until it ends with `0 finding(s), 0 lost`.

Final message: how many units you changed, by kind of change, and every change in one line (line number, from, to, why).
