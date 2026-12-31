# Canonical source and client discovery

Historical migration requires an independently pinned complete inventory and plan, and a trusted provider with separately issued approval. `history_migration.py` separates offline preparation and approved copying from activation. `history_bootstrap.py` proposals grant no authority. These helpers do not activate a history domain. Preserve original records and require independent authorization.

The Skill body and maintained references have one canonical source: the technology-blog AI/skills tree. Client discovery entries must point to that source; do not keep duplicate Skill bodies in client caches. The Skill policy lives under its tracked assets directory. The former pinned Go executable and its runtime paths are historical only. The Go sources and independent build runtime remain owned by go-tool.

Resolve a discovered Skill entry to its final target and verify it resolves to the canonical technology-blog source. If an entry is a copy, stale link, duplicate, or ambiguous target, report it and stop; do not repair it by copying or overwriting files during a review.

Use the project skill manager in the technology-blog checkout to inspect discovery and compare any explicitly declared project maintenance source. A difference warning for project-specific workflow/runtime notes is evidence to review, not permission to replace canonical content.

Client discovery is separate from storage execution. Current disk inspection and ordinary-session operations use the shared Python CLI under `AI/tools/storage/`; query each entry that provides `capabilities` and follow its reported commands and limits. The disk CLI is read-only. `formal_cli.py` exposes only read-only inspection; consult its `--help` output rather than assuming a capabilities subcommand. Both Go storage modules have retired and must not be launched. The deployed Python photo bridge exposes read-only preview through the workbench; photo execution remains disabled. Follow [Go tool compatibility](go-tool-compatibility.md) and [CLI workflows](cli-workflows.md) for those legacy paths.

`formal_cli.py --recovery-observations PATH --recovery-baseline-approval DIGEST` only compares a caller-provided observation with an ordinary, uninterrupted manifest-files baseline. It does not authenticate completeness or authorize execution. It has no successor or closure operation, and reports `canExecute=false`.

This reference does not prescribe copying Skill content, executables, or strategy configuration into C: profile directories. Never use disposable build output as a runtime fallback. A packaged application may use its own validated deployment.

## Photo formal runtime

The reviewed deployment contains 616 approved entries. `AI/tools/storage_deploy.py` provides `plan`, `deploy` and `verify`. The latter two require the independently reviewed `--expected-plan-sha256`. The target is `AI/.local/runtime/python-formal-v1` in the technology-blog checkout. Deployment refuses an existing target and leaves partial output for review on failure.

The sole DPAPI credential location is `.local/runtime/formal-credentials/photo-formal-deployment.dpapi` relative to the go-tool repository. Keep local approval fingerprints out of maintained documentation. The ancestor, dormant initialization and authorized copy tools prepare or validate their respective inputs. They do not activate a new control domain or transfer approval between domains. Activation and execution require independent authorization for the exact domain and scope.

For optional manual cleanup, follow [session binding](manual-cleanup.md). Resolve the helper only in its verified workspace and respect the target project boundary. Registration is separate from client discovery and does not authorize deletion.

## Current deployment and history boundary

The workbench uses the verified Python 3.14.7 `python-formal-v1` deployment. Check the installed capability and deployment binding before requesting a photo preview. No photo execution is enabled. Keep old signed records at their original bindings, independently of the deployed runtime.

The historical domain has 79 activated records, 12 alias pairs and no cross-batch conflicts. Thirteen exceptional batches remain protected. The user accepted the loss of 163 regenerable screenshots for `realm-breakthrough-20261213-01a26ab3`; this does not establish that an old approval succeeded. No real cleanup was performed. Activation and review do not authorize execution. Only the user may confirm an authorized operation.

## Technical sources and local boundaries

| Source | Problem addressed | Local boundary |
| --- | --- | --- |
| [rclone rmdirs](https://rclone.org/commands/rclone_rmdirs/) | Empty-directory removal with an optional root | Local directory candidates exclude protected roots; review exact paths independently. |
| [restic forget](https://restic.readthedocs.io/en/stable/060_forget.html) | Separates retention decisions from reclaiming data | A reviewed retention decision does not authorize deletion or recovery. |
| [CleanerML](https://github.com/bleachbit/cleanerml) | Separates declarative cleaning rules from execution | Local rules inform review only. Do not invoke external cleaners. |
| [FlushFileBuffers](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-flushfilebuffers), [Python fsync](https://docs.python.org/3/library/os.html#os.fsync) | File durability and explicit flushing | Ordinary operations do not force a flush per item. Formal recovery retains durability measures where required by its protocol. |
| [Go cache](https://go.dev/src/cmd/go/internal/cache/cache.go) | Local cache and concurrent access | Shared Go pools require the trusted local owner and Windows binding checks. |
| [Node compile cache](https://nodejs.org/download/release/latest-v24.x/docs/api/module.html#module-compile-cache) | Reuse compiled modules with compatible Node versions | Education builds reuse only the matching version/platform cache subject to local admission. |

These are technical references, not authorization or interchangeable implementations. In a new session, inspect the current source and capabilities, confirm the project and platform boundary, and preserve independent approvals and signed records.

### Read-only history admission

The source helper `AI/tools/storage/history_admission.py` exposes `admission(project_root, policy_pin, record_policy)`. The caller must supply an independent policy pin and record ACL policy. The loader and guard verify the active history binding and ACL policy before returning read-only policy inputs. The helper is not included in the sealed runtime. It does not register a batch, dispatch a request, or grant execution approval. Revalidate the selected domain and scope at use time.
