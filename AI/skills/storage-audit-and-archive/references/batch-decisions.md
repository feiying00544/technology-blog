# Batch Decisions and Evidence

Track review decisions across sessions without granting new authority. Use an existing authorized control record where possible. Keep private paths, identifiers, approvals, and receipts in the approved local control scope. Never add a personal batch, session identifier, or private path to this shared Skill.

---

## Decision states

| State | Meaning and next step |
| --- | --- |
| Pending review | Evidence has not been checked. Inspect only the authorized scope and establish ownership, use, keeper, and recovery. |
| Pending confirmation | Review is complete enough to present the exact decision, but no applicable user decision exists. Present the scope and evidence for confirmation. |
| Temporarily retained | An explicit decision defers action. Record the reason and review trigger. Keep the item until a new applicable decision. |
| Long-term protected | A protection decision or applicable rule requires retention. Record the reason and scope. Do not propose action until that protection is explicitly reconsidered. |
| Archive authorized | An explicit approval covers the exact candidate list, roots, mapping, operation, and control writes. This permits only the approved preparation steps. Execution still requires the current valid plan and its exact approval digest. |
| Archived | The approved operation has a consistent receipt and both endpoints have been verified. Record recovery links and any exceptions. |
| Linked to manual deletion | A separately authorized manual-cleanup record links the exact item to the reviewed batch. Linkage or sealing does not mean the user deleted it. Return the manual action to the user under [manual cleanup](manual-cleanup.md). |
| Manually deleted | The user performed the manual action and an authorized verification confirms the expected outcome against the linked record. Record the receipt and verification limits. Never infer this state from absence alone. |

These are review states. They cannot replace an approval, plan, receipt, user confirmation, protection rule, or the CLI's own validation. An archive approval never authorizes deletion. A manual-cleanup link never authorizes the agent to execute deletion.

## Bind decisions to evidence

- Bind each entry to an exact source and intended destination or manual-cleanup target, the verified scope and volume, and a stable evidence fingerprint. Record expected type, size, hash where justified, identity and link checks, keeper or reason no separate keeper is needed, provenance, usage and recovery evidence. Record unavailable fields as unknown. A pathname, date, matching hash, or previous status alone is insufficient.
- Link the original review, approved list, relevant manifest and digest, plan and digest, receipt and recovery record as applicable. Keep the original evidence immutable. Store only references that the record's access scope permits. A decision may cover a list only when its exact membership and mapping are bound to the approval.
- Search the authorized record for the latest explicit decision for the same evidence and scope, including later sessions and revocations. Use the latest applicable decision with its source and time. Do not promote a suggestion, silence, old exclusion, or a status label into approval. When decisions conflict or ordering cannot be established, leave the item pending confirmation.
- Re-review changed content, identity, path, root, keeper, usage, protection, recovery, membership, or operation. Mark the prior decision superseded or no longer applicable without erasing it. Changed plans, digests, expiration, consumed approvals, and interrupted operations require the applicable fresh plan and approval. Reuse an existing approval only when it explicitly covers the exact current valid operation.
- Before recording or acting, re-read the latest record and compare its evidence and revision with the reviewed version. If another session changed it, stop the conflicting update, reconcile both histories, and re-review. Use the existing record's locking or compare-and-update mechanism when available. If safe coordination is unavailable, report the conflict and keep the item pending. Do not overwrite another session's decision.

## Record template

Use these state values in the template: `pending-review`, `pending-confirmation`, `temporarily-retained`, `long-term-protected`, `archive-authorized`, `archived`, `linked-to-manual-deletion`, and `manually-deleted`.


Use the existing approved record format if available. The following template is for a local review record only and is not a CLI manifest or authorization. Fill only fields needed for the selected workflow. Keep unknown values explicit.

```yaml
entry_id: "<local-entry-id>"
revision: "<record-revision>"
previous_revision: "<prior-revision-or-none>"
state: "pending-review"
scope_ref: "<approved-scope-reference>"
source_ref: "<restricted-source-reference>"
destination_ref: "<restricted-destination-reference-or-not-applicable>"
evidence:
  fingerprint: "<reviewed-evidence-digest-or-unknown>"
  type: "<file-type-or-unknown>"
  bytes: "<verified-bytes-or-unknown>"
  sha256: "<verified-sha256-or-unknown>"
  identity_ref: "<identity-check-reference-or-unknown>"
  usage_ref: "<usage-evidence-reference-or-unknown>"
  keeper_ref: "<keeper-reference-or-not-applicable-or-unknown>"
  recovery_ref: "<recovery-reference-or-unknown>"
decision:
  reference: "<explicit-decision-reference-or-none>"
  recorded_at: "<timestamp-or-unknown>"
  scope_digest: "<approved-scope-digest-or-none>"
  reason: "<reason>"
  review_trigger: "<condition-or-none>"
operation:
  manifest_ref: "<manifest-reference-or-none>"
  plan_ref: "<plan-reference-or-none>"
  approval_digest: "<approved-digest-or-none>"
  receipt_ref: "<receipt-reference-or-none>"
  verification_ref: "<endpoint-verification-reference-or-none>"
  manual_binding_ref: "<manual-binding-reference-or-none>"
```

## Apply and verify

1. Select the current exact entry and compare its evidence, latest explicit decision, and any protection. Present unresolved entries for confirmation. Retention and protection never become action merely because a later review found them again.
2. For a proven private rebuildable item in a finished independent-build batch, use the ordinary mode; its one-time exact-summary confirmation and subsequent ordinary-status check do not create a formal recovery plan. For important non-rebuildable or interrupted material, use the existing formal CLI lifecycle below.
3. For a formal approved archive candidate, follow the [CLI lifecycle](cli-workflows.md#csv-import-and-archive-lifecycle). Import and reconciliation do not grant execution. Check the fresh plan, operation, digest, expiry, roots and mapping against explicit approval before executing. Keep supplements separate.
4. Preserve the actual receipt and recovery mapping. For each archived file, verify source absence and destination path, size, and hash. For restore, verify the reverse mapping and absence at the archive endpoint. Count both-present, both-missing, mismatched, unreadable, and protected items separately. Recheck keepers and records. An exit code or one endpoint alone is insufficient.
5. For manual cleanup, preserve the approved binding and the user's separate action and verification receipt. Only record manual deletion when the exact linked item and outcome are verified. If the receipt is missing or inconsistent, retain the linked state and report the uncertainty. Never run the manual confirmation for the user.
6. Record partial, interrupted, or conflicting outcomes without marking the whole batch complete. Reconcile original records and endpoints before any retry. Use a new approved plan when required. Preserve all prior receipts and the original decision history.
