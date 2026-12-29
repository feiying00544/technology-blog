# Inventory Overhead

Plan the cost of the review itself before scanning. An inventory can consume time, memory, I/O, file handles and report space. It can also cause history growth. Keep the cost and coverage visible alongside the findings.

---

## Set a bounded plan

- Define the question, exact roots, excluded and protected paths, link policy, measurement type, and the smallest evidence needed. Estimate the review's new files, report bytes, temporary space, and time. Check available capacity on each relevant volume before planning substantial writes.
- Prefer existing verified evidence with matching scope, policy, identity and coverage. Recheck changed entries or gaps only. Use [incremental review](incremental-review.md) when its contract applies. A cached result cannot replace required formal endpoint or authorization checks.
- Set entry, time, output and hash budgets supported by the selected tool. A soft time budget does not interrupt an in-progress filesystem call or checkpoint. Stop when the task is answered or a hard safety limit is reached. If a budget expires or a root is inaccessible, preserve the partial result and report the uncovered scope.
- Keep complete evidence once in an authorized location and return concise counts, limitations and references. Avoid repeated full captures, large logs and duplicate reports. Never place reports inside scanned roots. Do not silently change the selected roots to make a run pass.
- Coordinate concurrent reviewers. Assign disjoint scopes or share one validated result where permitted. Avoid parallel full-tree scans or multiple writers to one report. Account for concurrent activity when interpreting growth. Stop and reconcile if the roots, policy, evidence or available capacity change.

## Separate measurements

| Measure | Meaning |
| --- | --- |
| New payload or records | Files and logical bytes added within the stated scope, with payload and control records counted separately. |
| Expected release | A conditional estimate based on the verified operation and allocation assumptions. Same-volume archival releases no payload space. |
| Actual net change | Measured volume free-space change over a stated interval. Concurrent writers, allocation, and overhead limit attribution. |
| Review overhead | The scan's own report, checkpoint and temporary writes, plus observed time and resource use where available. Unknown costs remain unknown. |

Do not add nested directory totals or count the same file across overlapping reports. Logical bytes are not allocated bytes, and a decrease in directory size does not establish reclaimed volume space. Explain estimates and measurement gaps separately.

## Stop and hand off

Record the selected scope, input and report identities, limits, coverage, skipped entries and reason for stopping. If a scan is interrupted, do not treat an unseen suffix as empty. Resume only under the tool's verified checkpoint contract and unchanged source set and policy. If those conditions fail, preserve the old evidence and plan a bounded new review. No budget result authorizes cleanup, movement or deletion.
