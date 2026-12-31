"""Build a non-authorizing admission snapshot from an active history domain.

The independent policy pin and control ACL policy must come from the caller.
This adapter neither registers a batch nor dispatches a formal request.  The
formal runtime must revalidate the domain and registration at time of use.
"""
import ntpath

from .formal_engine import _digest
from .history_guard import HistorySelection, _policy, guard
from .history_loader import load
from .history_prepare import _acl_policy
from .independent_registry import Index


def admission(project_root, policy_pin, record_policy):
    """Return the four import admission fields after a complete read-only guard."""
    policy = load(project_root, policy_pin)
    state = ntpath.join(policy.project_root, ".local", "archive", "state")
    document, actual_pin = _policy(policy, state)
    controls = _acl_policy(record_policy)
    if actual_pin != policy_pin or _digest(controls) != policy.record_policy_digest:
        raise ValueError("independent_admission_mismatch")
    empty = Index(frozenset(), frozenset(), frozenset())
    with guard(state, HistorySelection(empty, policy, policy_pin)) as held:
        binding = held.binding()
        if (binding.get("stateRoot") != document["stateRoot"]
                or binding.get("stateIdentity") != list(policy.state_identity)
                or binding.get("policyDigest") != policy_pin
                or binding.get("historyDigest") != policy.history_digest
                or binding.get("recordPolicyDigest") != policy.record_policy_digest):
            raise ValueError("independent_admission_mismatch")
    value = {"projectRoot": document["projectRoot"],
             "stateIdentity": list(document["stateIdentity"]),
             "historyRoots": [{"path": path, "identity": list(identity)}
                              for path, identity in document["historyRoots"]],
             "historyDigest": document["historyDigest"],
             "protectedAliases": [list(row) for row in document["protectedAliases"]],
             "originalDigest": document["originalDigest"],
             "relocationMappings": [list(row) for row in document["relocationMappings"]],
             "recordPolicyDigest": document["recordPolicyDigest"]}
    return {"stateRoot": document["stateRoot"], "historyPolicy": value,
            "policyPin": policy_pin, "recordPolicy": controls}
