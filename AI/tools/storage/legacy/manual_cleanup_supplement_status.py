"""Read-only supplement list classification with an explicit receipt lease.

No candidate tree is opened here, and no receipt is read without a valid,
thread-bound lease for the existing manual-cleanup mutex.
"""
import contextlib
import hashlib
import json
import ntpath
import re
import sys
import threading

_HEX = re.compile(r"[0-9a-f]{64}\Z")
_CATEGORIES = {"candidate_root": "root_count", "original_empty": "empty_count",
               "file_ancestor": "file_ancestor_count", "obsolete_intermediate": "intermediate_count"}


class _ReceiptMismatch(ValueError):
    pass


class _ReceiptIncomplete(ValueError):
    pass


class _ReceiptLease:
    def __init__(self, core):
        self.core = core
        self.thread = threading.get_ident()
        self.active = True

    def valid(self, core):
        return (self.active and self.core is core and self.thread == threading.get_ident()
                and core.operation_lock_held() is True)


@contextlib.contextmanager
def receipt_read_lease(core, *, borrow_held=False):
    """Acquire the existing zero-wait lock once, or borrow it on this thread.

    A failed acquisition yields None and never authorizes receipt reads. Borrow
    is allowed only if the core confirms current-thread mutex ownership.
    """
    if type(borrow_held) is not bool:
        raise ValueError("Invalid lease mode")
    manager = None
    if borrow_held:
        if core.operation_lock_held() is not True:
            raise ValueError("The current thread does not hold the operation lock")
    else:
        try:
            manager = core.operation_lock()
            manager.__enter__()
        except (OSError, RuntimeError):
            yield None
            return
        try:
            acquired = core.operation_lock_held() is True
        except BaseException:
            manager.__exit__(*sys.exc_info())
            raise
        if not acquired:
            manager.__exit__(None, None, None)
            yield None
            return
    lease = _ReceiptLease(core)
    try:
        yield lease
    finally:
        lease.active = False
        if manager is not None:
            manager.__exit__(*sys.exc_info())


def _allowed(core, lease):
    return isinstance(lease, _ReceiptLease) and lease.valid(core)


def _hex(value):
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


def _fingerprint(core, inventory, file_status, dir_status, status, receipt_state, digest, counts):
    state = {"inventory": inventory, "file_status": file_status, "directory_status": dir_status,
             "status": status, "receipt_state": receipt_state, "plan_sha256": digest, "counts": counts}
    try:
        data = core.canonical(state)
    except (TypeError, ValueError, UnicodeError):
        data = b"invalid-supplement-status-input"
    return hashlib.sha256(data).hexdigest()


def _result(core, inventory, file_status, dir_status, status, receipt_state, *, digest=None, counts=None,
            retain_reason=None):
    if counts is None:
        counts = {name: 0 for name in _CATEGORIES.values()}
    result = {"supplement_status": status, "receipt_state": receipt_state,
              "plan_sha256": digest, **counts}
    result["fingerprint"] = _fingerprint(core, inventory, file_status, dir_status,
                                         status, receipt_state, digest, counts)
    if retain_reason:
        result["retain_reason"] = retain_reason
    return result


def _file_receipt(core, binding_path, binding, lease):
    if not _allowed(core, lease):
        raise PermissionError("Receipt lease required")
    fixed_path = ntpath.normcase(ntpath.normpath(ntpath.join(
        str(core.PROJECT), ".local", "preserved", "manual-retirement", "manual-v1.csv")))
    manifest_path = ntpath.normcase(ntpath.normpath(binding["manifest_path"]))
    if manifest_path == fixed_path:
        storage_root = str(core.PROJECT.parent / "technology-blog")
        if storage_root not in sys.path:
            sys.path.insert(0, storage_root)
        from AI.tools.storage.legacy import manual_cleanup_retirement as retirement
        from AI.tools.storage.legacy.manual_cleanup_retirement_combined import _binding_matches
        with retirement.hold_fixed_retirement_controls(core) as fixed:
            decision = retirement.read_decision_bytes(fixed["decision_bytes"], fixed["decision_sha256"])
            if (core.read_pin(binding) != binding["binding_sha256"] or
                    not _binding_matches(core, binding, decision["targets"], fixed["manifest_bytes"],
                                         fixed["manifest_path"]) or
                    binding["directories_path"] is not None or binding["directories_sha256"] is not None):
                raise ValueError("Retirement binding or pin differs")
            parsed = core.parse_manifest(fixed["manifest_bytes"])
            result = _file_receipt_parsed(core, binding_path, binding, lease, parsed, None, None)
            fixed.recheck()
            return result
    parsed, dirs, dirs_sha = core.load_manifest(binding["manifest_path"], binding["manifest_sha256"],
                                                binding["directories_sha256"])
    return _file_receipt_parsed(core, binding_path, binding, lease, parsed, dirs, dirs_sha)


def _file_receipt_parsed(core, binding_path, binding, lease, parsed, dirs, dirs_sha):
    if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"]
            or dirs != binding["directories_path"] or dirs_sha != binding["directories_sha256"]):
        raise ValueError("Original manifest differs from binding")
    local = str(core.receipt_path(binding_path))
    old = binding["legacy_receipt"]
    paths = [path for path in (local, old) if path and core.exists_checked(path)]
    if not paths or (old and local in paths and old not in paths):
        raise _ReceiptIncomplete("Original file receipt is missing")
    records = []
    for path in paths:
        if not _allowed(core, lease):
            raise PermissionError("Receipt lease expired")
        records.append(core.read_control(path))
    if len(records) == 2 and records[0] != records[1]:
        raise _ReceiptMismatch("Legacy receipt copies differ")
    data = records[0]
    if not data.endswith(b"\n"):
        raise _ReceiptIncomplete("Incomplete file receipt")
    try:
        events = [json.loads(line) for line in data.splitlines()]
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid file receipt") from exc
    rows = core.ordered_rows(parsed)
    if not all(isinstance(x, dict) for x in events):
        raise _ReceiptMismatch("File receipt event is invalid")
    if any(event.get("event") == "interrupted" for event in events):
        raise _ReceiptIncomplete("File receipt was interrupted")
    if len(events) != 2 * len(rows) + 2:
        raise _ReceiptIncomplete("File receipt length is incomplete")
    first, last = events[0], events[-1]
    if (first.get("event") != "start" or first.get("manifest_sha256") != binding["manifest_sha256"]
            or first.get("count") != len(rows)):
        raise _ReceiptMismatch("File receipt start differs from binding")
    associate = first.get("binding_sha256")
    if associate is None:
        if not old or paths != [old]:
            raise _ReceiptMismatch("File receipt binding is missing")
    elif associate != binding["binding_sha256"] or (old and len(paths) != 2):
        raise _ReceiptMismatch("File receipt binding differs")
    for index, row in enumerate(rows):
        intent, success = events[2 * index + 1:2 * index + 3]
        if (intent.get("event") != "intent" or
                (intent.get("path"), intent.get("size"), intent.get("sha256")) !=
                (row["path"], row["size"], row["sha256"]) or
                success.get("event") != "success" or success.get("path") != row["path"]):
            raise _ReceiptMismatch("File receipt is out of order or does not match the manifest")
    if last.get("event") != "complete" or last.get("count") != len(rows):
        raise _ReceiptIncomplete("File receipt did not complete")
    return hashlib.sha256(data).hexdigest()


def _parse_directory_receipt(flow, data, digest, items, key):
    if not data.endswith(b"\n"):
        raise _ReceiptIncomplete("Directory receipt has an incomplete line")
    try:
        events = [json.loads(line) for line in data.splitlines()]
    except (UnicodeError, ValueError) as exc:
        raise _ReceiptMismatch("Directory receipt is invalid") from exc
    if not all(isinstance(event, dict) for event in events):
        raise _ReceiptMismatch("Directory receipt event is invalid")
    if (not events or any(event.get("event") == "interrupted" for event in events)
            or events[-1].get("event") != "complete"):
        raise _ReceiptIncomplete("Directory receipt did not complete")
    try:
        return flow.parse_directory_receipt(data, digest, items, key)
    except (ValueError, TypeError, KeyError) as exc:
        raise _ReceiptMismatch("Directory receipt differs from plan") from exc


def _v1_receipt(core, binding, source, digest, file_sha, lease):
    if not _allowed(core, lease):
        raise PermissionError("Receipt lease required")
    _, flow, _ = core.directory_services()
    core.multi_refresh_plan_names(binding, digest)
    v1, paths = flow.load_exact_plan(core, binding, digest)
    flow.read_directory_pin(core, binding, digest)
    platform = v1["platform_plan"]
    if (platform.get("version") != 1 or platform.get("binding_sha256") != binding["binding_sha256"]
            or platform.get("requires_completed_file_receipt") is not True
            or platform.get("mode") not in ("future", "completed")
            or not isinstance(platform.get("items"), list)):
        raise ValueError("Original directory plan is invalid")
    if platform["mode"] == "completed" and v1.get("file_receipt_sha256") != file_sha:
        raise _ReceiptMismatch("Original directory plan file receipt differs")
    if platform["mode"] == "future" and v1.get("file_receipt_sha256") is not None:
        raise ValueError("Original future plan has a historical receipt")
    prefix = "directory-receipt-" + flow.batch_identity(binding) + "-"
    names = core.control_pattern_names(str(core.VERIFY), prefix + "*")
    if names != {paths["receipt"].name.casefold()}:
        raise ValueError("Original directory receipt is missing or ambiguous")
    if not _allowed(core, lease):
        raise PermissionError("Receipt lease expired")
    data = core.read_control(str(paths["receipt"]))
    _parse_directory_receipt(flow, data, digest, platform["items"], core.key)
    actual = hashlib.sha256(data).hexdigest()
    if source["mode"] == "verified" and source.get("v1_receipt_sha256") != actual:
        raise _ReceiptMismatch("Original directory receipt differs from supplement plan")
    return actual


def _v1_names(core, binding, inventory):
    if not isinstance(inventory, dict):
        raise ValueError("Original directory control inventory is unavailable")
    plans, recoveries = inventory.get("plan", []), inventory.get("recovery", [])
    pins = inventory.get("pin")
    if pins is None:
        pins = core.directory_pin_inventory(binding, {})
    for values in (plans, recoveries, pins):
        if (not isinstance(values, list) or len(values) != len(set(values)) or
                len(values) > 1 or any(not _hex(value) for value in values)):
            raise ValueError("Original directory control names are invalid")
    if plans != recoveries or plans != pins:
        raise ValueError("Original directory controls are incomplete")
    return plans


def _unplanned_receipt_state(core, binding_path, binding, file_status, dir_status, v1_inventory, lease):
    """Classify original receipts structurally without a supplement plan."""
    if "unknown" in (file_status, dir_status):
        return "unknown"
    if file_status == "absent" and dir_status == "absent":
        return "none"
    if not _allowed(core, lease):
        return "pending"
    if file_status != "present":
        return "incomplete"
    try:
        file_sha = _file_receipt(core, binding_path, binding, lease)
        plans = _v1_names(core, binding, v1_inventory)
        if dir_status == "present":
            if len(plans) != 1:
                return "unknown"
            _v1_receipt(core, binding, {"mode": "future"}, plans[0], file_sha, lease)
        elif plans:
            return "pending"
        return "recorded"
    except PermissionError:
        return "pending"
    except OSError:
        return "unknown"
    except _ReceiptIncomplete:
        return "incomplete"
    except (RuntimeError, ValueError, UnicodeError, TypeError, KeyError, AttributeError):
        return "unknown"


def _retained_root_count(core, binding, plan):
    roots = [core.key(core.valid_path(path)) for path in binding["candidate_roots"]]
    scope = plan["scope"]
    if not isinstance(scope, list) or not scope:
        raise ValueError("Reviewed scope is missing")
    selected = []
    for item in scope:
        if (not isinstance(item, dict) or set(item) != {"root", "container", "allow_root"}
                or type(item["allow_root"]) is not bool):
            raise ValueError("Invalid reviewed scope")
        selected.append(core.key(core.valid_path(item["root"])))
        core.valid_path(item["container"])
    if (not roots or len(roots) != len(set(roots)) or len(selected) != len(set(selected))
            or not set(selected).issubset(roots)):
        raise ValueError("Reviewed root subset does not match binding")
    root_set = set(roots)
    for root in root_set:
        parent = ntpath.dirname(root)
        while parent != root:
            if parent in root_set:
                raise ValueError("Registered roots overlap")
            root, parent = parent, ntpath.dirname(parent)
    retained = root_set - set(selected)
    extras = plan.get("explicit_intermediates")
    if not isinstance(extras, list):
        raise ValueError("Intermediate scope is unavailable")
    if retained and (plan["source"]["mode"] != "verified" or extras):
        raise ValueError("Retained roots require verified history without intermediates")
    return len(retained)


def summarize(core, binding_path, binding, file_status, dir_status, v1_status, v1_digest,
              v1_inventory, supplement_inventory, *, receipt_lease=None):
    """Classify one batch from exact controls; no candidate or keeper tree reads.

    A residual is an observation of complete control records, not a filesystem
    verification or authorization to execute a disposition.
    """
    inventory = supplement_inventory if isinstance(supplement_inventory, dict) else {"unknown": True}
    state = "pending" if "present" in (file_status, dir_status) else "none"
    if "unknown" in (file_status, dir_status):
        state = "unknown"
    raw_receipts = inventory.get("receipt", [])
    has_receipt = isinstance(raw_receipts, list) and bool(raw_receipts)
    def result(status, receipt_state, **kwargs):
        if has_receipt:
            status = "receipted"
            kwargs.pop("counts", None)
        return _result(core, inventory, file_status, dir_status, status, receipt_state, **kwargs)
    try:
        if file_status not in ("absent", "present", "unknown") or dir_status not in ("absent", "present", "unknown"):
            return result("blocked", "unknown")
        records = {}
        for kind in ("plan", "recovery", "pin", "receipt"):
            values = inventory.get(kind, [])
            if not isinstance(values, list) or len(values) != len(set(values)) or any(not _hex(x) for x in values):
                return result("blocked", "unknown")
            records[kind] = values
        has_receipt = bool(records["receipt"])
        if inventory.get("unknown") or file_status == "unknown" or dir_status == "unknown":
            return result("receipted" if has_receipt else "blocked", "unknown")
        if not any(records.values()):
            state = _unplanned_receipt_state(core, binding_path, binding, file_status, dir_status,
                                             v1_inventory, receipt_lease)
            return result("none", state)
        if (len(records["plan"]) != 1 or records["recovery"] != records["plan"]
                or records["pin"] != records["plan"] or len(records["receipt"]) > 1
                or (records["receipt"] and records["receipt"] != records["plan"])):
            return result("receipted" if has_receipt else "blocked", "unknown" if has_receipt else state)
        digest = records["plan"][0]
        engine = core.supplement_engine_ready()
        loaded = engine.load_plan(core, binding, plan_sha256=digest)
        plan, paths = loaded["plan"], loaded["paths"]
        if core.read_pin(binding) != binding["binding_sha256"]:
            return result("blocked", state)
        if core.read_control(paths["pin"]) != engine.canonical(engine._pin_value(binding, digest)) + b"\n":
            return result("blocked", state)
        counts = {name: 0 for name in _CATEGORIES.values()}
        seen = set()
        items = plan.get("items")
        if not isinstance(items, list) or not items:
            return result("blocked", state)
        for item in items:
            category = item.get("category") if isinstance(item, dict) else None
            if category not in _CATEGORIES or not isinstance(item.get("path"), str):
                return result("blocked", state)
            path = core.key(core.valid_path(item["path"]))
            if path in seen:
                return result("blocked", state)
            seen.add(path)
            counts[_CATEGORIES[category]] += 1
        source = plan.get("source")
        if not isinstance(source, dict) or set(source) != {
                "mode", "file_receipt_sha256", "v1_plan_sha256", "v1_receipt_sha256"}:
            return result("blocked", state)
        if source["mode"] not in ("future", "verified"):
            return result("blocked", state)
        retained_count = _retained_root_count(core, binding, plan)
        for field in ("file_receipt_sha256", "v1_plan_sha256", "v1_receipt_sha256"):
            if source[field] is not None and not _hex(source[field]):
                return result("blocked", state)
        plans = _v1_names(core, binding, v1_inventory)
        expected_v1 = source["v1_plan_sha256"]
        if plans != ([] if expected_v1 is None else [expected_v1]):
            return result("blocked", state)
        if source["mode"] == "future" and (source["file_receipt_sha256"] is not None
                                             or source["v1_receipt_sha256"] is not None):
            return result("blocked", state)
        has_supplement_receipt = bool(records["receipt"])
        if has_supplement_receipt and not _allowed(core, receipt_lease):
            # A receipt is verification-only; never read it while the mutex is busy.
            return result("receipted", "pending", digest=digest)
        if file_status == "absent":
            if has_supplement_receipt:
                return result("receipted", "incomplete", digest=digest)
            if (source["mode"] != "future" or dir_status != "absent" or
                    (expected_v1 is None and v1_status != "none") or
                    (expected_v1 is not None and (v1_status != "ready" or v1_digest != expected_v1))):
                return result("blocked", state)
            return result("future", "none", digest=digest, counts=counts)
        if file_status != "present" or not _allowed(core, receipt_lease):
            return result("blocked", "pending")
        receipt_status = "receipted" if has_supplement_receipt else "blocked"
        try:
            file_sha = _file_receipt(core, binding_path, binding, receipt_lease)
            if source["mode"] == "verified" and source["file_receipt_sha256"] != file_sha:
                return result(receipt_status, "unknown", digest=digest if has_supplement_receipt else None)
            if expected_v1 is None:
                if dir_status != "absent" or source["v1_receipt_sha256"] is not None:
                    return result(receipt_status, "unknown", digest=digest if has_supplement_receipt else None)
            else:
                if dir_status != "present":
                    return result(receipt_status, "pending", digest=digest if has_supplement_receipt else None)
                _v1_receipt(core, binding, source, expected_v1, file_sha, receipt_lease)
            if has_supplement_receipt:
                if not _allowed(core, receipt_lease):
                    raise PermissionError("Receipt lease expired")
                _, flow, _ = core.directory_services()
                data = core.read_control(str(paths["receipt"]))
                _parse_directory_receipt(flow, data, digest, items, core.key)
                return result("receipted", "recorded", digest=digest)
        except PermissionError:
            return result(receipt_status, "pending", digest=digest if has_supplement_receipt else None)
        except OSError:
            return result(receipt_status, "unknown", digest=digest if has_supplement_receipt else None)
        except _ReceiptIncomplete:
            return result(receipt_status, "incomplete", digest=digest if has_supplement_receipt else None)
        except (ValueError, KeyError, TypeError, UnicodeError):
            return result(receipt_status, "unknown", digest=digest if has_supplement_receipt else None)
        reason = ("\u53d7\u4fdd\u62a4\u800c\u4fdd\u7559\u7684\u6839\uff1a" + str(retained_count)
                  if retained_count else None)
        return result("residual", "recorded", digest=digest, counts=counts, retain_reason=reason)
    except PermissionError:
        return result("blocked", "pending")
    except (OSError, RuntimeError, ValueError, UnicodeError, TypeError, KeyError, AttributeError):
        return result("blocked", "unknown")
