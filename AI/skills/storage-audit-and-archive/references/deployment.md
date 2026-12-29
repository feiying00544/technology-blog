# Canonical source and client discovery

The Skill body and maintained references have one canonical source: the technology-blog AI/skills tree. Client discovery entries must point to that source; do not keep duplicate Skill bodies in client caches. This go-tool workspace owns only its Go runtime and strategy inputs under `output/skills/storage-audit-and-archive/`.

Resolve a discovered Skill entry to its final target and verify it resolves to the canonical technology-blog source. If an entry is a copy, stale link, duplicate, or ambiguous target, report it and stop; do not repair it by copying or overwriting files during a review.

Use the project skill manager in the technology-blog checkout to inspect discovery and compare any explicitly declared project maintenance source. A difference warning for project-specific workflow/runtime notes is evidence to review, not permission to replace canonical content.

Client discovery is separate from the Go CLI contract. Check the selected CLI at its absolute workspace runtime path and query both `disk-cleaner capabilities --json` and `archive capabilities --json` before relying on a command or format. Follow [Go tool compatibility](go-tool-compatibility.md) and [CLI workflows](cli-workflows.md).

This reference does not prescribe copying Skill content, executables, or strategy configuration into C: profile directories. Keep the CLI and strategy file in the go-tool workspace `output/` runtime tree and use the canonical Skill source for instructions.

For optional manual cleanup, follow [session binding](manual-cleanup.md). Resolve the helper only in its verified workspace and respect the target project boundary. Registration is separate from client discovery and does not authorize deletion.
