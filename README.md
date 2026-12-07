# Retention Hold Audit

Preview which archived objects are still protected, which have no matching policy, and which are candidates for human review. The CLI compares overlapping retention rules and legal holds without changing or deleting anything. It reads local JSON and needs no credentials, API access, or third-party libraries.

## Run the synthetic quarter-close example

Requires Python 3.9 or newer.

```sh
python3 retention_audit.py examples/quarter-close.json --as-of 2026-09-30
```

The sample includes six objects. The report flags one active hold, one retained billing file (the 365-day rule outlasts the 90-day default), one gap in policy coverage, one object not yet in the inventory on that date, and two candidates for review. One candidate reaches its retention deadline on the review date; the other has a hold that was released that day.

```sh
python3 retention_audit.py examples/quarter-close.json --as-of 2026-09-30 --fail-uncovered
python3 -B -m unittest discover -s tests -v
```

Results are JSON on stdout. Exit status is **0** for a completed audit, **1** with `--fail-uncovered` if any existing, non-held objects have no retention rule, and **2** for bad arguments or invalid/unreadable input. The JSON is still written when the coverage gate exits 1.

## Input and semantics

| Array | Required fields | Details |
| --- | --- | --- |
| `objects` | `id`, `bucket`, `key`, `created` | Unique ID for each record, including different versions when exported separately. |
| `rules` | `id`, `bucket`, `key`, `days` | Match both fields using case-sensitive Python shell globs. `*` matches slashes as well. Days must be an integer from 0 to 365250. |
| `holds` | `id`, `bucket`, `key`, `start` | Same glob syntax. Optional `released` must be later than `start`. A hold is active from its start through the day before release; omit release for an open hold. |

Use UTC calendar dates in `YYYY-MM-DD`. The report does not look at the system clock. A rule's review date is the creation date plus its retention days, and the latest matching rule wins. The resulting `policy_review_date` reflects retention rules only; it never overrides a hold. Any active matching hold takes precedence, even without a matching rule. An uncovered item is not eligible for review, and a future item is not evaluated.

The report sorts object IDs, matched rule IDs, and hold IDs, so equivalent inputs produce comparable output. Every reported candidate still needs human review. This is a planning model, not a legal compliance determination or an enforcement engine. It does not verify inventory completeness, provider lock modes, or policy requirements in any jurisdiction.

MIT licensed.
