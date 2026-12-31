"""Load a fixed history anchor only with an independently supplied pin."""
import json
import ntpath
import re

from .history_guard import HistoryPolicy, HistoryRoot, _policy
from .independent_windows import pinned_directory_chain, pinned_json


def load(project_root, policy_pin):
    if (not isinstance(project_root, str)
            or ntpath.normcase(ntpath.normpath(project_root)) != r"f:\code\go-tool"
            or not isinstance(policy_pin, str)
            or not re.fullmatch(r"[0-9a-f]{64}", policy_pin)):
        raise ValueError("independent_history_pin_required")
    state = ntpath.join(project_root, ".local", "archive", "state")
    directory = ntpath.join(project_root, ".local", "archive", "history")
    with pinned_directory_chain(directory), pinned_json(ntpath.join(directory, "history-policy-anchor.json"), 16 * 1024 * 1024) as anchor:
        if (not isinstance(anchor, dict) or set(anchor) != {"schemaVersion", "policyDigest", "policy"}
                or type(anchor["schemaVersion"]) is not int or anchor["schemaVersion"] != 1
                or anchor["policyDigest"] != policy_pin):
            raise ValueError("independent_history_anchor_mismatch")
        document = anchor["policy"]
        required = {"projectRoot", "stateRoot", "stateIdentity", "historyRoots", "historyDigest", "protectedAliases", "originalDigest", "relocationMappings"}
        if not isinstance(document, dict) or set(document) not in (required, required | {"recordPolicyDigest"}):
            raise ValueError("invalid_history_policy")
        try:
            policy = HistoryPolicy(project_root=document["projectRoot"], state_identity=tuple(document["stateIdentity"]),
                history_roots=tuple(HistoryRoot(path=row[0], identity=tuple(row[1])) for row in document["historyRoots"]),
                history_digest=document["historyDigest"], protected_aliases=tuple(tuple(row) for row in document["protectedAliases"]),
                original_digest=document["originalDigest"], relocation_mappings=tuple(tuple(row) for row in document["relocationMappings"]),
                record_policy_digest=document.get("recordPolicyDigest", ""))
            normalized, digest = _policy(policy, state)
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("invalid_history_policy") from error
        if digest != policy_pin or document != json.loads(json.dumps(normalized)):
            raise ValueError("independent_history_anchor_mismatch")
        if not policy.record_policy_digest:
            raise ValueError("record_policy_pin_required")
        return policy
