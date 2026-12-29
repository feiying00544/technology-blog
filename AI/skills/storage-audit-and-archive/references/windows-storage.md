# Windows System and Application Storage

Review Windows and application storage within an explicitly selected scope. Keep application ownership, active use and supported recovery procedures visible.

---

## Classify by purpose

| Category | Evidence to check | Default treatment |
| --- | --- | --- |
| Cache | Owner, active processes, documented cache lifecycle and supported clear operation | Review only within the selected owner scope. Do not assume all cached data is disposable. |
| Dependencies and runtimes | Package manager, project references, version, shared consumers and offline recovery | Keep shared or active environments until their consumers and recovery path are established. |
| Security logs | Owning service, retention policy, audit requirements and access restrictions | Protect logs and security state. Use the owner's approved retention procedure when applicable. |
| Generated output | Source inputs, build command, current references, acceptance evidence and reproducibility | Separate reproducible output from unique evidence and current release artifacts. |
| Application data | Live databases, profiles, credentials, service state, backups and user records | Protect active or unknown-use data. Use a separately authorized owner-supported procedure for changes. |

Skip reparse points, junctions, symbolic links, placeholders and inaccessible entries without following them. Report the skipped scope as unknown. Do not infer that an entire parent is unused or recoverable from its name or a partial scan. Report logical bytes, allocated bytes and measured volume free space separately.

## Compare partial observations

Compare only a documented common coverage boundary with the same root identity, policy, link handling, measurement and time basis. For partial cache observations, retain the skipped count and coverage fingerprint; compare ordinary observed subsets only when both samples have matching fingerprints and no timeout or uncertain errors. A partial total is not the full directory size. If the boundary changes or cannot be established, mark the delta unknown and request a suitably scoped review only when needed.

Use [incremental review](incremental-review.md) for compatible V2 inventory evidence and [inventory overhead](inventory-overhead.md) to limit the cost of further inspection. Keep application-managed operations separate from the audit.

## Windows system and application storage

- Resolve whether the user's goal concerns reclaimable capacity, safe relocation, application repair, or an audit only. Keep Windows-managed locations, installed applications, user profiles, package stores, databases, caches, and service data distinct.
- Disk-cleaner output is bounded by the selected targets and budgets. Identify omitted targets, access errors, reparse/hard-link behavior, and partial-limit states before comparing totals.
- Capture volume free space and allocation data at the same review point as the file inventory. Concurrent builds, downloads, updates, and application writes can make before/after directory-size differences misleading.
- Prefer the owning application's supported cache-clear, move, or repair operation when a path is application-managed. Do not move live files while their owner is running unless the owning tool and user's approved plan expressly support it.


