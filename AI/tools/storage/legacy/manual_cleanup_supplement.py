"""Versioned control primitives for independently reviewed directory supplements.

No operation in this module authorizes or performs deletion by itself.
"""
import hashlib
import json
import ntpath
import re


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def control_stem(binding, plan_sha256):
    if not isinstance(plan_sha256, str) or len(plan_sha256) != 64 or any(
            c not in "0123456789abcdef" for c in plan_sha256):
        raise ValueError("An exact lowercase plan SHA-256 is required")
    identity = digest([binding["session"], binding["batch"], binding["binding_sha256"]])
    return identity + "-" + plan_sha256


def exact_control_paths(core, binding, plan_sha256):
    stem = control_stem(binding, plan_sha256)
    control_root = core.PROJECT / ".local" / "preserved" / "manual-cleanup-supplements"
    return {"plan": control_root / ("directory-supplement-plan-" + stem + ".json"),
            "recovery": control_root / ("directory-supplement-recovery-" + stem + ".json"),
            "receipt": control_root / ("directory-supplement-receipt-" + stem + ".jsonl"),
            "pin": ntpath.join(ntpath.dirname(binding["manifest_path"]),
                               "directory-supplement-pin-" + stem + ".json")}

# This grammar is only a first boundary. Each exact container and root must
# additionally be independently reviewed and bound into the supplement plan.
_CONTAINER_PATTERN = re.compile(
    r"(?i)f:\\tmp\\go-tool-archive(?:-20261121|-gewu-[a-f0-9]{8}|"
    r"-[a-f0-9]{8}-[0-9]{8}-wb-[a-f0-9]{32})?\Z"
)
_WB_NAME = re.compile(r"(?i)wb-[a-f0-9]{32}\Z")
_OUTER_WB_NAME = re.compile(
    r"(?i)go-tool-archive-[a-f0-9]{8}-[0-9]{8}-wb-[a-f0-9]{32}\Z"
)
_EXACT_WB_CONTAINER = r"F:\tmp\go-tool-archive-wb-01a2c007-20261229"
_EXACT_WB_MANIFEST_SHA256 = "b5738e5a9fa83a1cb56abcd9d888e5c9b5c0af157d8d7f2aecfe14439011f609"
_EXACT_WB_BINDING_SHA256 = "25ad69132f790dd04aad19514770124f42b978bd94875ba781c65f0f764224ea"


def reviewed_root(core, binding, root, container, *, _root_keys=None):
    """Check one explicitly reviewed root and container; this is not approval.

    The caller must first verify the independently pinned binding, exact
    selected policy and source evidence. Container and root are copied into
    the signed supplement, not accepted by pattern alone as authorization.
    """
    root = core.valid_path(root)
    container = core.valid_path(container)
    key, container_key = core.key(root), core.key(container)
    if _root_keys is None:
        roots = [core.key(p) for p in binding["candidate_roots"]]
        if len(roots) != len(set(roots)):
            raise ValueError("Original root registration is ambiguous")
        _root_keys = set(roots)
    if key not in _root_keys:
        raise ValueError("Root is not uniquely registered by the original binding")
    parts = key.split(ntpath.sep)
    if any((part.startswith("candidate-") and "commit-review" in part) or
           part.startswith("fund-balance-candidate-") for part in parts):
        raise ValueError("Registered historical worktree scope is protected")
    dated = {core.key(p) for p in core.DATED_ARCHIVE_ROOTS}
    if container_key == core.key(_EXACT_WB_CONTAINER):
        expected_root = core.key(ntpath.join(_EXACT_WB_CONTAINER, "gocache"))
        if (key != expected_root or _root_keys != {expected_root} or
                binding.get("batch") != "f-wb-20261229-gocache" or
                binding.get("manifest_sha256") != _EXACT_WB_MANIFEST_SHA256 or
                binding.get("binding_sha256") != _EXACT_WB_BINDING_SHA256 or
                binding.get("count") != 3766 or binding.get("logical_bytes") != 514195508):
            raise ValueError("Historical workbench cache binding does not match reviewed scope")
        return container, True
    if container_key not in dated and not _CONTAINER_PATTERN.fullmatch(container):
        raise ValueError("Container is outside reviewed historical archive shapes")
    if key != container_key and not core.under(root, container):
        raise ValueError("Root is outside the selected historical container")
    wb = bool(_WB_NAME.fullmatch(ntpath.basename(root)) or
              _OUTER_WB_NAME.fullmatch(ntpath.basename(root)))
    if container_key == core.key(core.DATED_ARCHIVE_ROOTS[2]):
        if not (core.under(root, container) and
                core.dated_cache_candidate(ntpath.join(root, "index"), root)):
            raise ValueError("Education root is outside reviewed cache shapes")
    elif container_key == core.key(core.DATED_ARCHIVE_ROOTS[0]):
        if key not in {core.key(p) for p in core.GO_CACHE_ROOTS}:
            raise ValueError("Dated Go root is outside reviewed cache shapes")
    elif container_key == core.key(core.DATED_ARCHIVE_ROOTS[1]):
        if key not in {core.key(path) for path in core.MINI_NODE_CACHE_ROOTS}:
            raise ValueError("Dated mini-game root is outside reviewed Node cache roots")
    elif not wb and ntpath.basename(root).casefold() not in (
            "cache", "gocache", "go-cache", "codex-go-cache"):
        raise ValueError("Root is not a reviewed cache or workbench shape")
    return container, key != container_key


def eligible_subdirectory(core, binding, root, container, path):
    """Apply only lexical scope; caller still verifies all signed evidence."""
    _, allow_root = reviewed_root(core, binding, root, container)
    return _eligible_inside(core, root, path, allow_root)


def _eligible_inside(core, root, path, allow_root):
    root, path = core.key(root), core.key(core.valid_path(path))
    if path == root:
        return allow_root
    if not core.under(path, root):
        return False
    if (_WB_NAME.fullmatch(ntpath.basename(root)) or
            _OUTER_WB_NAME.fullmatch(ntpath.basename(root))):
        if ntpath.relpath(path, root).split(ntpath.sep)[0] not in ("gocache", "tmp"):
            return False
    try:
        core.candidate_path(path, root, directory=True)
        return True
    except (ValueError, RuntimeError):
        return False


def summarize_controls(inventory):
    """Classify control *names* without reading a potentially active receipt.

    Inventory is a freshly scanned mapping of digest lists for plan, recovery,
    pin and receipt, plus file_receipt_status and v1_status. A prospective
    result is never authorization and must be fully checked under the lock.
    """
    blocked = {"status": "blocked", "plan_sha256": None,
               "directory_count": None, "needs_full_verification": True}
    try:
        fields = ("plan", "recovery", "pin", "receipt")
        values = {name: inventory[name] for name in fields}
        for entries in values.values():
            if not isinstance(entries, (tuple, list)) or len(entries) != len(set(entries)):
                return blocked
            if any(not isinstance(d, str) or len(d) != 64 or any(
                    c not in "0123456789abcdef" for c in d) for d in entries):
                return blocked
        if values["receipt"]:
            return {**blocked, "status": "receipt_present"}
        if not any(values.values()):
            return {**blocked, "status": "none"}
        if any(len(values[field]) != 1 for field in fields[:3]):
            return blocked
        plan = values["plan"][0]
        if values["recovery"] != [plan] and tuple(values["recovery"]) != (plan,):
            return blocked
        if values["pin"] != [plan] and tuple(values["pin"]) != (plan,):
            return blocked
        file_state, v1_state = inventory["file_receipt_status"], inventory["v1_status"]
        if file_state == "absent" and v1_state in ("none", "future_signed"):
            status = "future_pending_verify"
        elif file_state == "present" and v1_state in ("none", "complete"):
            status = "residual_pending_verify"
        else:
            return blocked
        return {**blocked, "status": status, "plan_sha256": plan}
    except (KeyError, TypeError, ValueError):
        return blocked


def _retained_roots(core, binding, scope):
    original = [core.key(core.valid_path(root)) for root in binding["candidate_roots"]]
    selected = [core.key(core.valid_path(item["root"])) for item in scope]
    roots = set(original)
    if (not original or len(original) != len(roots) or not selected
            or len(selected) != len(set(selected)) or not set(selected).issubset(roots)):
        raise ValueError("Reviewed scopes do not form a valid root subset")
    for root in roots:
        parent = ntpath.dirname(root)
        while parent != root:
            if parent in roots:
                raise ValueError("Registered roots overlap")
            root, parent = parent, ntpath.dirname(parent)
    return roots - set(selected)


def _require_retained_policy(core, binding, scope, mode, extras):
    retained = _retained_roots(core, binding, scope)
    if retained and (mode != "verified" or extras):
        raise ValueError("Retained roots require verified history and no intermediate directories")
    return retained


def build_context(core, platform, binding_path, binding, parsed, protected_paths, *,
                  requested_mode, reviewed_scopes, _group_protection=None):
    """Verify the original source before constructing a supplement context.

    Caller holds the existing non-reentrant operation lock. This performs no
    writes and is only valid before any supplement disposition. The explicit
    scope is a sequence of (registered root, reviewed container) pairs.
    """
    binding_path = core.Path(binding_path)
    if requested_mode not in ("future", "verified"):
        raise ValueError("An explicit future or verified source is required")
    if core.load_binding(binding_path) != binding:
        raise ValueError("Original binding changed")
    if core.binding_digest(binding) != binding["binding_sha256"]:
        raise ValueError("Original binding digest mismatch")
    manifest, dirs_path, dirs_sha = core.load_manifest(
        binding["manifest_path"], binding["manifest_sha256"], binding["directories_sha256"])
    if (manifest != parsed or manifest["schema"] != binding["schema"] or
            len(manifest["rows"]) != binding["count"] or
            dirs_path != binding["directories_path"] or dirs_sha != binding["directories_sha256"]):
        raise ValueError("Original manifest does not match its binding")
    if core.read_pin(binding) != binding["binding_sha256"]:
        raise ValueError("Original independent file pin mismatch")
    if binding.get("legacy_script") and core.legacy_gate(
            binding["manifest_path"], binding["manifest_sha256"]) != (
            binding["legacy_script"], binding["legacy_script_sha256"], binding["legacy_receipt"]):
        raise ValueError("Legacy gate changed")
    if not isinstance(reviewed_scopes, (tuple, list)) or not reviewed_scopes:
        raise ValueError("At least one exact reviewed scope is required")
    scope, seen = [], set()
    original_roots = [core.key(root) for root in binding["candidate_roots"]]
    if len(original_roots) != len(set(original_roots)):
        raise ValueError("Original root registration is ambiguous")
    root_keys = set(original_roots)
    for pair in reviewed_scopes:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("Invalid reviewed root and container pair")
        root, container = pair
        checked_container, allow_root = reviewed_root(core, binding, root, container, _root_keys=root_keys)
        root_key = core.key(root)
        if root_key in seen:
            raise ValueError("Duplicate reviewed root")
        seen.add(root_key)
        scope.append({"root": root_key, "container": core.key(checked_container),
                      "allow_root": allow_root})
    scope.sort(key=lambda item: item["root"])
    _require_retained_policy(core, binding, scope, requested_mode, ())
    _, flow, _ = core.directory_services()
    independent = (flow.protected_paths(core, binding_path, binding) if _group_protection is None
                   else _group_protection.paths(binding_path, binding))
    valid_key = (lambda p: core.key(core.valid_path(p))) if _group_protection is None else _group_protection.valid_key
    protected = {core.key(p) for p in independent}
    protected.update(valid_key(p) for p in (
        r"F:\code\go-tool", r"F:\code\mini-game", r"H:\code\education_project"))
    protected.update(valid_key(p) for p in protected_paths)
    if not protected:
        raise ValueError("A complete protection index is required")
    protected = tuple(sorted(protected))
    file_exists = core.receipt_exists(binding_path, binding)
    directory_exists = flow.any_directory_receipt(core, binding)
    if requested_mode == "future" and (file_exists or directory_exists):
        raise ValueError("Future source has an existing receipt")
    if requested_mode == "verified" and not file_exists:
        raise ValueError("Historical file receipt is missing")
    v1_digest = None
    v1_plan = None
    v1_receipt_sha256 = None
    if directory_exists:
        if requested_mode != "verified":
            raise ValueError("A directory attempt already exists")
        result = flow.verify_directory_result(core, platform, binding_path, binding, parsed,
                                              protected=protected)
        if result != 0:
            raise ValueError("Original directory result did not verify")
        prefix = "directory-receipt-" + flow.batch_identity(binding) + "-"
        matches = list(core.VERIFY.glob(prefix + "*.jsonl"))
        if len(matches) != 1:
            raise ValueError("Expected exactly one complete directory receipt")
        v1_digest = matches[0].name[len(prefix):-len(".jsonl")]
        v1_plan, _ = flow.load_exact_plan(core, binding, v1_digest)
        v1_receipt_sha256 = hashlib.sha256(core.read_control(str(matches[0]))).hexdigest()
    else:
        guard = core.Guard()
        try:
            observed, missing = core.snapshot(parsed, guard, partial=file_exists)
            core.compare_snapshot(binding["snapshot"], observed, missing)
            if file_exists and not core.inspect_receipts(binding_path, binding, parsed, missing):
                raise ValueError("Historical file receipt is not complete")
        finally:
            guard.close()
        _, plans = core.multi_control_inventory()
        choice = core.multi_load_directory_plan(binding, plans, {})
        if choice is not None:
            if file_exists:
                raise ValueError("Unclosed original directory plan requires reconciliation")
            v1_digest, v1_plan, _ = choice
            platform.verify_plan(v1_plan["platform_plan"], binding, parsed, protected, "preview_future")
    file_receipt_sha256 = None
    if file_exists:
        source = str(core.receipt_path(binding_path))
        if not core.exists_checked(source):
            source = binding["legacy_receipt"]
        file_receipt_sha256 = hashlib.sha256(core.read_control(source)).hexdigest()
    return {"binding_path": binding_path, "binding": binding, "parsed": parsed,
            "scope": scope, "protected_paths": protected, "v1_plan": v1_plan,
            "source": {"mode": requested_mode,
                       "file_receipt_sha256": file_receipt_sha256,
                       "v1_plan_sha256": v1_digest,
                       "v1_receipt_sha256": v1_receipt_sha256}}


def derive_items(core, platform, ctx, *, extra_dirs=()):
    """Derive bounded A/B and candidate-file ancestor items from the binding.

    This is a pure membership calculation. It does not read metadata or make a
    plan valid for signing. Explicit C directories require separate evidence.
    """
    binding, parsed = ctx["binding"], ctx["parsed"]
    snapshot = binding["snapshot"]
    files = {core.key(p) for p in binding["candidate_paths"]}
    if files != {core.key(row["path"]) for row in parsed["rows"]}:
        raise ValueError("Original candidate file set changed")
    directories = {core.key(p) for p in snapshot["directories"]}
    scopes = {item["root"]: item for item in ctx["scope"]}
    if len(scopes) != len(ctx["scope"]) or not set(scopes).issubset(directories):
        raise ValueError("Reviewed roots are missing or duplicated")
    roots = [core.key(root) for root in binding["candidate_roots"]]
    if len(roots) != len(set(roots)):
        raise ValueError("Original root registration is ambiguous")
    root_keys = set(roots)
    for root, scope in scopes.items():
        _, allowed = reviewed_root(core, binding, root, scope["container"], _root_keys=root_keys)
        if allowed != scope["allow_root"]:
            raise ValueError("Reviewed root disposition changed")
    protected = platform._protected_index(ctx["protected_paths"])
    v1 = ctx.get("v1_plan")
    prior = set()
    if v1 is not None:
        values = v1["platform_plan"]["items"]
        prior = {core.key(item["path"]) for item in values}
        if len(prior) != len(values) or not prior.issubset(directories):
            raise ValueError("Original directory plan has invalid identities")
    children, direct_files, owner = {}, {}, {}
    for path in directories:
        current = path
        while current not in scopes:
            parent = ntpath.dirname(current)
            if parent == current:
                current = None
                break
            current = parent
        if current is not None:
            owner[path] = current
            if path != current:
                children.setdefault(ntpath.dirname(path), set()).add(path)
    for root in scopes:
        for path in snapshot["root_files"][root]:
            path = core.key(path)
            if not core.under(path, root):
                raise ValueError("Bound file is outside its original root")
            direct_files.setdefault(ntpath.dirname(path), set()).add(path)
    file_ancestors = set()
    for path in files:
        current = ntpath.dirname(path)
        while current in owner:
            file_ancestors.add(current)
            if current == owner[current]:
                break
            current = ntpath.dirname(current)
    extra = [core.key(core.valid_path(path)) for path in extra_dirs]
    if len(extra) != len(set(extra)):
        raise ValueError("Duplicate explicit intermediate directory")
    for path in extra:
        if _forbidden_intermediate(core, path):
            raise ValueError("Explicit intermediate is a protected container or control")
        if path not in owner or path == owner[path]:
            raise ValueError("Explicit intermediate must be inside a reviewed root")
        root = owner[path]
        if not _eligible_inside(core, root, path, scopes[root]["allow_root"]):
            raise ValueError("Explicit intermediate is outside reviewed cache shape")
    extra = set(extra)
    selected, items = set(), []
    ordered = sorted(owner, key=lambda p: (-p.count(ntpath.sep), p))
    for path in ordered:
        root = owner[path]
        scope = scopes[root]
        if path in prior or platform._protected(path, protected):
            continue
        if not _eligible_inside(core, root, path, scope["allow_root"]):
            continue
        own_files = direct_files.get(path, set())
        own_children = children.get(path, set())
        if not own_files.issubset(files) or any(child not in selected and child not in prior for child in own_children):
            continue
        if path == root:
            category = "candidate_root"
        elif not own_files and not own_children:
            category = "original_empty"
        elif path in file_ancestors:
            category = "file_ancestor"
        elif path in extra:
            category = "obsolete_intermediate"
        else:
            # Empty intermediate parents require an explicit reviewed C item.
            continue
        selected.add(path)
        items.append({"root": root, "container": scope["container"], "path": path,
                      "category": category, "file_dependencies": sorted(own_files),
                      "directory_dependencies": sorted(own_children)})
    if not extra.issubset(selected):
        raise ValueError("Explicit intermediate is protected or has unapproved contents")
    return items


def _capture_item(core, platform, ctx, item):
    """Read one directory and its direct entries while holding its path chain."""
    path = item["path"]
    identities = ctx["binding"]["snapshot"]["directories"]
    ancestors = {}
    parent = ntpath.dirname(path)
    while True:
        if parent not in identities:
            raise ValueError("Missing bound ancestor identity")
        ancestors[parent] = identities[parent]
        next_parent = ntpath.dirname(parent)
        if next_parent == parent:
            break
        parent = next_parent
    guard = core.Guard()
    handle = None
    try:
        guard.directory(ntpath.dirname(path))
        for ancestor, identity in ancestors.items():
            actual = guard.dirs.get(ancestor)
            if actual is None or list(core.get_info(actual, True)[:2]) != identity:
                raise ValueError("Ancestor identity changed")
        handle, info = platform._open(path)
        before = platform._metadata(handle, info)
        if before["identity"] != identities.get(path):
            raise ValueError("Directory identity changed")
        members = []
        seen = set()
        with core.os.scandir(core.extended(path)) as entries:
            for entry in entries:
                child = core.key(core.valid_path(ntpath.join(path, entry.name)))
                if child in seen or ntpath.dirname(child) != path:
                    raise ValueError("Ambiguous direct directory entry")
                seen.add(child)
                stat = entry.stat(follow_symlinks=False)
                if getattr(stat, "st_file_attributes", 0) & core.REPARSE:
                    raise ValueError("Reparse point in direct directory contents")
                is_dir = entry.is_dir(follow_symlinks=False)
                if not is_dir and not entry.is_file(follow_symlinks=False):
                    raise ValueError("Unsupported direct directory entry")
                child_handle, child_info = core.open_handle(child, directory=is_dir)
                try:
                    bound = identities.get(child) if is_dir else ctx["binding"]["snapshot"]["files"].get(child)
                    if bound is None or list(child_info[:2]) != bound[:2]:
                        raise ValueError("Direct child identity is not bound")
                finally:
                    if not core.K.CloseHandle(child_handle):
                        raise RuntimeError("Could not close direct child handle")
                members.append({"path": child, "kind": "directory" if is_dir else "file",
                                "identity": list(child_info[:2])})
        latest = core.INFO()
        if not core.K.GetFileInformationByHandle(handle, core.ctypes.byref(latest)):
            raise core.ctypes.WinError(core.ctypes.get_last_error())
        after = platform._metadata(handle, latest)
        for field in ("identity", "attributes", "creation", "written", "owner_group_dacl", "security_sha256"):
            if before[field] != after[field]:
                raise ValueError("Directory changed during direct enumeration")
        return {**item, "metadata": before, "ancestor_ids": ancestors,
                "direct_members": sorted(members, key=lambda value: value["path"])}
    finally:
        if handle is not None and not core.K.CloseHandle(handle):
            guard.close()
            raise RuntimeError("Could not close target directory handle")
        guard.close()


def _forbidden_intermediate(core, path):
    parts = core.key(path).split(ntpath.sep)
    name = parts[-1]
    return (name in ("verify", "output") or name.startswith("direct-archive-")
            or any(part in core.BLOCKED_SEGMENTS or part.startswith(
                (".workspace-archive", "manual-cleanup-", "directory-supplement-"))
                for part in parts))


def _normalize_intermediates(core, values):
    if not isinstance(values, (list, tuple)):
        raise ValueError("Explicit intermediates must be a list")
    result, seen = [], set()
    for value in values:
        if not isinstance(value, dict) or set(value) != {"path", "evidence"}:
            raise ValueError("Each explicit intermediate requires path and evidence")
        path = core.key(core.valid_path(value["path"]))
        evidence = value["evidence"]
        if not isinstance(evidence, dict) or set(evidence) != {"ownership", "obsolete"}:
            raise ValueError("Intermediate ownership and obsolete evidence are required")
        for text in evidence.values():
            if (not isinstance(text, str) or not text.strip() or len(text) > 1024
                    or any(ord(char) < 32 or ord(char) == 127 for char in text)):
                raise ValueError("Invalid intermediate review evidence")
        if path in seen:
            raise ValueError("Duplicate explicit intermediate")
        seen.add(path)
        result.append({"path": path, "evidence": dict(evidence)})
    return sorted(result, key=lambda value: value["path"])


def preview(core, platform, ctx, *, extra_dirs=(), _group_protection=None):
    """Create a read-only, exact supplement preview without signing or writing."""
    scopes = [(item["root"], item["container"]) for item in ctx["scope"]]
    current = build_context(core, platform, ctx["binding_path"], ctx["binding"], ctx["parsed"],
                            ctx["protected_paths"], requested_mode=ctx["source"]["mode"],
                            reviewed_scopes=scopes, _group_protection=_group_protection)
    if current != ctx:
        raise ValueError("Source or protection changed before preview")
    reviewed_extras = _normalize_intermediates(core, extra_dirs)
    _require_retained_policy(core, ctx["binding"], ctx["scope"], ctx["source"]["mode"], reviewed_extras)
    requested = [item["path"] for item in reviewed_extras]
    roots = {item["root"] for item in ctx["scope"]}
    inside = [path for path in requested if any(core.under(path, root) for root in roots)]
    outside = [path for path in requested if path not in set(inside)]
    items = derive_items(core, platform, ctx, extra_dirs=inside)
    selected = {item["path"] for item in items}
    prior = {core.key(item["path"]) for item in
             (ctx["v1_plan"]["platform_plan"]["items"] if ctx.get("v1_plan") else [])}
    captured = []
    verified = ctx["source"]["mode"] == "verified"
    for item in items:
        got = _capture_item(core, platform, ctx, item)
        expected_files = set() if verified else set(item["file_dependencies"])
        expected_dirs = set(item["directory_dependencies"]) - (prior if verified else set())
        expected = {(p, "file") for p in expected_files} | {(p, "directory") for p in expected_dirs}
        if {(entry["path"], entry["kind"]) for entry in got["direct_members"]} != expected:
            raise ValueError("Direct contents changed since the bound snapshot")
        captured.append(got)
    protection = platform._protected_index(ctx["protected_paths"])
    allowed_outside = set(outside)
    known = selected | allowed_outside
    for path in sorted(outside, key=lambda p: (-p.count(ntpath.sep), p)):
        applicable = [entry for entry in ctx["scope"] if core.under(entry["root"], path)
                      and core.under(path, entry["container"])]
        if not applicable or platform._protected(path, protection):
            raise ValueError("Explicit intermediate is outside scope or protected")
        containers = {entry["container"] for entry in applicable}
        if len(containers) != 1 or _forbidden_intermediate(core, path):
            raise ValueError("Intermediate container is ambiguous or protected")
        item = {"root": applicable[0]["root"], "container": next(iter(containers)),
                "path": path, "category": "obsolete_intermediate", "file_dependencies": []}
        got = _capture_item(core, platform, ctx, item)
        direct = got["direct_members"]
        if any(entry["kind"] != "directory" or entry["path"] not in known for entry in direct):
            raise ValueError("Intermediate contains an unapproved direct entry")
        dependencies = [entry["path"] for entry in direct]
        if not dependencies or not all(dep in selected for dep in dependencies):
            raise ValueError("Intermediate children are not fully selected")
        got["directory_dependencies"] = sorted(dependencies)
        captured.append(got)
        selected.add(path)
    recovery = {"version": 2, "binding_sha256": ctx["binding"]["binding_sha256"],
                "session": ctx["binding"]["session"], "batch": ctx["binding"]["batch"],
                "items": captured}
    plan = {"version": 2, "binding_sha256": ctx["binding"]["binding_sha256"],
            "manifest_sha256": ctx["binding"]["manifest_sha256"],
            "session": ctx["binding"]["session"], "batch": ctx["binding"]["batch"],
            "source": ctx["source"], "scope": ctx["scope"],
            "explicit_intermediates": reviewed_extras,
            "recovery_sha256": digest(recovery), "items": captured}
    counts = {category: sum(item["category"] == category for item in captured)
              for category in ("candidate_root", "original_empty", "file_ancestor", "obsolete_intermediate")}
    return {"plan": plan, "recovery": recovery, "plan_sha256": digest(plan), "counts": counts}


def _receipt_limit(core, items):
    limit = 4096 + sum(2 * len(canonical(item["path"])) + 512 for item in items)
    if limit > core.RECEIPT_LIMIT:
        raise ValueError("Supplement receipt exceeds the supported limit")
    return limit


def _budget_module(core):
    import importlib.util
    path = core.PROJECT / "build" / "manual_cleanup_supplement_budget.py"
    spec = importlib.util.spec_from_file_location("manual_cleanup_supplement_budget", path)
    if spec is None or spec.loader is None:
        raise ValueError("Supplement storage guard is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _family_exists(core, binding, kind, directory):
    identity = digest([binding["session"], binding["batch"], binding["binding_sha256"]])
    if not core.exists_checked(str(directory)):
        return False
    return core.control_pattern_exists(str(directory), "directory-supplement-" + kind + "-" + identity + "-*")


def _check_families(core, binding, paths, *, pin_required):
    identity = digest([binding["session"], binding["batch"], binding["binding_sha256"]])
    for kind in ("plan", "recovery", "pin"):
        target = paths[kind]
        directory = ntpath.dirname(str(target))
        prefix = "directory-supplement-" + kind + "-" + identity + "-"
        names = core.control_pattern_names(directory, prefix + "*")
        expected = set() if kind == "pin" and not pin_required else {ntpath.basename(str(target)).casefold()}
        if names != expected:
            raise ValueError("Supplement control names are incomplete or ambiguous")


def _write_exclusive(core, path, data):
    flags = core.os.O_CREAT | core.os.O_EXCL | core.os.O_WRONLY | core.os.O_BINARY
    fd = core.os.open(core.extended(str(path)), flags, 0o600)
    with core.os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        core.os.fsync(stream.fileno())


def _same_observed_items(first, second):
    if not isinstance(first, list) or not isinstance(second, list) or len(first) != len(second):
        return False
    for old, new in zip(first, second):
        if not isinstance(old, dict) or not isinstance(new, dict):
            return False
        if {k: v for k, v in old.items() if k != "metadata"} != {k: v for k, v in new.items() if k != "metadata"}:
            return False
        before, after = old.get("metadata"), new.get("metadata")
        if (not isinstance(before, dict) or not isinstance(after, dict)
                or "access" not in before or "access" not in after or set(before) != set(after)):
            return False
        if {k: v for k, v in before.items() if k != "access"} != {k: v for k, v in after.items() if k != "access"}:
            return False
    return True


def _same_preview_observation(fresh, plan, recovery, plan_sha256):
    """Compare fresh observations while retaining originally signed access times."""
    try:
        current_plan, current_recovery = fresh["plan"], fresh["recovery"]
        if (digest(plan) != plan_sha256 or digest(recovery) != plan["recovery_sha256"]
                or digest(current_plan) != fresh["plan_sha256"]
                or digest(current_recovery) != current_plan["recovery_sha256"]
                or recovery["items"] != plan["items"]
                or current_recovery["items"] != current_plan["items"]):
            return False
        if ({k: v for k, v in plan.items() if k not in ("items", "recovery_sha256")} !=
                {k: v for k, v in current_plan.items() if k not in ("items", "recovery_sha256")}):
            return False
        if ({k: v for k, v in recovery.items() if k != "items"} !=
                {k: v for k, v in current_recovery.items() if k != "items"}):
            return False
        return _same_observed_items(plan["items"], current_plan["items"])
    except (KeyError, TypeError, ValueError):
        return False


def persist_preview(core, ctx, preview_result):
    """Recheck and exclusively save the reviewed plan and recovery map.

    Caller holds operation_lock. This does not create an independent pin.
    """
    _, _, platform = core.directory_services()
    plan = preview_result["plan"]
    if not plan["items"]:
        raise ValueError("An empty supplement preview must not create controls")
    fresh = preview(core, platform, ctx, extra_dirs=plan["explicit_intermediates"])
    if (not _same_preview_observation(fresh, plan, preview_result["recovery"], preview_result["plan_sha256"])
            or fresh["counts"] != preview_result["counts"]):
        raise ValueError("Supplement preview changed before persistence")
    plan_bytes = canonical(plan) + b"\n"
    recovery_bytes = canonical(preview_result["recovery"]) + b"\n"
    if max(len(plan_bytes), len(recovery_bytes)) > core.MANIFEST_LIMIT:
        raise ValueError("Supplement plan or recovery map exceeds the control limit")
    plan_sha = preview_result["plan_sha256"]
    paths = exact_control_paths(core, ctx["binding"], plan_sha)
    root = paths["plan"].parent
    pin_dir = ntpath.dirname(ctx["binding"]["manifest_path"])
    for kind in ("plan", "recovery", "receipt"):
        if _family_exists(core, ctx["binding"], kind, root):
            raise ValueError("Existing supplement control requires reconciliation")
    if _family_exists(core, ctx["binding"], "pin", pin_dir):
        raise ValueError("Existing supplement pin requires reconciliation")
    limit = _receipt_limit(core, plan["items"])
    budget = _budget_module(core)
    reserve = len(plan_bytes) + len(recovery_bytes) + limit
    with budget.control_write_guard(core, [paths["plan"], paths["recovery"]], reserve, 3,
                                    create_control_root=True):
        for kind in ("plan", "recovery", "receipt"):
            if _family_exists(core, ctx["binding"], kind, root):
                raise ValueError("Supplement control appeared during admission")
        if _family_exists(core, ctx["binding"], "pin", pin_dir):
            raise ValueError("Supplement pin appeared during admission")
        _write_exclusive(core, paths["recovery"], recovery_bytes)
        _write_exclusive(core, paths["plan"], plan_bytes)
    return paths


def _load_plan(core, binding, plan_sha256):
    paths = exact_control_paths(core, binding, plan_sha256)
    plan_bytes = core.read_control(str(paths["plan"]))
    recovery_bytes = core.read_control(str(paths["recovery"]))
    try:
        plan = json.loads(plan_bytes.decode("utf-8"))
        recovery = json.loads(recovery_bytes.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid supplement control") from exc
    if (plan_bytes != canonical(plan) + b"\n" or recovery_bytes != canonical(recovery) + b"\n"
            or digest(plan) != plan_sha256 or digest(recovery) != plan.get("recovery_sha256")
            or plan.get("version") != 2 or recovery.get("version") != 2
            or any(plan.get(field) != binding[field] for field in
                   ("session", "batch", "binding_sha256", "manifest_sha256"))
            or any(recovery.get(field) != plan[field] for field in ("session", "batch", "binding_sha256"))
            or recovery.get("items") != plan.get("items") or not plan.get("items")):
        raise ValueError("Supplement controls do not match their exact binding")
    return plan, recovery, paths


def _pin_value(binding, plan_sha256):
    return {"version": 2, "session": binding["session"], "batch": binding["batch"],
            "binding_sha256": binding["binding_sha256"], "plan_sha256": plan_sha256}


def seal(core, platform, ctx, *, plan_sha256):
    """Save a separately reviewed digest as a new exclusive supplement pin."""
    binding = ctx["binding"]
    plan, recovery, paths = _load_plan(core, binding, plan_sha256)
    _check_families(core, binding, paths, pin_required=False)
    if _family_exists(core, binding, "receipt", paths["receipt"].parent):
        raise ValueError("A supplement attempt already exists")
    pin_dir = ntpath.dirname(binding["manifest_path"])
    if _family_exists(core, binding, "pin", pin_dir):
        raise ValueError("A supplement pin already exists")
    fresh = preview(core, platform, ctx, extra_dirs=plan["explicit_intermediates"])
    if not _same_preview_observation(fresh, plan, recovery, plan_sha256):
        raise ValueError("Supplement source or plan changed before signing")
    for _, other in core.list_bindings():
        if any(core.key(paths["pin"]) == core.key(root) or core.under(paths["pin"], root)
               for root in other["candidate_roots"]):
            raise ValueError("Supplement pin intersects a candidate root")
    guard = core.Guard()
    try:
        guard.directory(pin_dir)
        _write_exclusive(core, paths["pin"], canonical(_pin_value(binding, plan_sha256)) + b"\n")
    finally:
        guard.close()
    return paths


def load_signed(core, ctx, *, plan_sha256):
    """Load an exact supplement and independently stored pin, without execution."""
    binding = ctx["binding"]
    plan, recovery, paths = _load_plan(core, binding, plan_sha256)
    _require_retained_policy(core, binding, plan["scope"], plan["source"]["mode"], plan["explicit_intermediates"])
    _check_families(core, binding, paths, pin_required=True)
    if _family_exists(core, binding, "receipt", paths["receipt"].parent):
        raise ValueError("A supplement receipt already exists; reconcile first")
    if core.read_control(paths["pin"]) != canonical(_pin_value(binding, plan_sha256)) + b"\n":
        raise ValueError("Supplement pin mismatch")
    return {"plan": plan, "recovery": recovery, "paths": paths, "plan_sha256": plan_sha256}


def load_plan(core, binding, *, plan_sha256):
    """Read the exact digest-bound plan and recovery; this is not authorization."""
    plan, recovery, paths = _load_plan(core, binding, plan_sha256)
    scope = plan.get("scope")
    if not isinstance(scope, list) or not scope:
        raise ValueError("Supplement reviewed scope is missing")
    for item in scope:
        if (not isinstance(item, dict) or set(item) != {"root", "container", "allow_root"}
                or not isinstance(item["root"], str) or not isinstance(item["container"], str)
                or type(item["allow_root"]) is not bool):
            raise ValueError("Invalid supplement reviewed scope")
    if _normalize_intermediates(core, plan.get("explicit_intermediates")) != plan["explicit_intermediates"]:
        raise ValueError("Invalid or noncanonical intermediate evidence")
    _require_retained_policy(core, binding, scope, plan["source"]["mode"], plan["explicit_intermediates"])
    return {"plan": plan, "recovery": recovery, "paths": paths, "plan_sha256": plan_sha256}


def verify_ready(core, platform, ctx, signed, *, phase, _group_protection=None):
    """Revalidate a signed supplement before user-confirmed disposition.

    This function performs no disposition. The caller holds operation_lock and
    must rebuild the context after the original file/v1 directory stages.
    """
    if phase not in ("future_preview", "historical_preview", "before_disposition"):
        raise ValueError("Invalid supplement verification phase")
    loaded = load_signed(core, ctx, plan_sha256=signed["plan_sha256"])
    if loaded != signed:
        raise ValueError("Signed supplement controls changed")
    plan = signed["plan"]
    source, current_source = plan["source"], ctx["source"]
    if plan["scope"] != ctx["scope"]:
        raise ValueError("Reviewed supplement scope changed")
    if phase in ("future_preview", "historical_preview"):
        wanted = "future" if phase == "future_preview" else "verified"
        if source.get("mode") != wanted or current_source.get("mode") != wanted:
            raise ValueError("Supplement source mode changed")
        fresh = preview(core, platform, ctx, extra_dirs=plan["explicit_intermediates"],
                        _group_protection=_group_protection)
        if not _same_preview_observation(fresh, plan, signed["recovery"], signed["plan_sha256"]):
            raise ValueError("Supplement plan or source changed")
        return {"phase": phase, "directories": len(plan["items"])}
    if current_source.get("mode") != "verified" or not current_source.get("file_receipt_sha256"):
        raise ValueError("Original file stage is not completely verified")
    if source.get("mode") == "verified":
        if source != current_source:
            raise ValueError("Historical source receipt changed")
    elif source.get("mode") == "future":
        if (source.get("file_receipt_sha256") is not None or
                source.get("v1_receipt_sha256") is not None or
                source.get("v1_plan_sha256") != current_source.get("v1_plan_sha256") or
                (source.get("v1_plan_sha256") is not None and
                 not current_source.get("v1_receipt_sha256"))):
            raise ValueError("Original directory dependency did not complete")
    else:
        raise ValueError("Unsupported signed source")
    scopes = [(item["root"], item["container"]) for item in ctx["scope"]]
    refreshed = build_context(core, platform, ctx["binding_path"], ctx["binding"], ctx["parsed"],
                              ctx["protected_paths"], requested_mode="verified", reviewed_scopes=scopes,
                              _group_protection=_group_protection)
    if refreshed != ctx:
        raise ValueError("Original source or protection changed")
    extras = _normalize_intermediates(core, plan["explicit_intermediates"])
    roots = {item["root"] for item in ctx["scope"]}
    inside = [item["path"] for item in extras if any(core.under(item["path"], root) for root in roots)]
    outside = {item["path"] for item in extras if item["path"] not in set(inside)}
    derived = derive_items(core, platform, ctx, extra_dirs=inside)
    expected = [(item["root"], item["container"], item["path"], item["category"],
                 item["file_dependencies"], item["directory_dependencies"]) for item in derived]
    actual = [(item["root"], item["container"], item["path"], item["category"],
               item["file_dependencies"], item["directory_dependencies"])
              for item in plan["items"] if item["path"] not in outside]
    if expected != actual or {item["path"] for item in plan["items"] if item["path"] in outside} != outside:
        raise ValueError("Supplement membership or order changed")
    prior = {core.key(item["path"]) for item in
             (ctx["v1_plan"]["platform_plan"]["items"] if ctx.get("v1_plan") else [])}
    removed = (set(ctx["binding"]["candidate_paths"]) | prior) if source["mode"] == "future" else set()
    selected = set()
    protection = platform._protected_index(ctx["protected_paths"])
    for item in plan["items"]:
        if item["path"] in selected or platform._protected(item["path"], protection):
            raise ValueError("Supplement item is duplicated or protected")
        if item["path"] in outside:
            applicable = [scope for scope in ctx["scope"] if core.under(scope["root"], item["path"])
                          and core.under(item["path"], scope["container"])]
            if (not applicable or {scope["container"] for scope in applicable} != {item["container"]}
                    or _forbidden_intermediate(core, item["path"])
                    or item["category"] != "obsolete_intermediate"):
                raise ValueError("Explicit intermediate is outside reviewed scope")
            if not item["directory_dependencies"] or any(
                    dependency not in selected for dependency in item["directory_dependencies"]):
                raise ValueError("Intermediate dependencies are incomplete")
        got = _capture_item(core, platform, ctx, item)
        original = item["metadata"]
        for field in ("identity", "attributes", "creation", "owner_group_dacl", "security_sha256"):
            if got["metadata"][field] != original[field]:
                raise ValueError("Supplement directory metadata changed")
        if got["ancestor_ids"] != item["ancestor_ids"]:
            raise ValueError("Supplement ancestor identity changed")
        original_members = item["direct_members"]
        expected_members = [entry for entry in original_members if entry["path"] not in removed]
        if got["direct_members"] != expected_members:
            raise ValueError("Supplement direct contents changed")
        if not any(entry["path"] in removed for entry in original_members):
            if got["metadata"]["written"] != original["written"]:
                raise ValueError("Supplement directory write time changed")
        selected.add(item["path"])
    return {"phase": phase, "directories": len(plan["items"])}


def _verify_final_snapshot(core, ctx, removed_directories, prior_directories):
    """Verify original snapshot minus only the two exact receipted directory sets."""
    binding, parsed = ctx["binding"], ctx["parsed"]
    baseline = binding["snapshot"]
    removed = {core.key(p) for p in removed_directories} | {core.key(p) for p in prior_directories}
    expected_dirs = {p: data for p, data in baseline["directories"].items() if p not in removed}
    candidates = {core.key(p) for p in binding["candidate_paths"]}
    for path in removed:
        if path not in baseline["directories"] or core.exists_checked(path):
            raise ValueError("Receipted directory is missing from baseline or still exists")
    for path in candidates:
        if core.exists_checked(path):
            raise ValueError("Original candidate file still exists")
    guard = core.Guard()
    try:
        for root in parsed["roots"]:
            key = core.key(root)
            if key in removed:
                anchor = ntpath.dirname(key)
                while anchor in removed:
                    parent = ntpath.dirname(anchor)
                    if parent == anchor:
                        raise ValueError("Missing retained archive ancestor")
                    anchor = parent
                if anchor not in expected_dirs:
                    raise ValueError("Retained root ancestor is not bound")
                guard.directory(anchor)
                continue
            actual = set(core.scan(guard, root))
            expected = set(baseline["root_files"][key]) - candidates
            if actual != expected:
                raise ValueError("Original root file membership changed")
        keepers = {}
        for item in parsed["rows"]:
            for keeper in item["keepers"]:
                key = core.key(keeper)
                value = (keeper, item["size"], item["sha256"])
                if key in keepers and keepers[key][1:] != value[1:]:
                    raise ValueError("Conflicting keeper evidence")
                keepers[key] = value
        if parsed["schema"] == "legacy-v1":
            for root in parsed["keeper_roots"]:
                actual = set(core.scan(guard, root))
                wanted = {path for path in baseline["files"] if core.under(path, root)}
                if actual != wanted:
                    raise ValueError("Legacy keeper tree membership changed")
                for path in actual - set(keepers):
                    sha = baseline["extra_keeper_sha256"].get(path)
                    meta = baseline["files"].get(path)
                    if sha is None or meta is None:
                        raise ValueError("Legacy extra keeper is not bound")
                    guard.file(path, meta[2], sha)
        elif baseline["extra_keeper_sha256"]:
            raise ValueError("Unexpected extra keeper evidence")
        for path, size, sha in keepers.values():
            guard.file(path, size, sha)
        observed_files = {path: list(value[1]) for path, value in guard.files.items()}
        expected_files = {path: value for path, value in baseline["files"].items() if path not in candidates}
        if observed_files != expected_files:
            raise ValueError("Original keeper identity or metadata changed")
        observed_dirs = {path: list(core.get_info(handle, True)[:2]) for path, handle in guard.dirs.items()}
        if observed_dirs != expected_dirs:
            raise ValueError("Original surviving directory identities changed")
        if not core.inspect_receipts(ctx["binding_path"], binding, parsed, sorted(candidates)):
            raise ValueError("Original file receipt did not verify")
        file_path = str(core.receipt_path(ctx["binding_path"]))
        if not core.exists_checked(file_path):
            file_path = binding["legacy_receipt"]
        actual_sha = hashlib.sha256(core.read_control(file_path)).hexdigest()
        if actual_sha != ctx["source"]["file_receipt_sha256"]:
            raise ValueError("Original file receipt changed")
        if ctx["source"].get("v1_plan_sha256"):
            _, flow, _ = core.directory_services()
            v1_path = flow.exact_control_paths(core, binding, ctx["source"]["v1_plan_sha256"])["receipt"]
            if hashlib.sha256(core.read_control(str(v1_path))).hexdigest() != ctx["source"]["v1_receipt_sha256"]:
                raise ValueError("Original directory receipt changed")
    finally:
        guard.close()


def _hold_controls(core, ctx, signed):
    import contextlib
    @contextlib.contextmanager
    def held():
        guards = []
        values = ((signed["paths"]["plan"], canonical(signed["plan"]) + b"\n"),
                  (signed["paths"]["recovery"], canonical(signed["recovery"]) + b"\n"),
                  (signed["paths"]["pin"], canonical(_pin_value(ctx["binding"], signed["plan_sha256"])) + b"\n"))
        try:
            for path, data in values:
                if core.read_control(str(path)) != data:
                    raise ValueError("Supplement control changed before locking")
                guard = core.Guard()
                guards.append(guard)
                guard.file(str(path), len(data), hashlib.sha256(data).hexdigest(), candidate=True)
            yield
        finally:
            for guard in reversed(guards):
                guard.close()
    return held()


def _open_target(core, platform, ctx, item, removed, prior):
    import contextlib
    @contextlib.contextmanager
    def opened():
        if any(core.exists_checked(path) for path in item["file_dependencies"]):
            raise ValueError("A file dependency still exists")
        if any(dependency not in removed and dependency not in prior
               for dependency in item["directory_dependencies"]):
            raise ValueError("A directory dependency was not verified")
        if any(core.exists_checked(path) for path in item["directory_dependencies"]):
            raise ValueError("A directory dependency still exists")
        ancestors = []
        parent = ntpath.dirname(item["path"])
        while True:
            ancestors.append(parent)
            next_parent = ntpath.dirname(parent)
            if next_parent == parent:
                break
            parent = next_parent
        if set(ancestors) != set(item["ancestor_ids"]):
            raise ValueError("Target ancestor chain changed")
        handles, target = [], None
        try:
            for parent in reversed(ancestors):
                handle, info = core.open_handle(parent, directory=True)
                handles.append(handle)
                if list(info[:2]) != item["ancestor_ids"][parent]:
                    raise ValueError("Target ancestor identity changed")
            handle, info = platform._open(item["path"], delete=True)
            handles.append(handle)
            current = platform._metadata(handle, info)
            old = item["metadata"]
            for field in ("identity", "attributes", "creation", "owner_group_dacl", "security_sha256"):
                if current[field] != old[field]:
                    raise ValueError("Target metadata changed")
            changed = removed | prior | {core.key(p) for p in ctx["binding"]["candidate_paths"]}
            if not any(entry["path"] in changed for entry in item["direct_members"]):
                if current["written"] != old["written"]:
                    raise ValueError("Target write time changed")
            platform._require_empty(handle)
            target = platform._Target(handle, item, current)
            yield target
        finally:
            if target is not None:
                target.handle = None
            failure = False
            for handle in reversed(handles):
                if not core.K.CloseHandle(handle):
                    failure = True
            if failure:
                raise RuntimeError("Could not close a target or ancestor handle")
    return opened()


def _append_receipt(core, stream, limit, event, **values):
    data = canonical({"event": event, "time_ns": core.time.time_ns(), **values}) + b"\n"
    if stream.tell() + len(data) > limit:
        raise ValueError("Supplement receipt reservation exceeded")
    stream.write(data)
    stream.flush()
    core.os.fsync(stream.fileno())


def execute(core, platform, ctx, signed, *, _group_protection=None):
    """Execute only after the user's terminal confirmation; never auto-resume."""
    if not core.sys.stdin.isatty() or not core.sys.stdout.isatty():
        raise ValueError("Interactive terminal required")
    verify_ready(core, platform, ctx, signed, phase="before_disposition",
                 _group_protection=_group_protection)
    binding, plan, paths = ctx["binding"], signed["plan"], signed["paths"]
    limit = _receipt_limit(core, plan["items"])
    budget = _budget_module(core)
    prior = {core.key(item["path"]) for item in
             (ctx["v1_plan"]["platform_plan"]["items"] if ctx.get("v1_plan") else [])}
    removed = []
    removed_set = set()
    with budget.control_write_guard(core, [paths["receipt"]], limit, 1):
        with _hold_controls(core, ctx, signed):
            scopes = [(item["root"], item["container"]) for item in ctx["scope"]]
            refreshed = build_context(core, platform, ctx["binding_path"], binding, ctx["parsed"],
                                      ctx["protected_paths"], requested_mode="verified", reviewed_scopes=scopes,
                                      _group_protection=_group_protection)
            if refreshed != ctx:
                raise ValueError("Original source changed after supplement confirmation")
            if _family_exists(core, binding, "receipt", paths["receipt"].parent):
                raise ValueError("A supplement attempt already exists")
            flags = core.os.O_CREAT | core.os.O_EXCL | core.os.O_WRONLY | core.os.O_BINARY
            fd = core.os.open(core.extended(str(paths["receipt"])), flags, 0o600)
            with core.os.fdopen(fd, "wb") as stream:
                _append_receipt(core, stream, limit, "start", plan_sha256=signed["plan_sha256"],
                                count=len(plan["items"]))
                try:
                    protection = platform._protected_index(ctx["protected_paths"])
                    last_progress = core.time.monotonic()
                    print("补充目录进度: 0/" + str(len(plan["items"])), flush=True)
                    for item in plan["items"]:
                        if platform._protected(item["path"], protection):
                            raise ValueError("Supplement target became protected")
                        with _open_target(core, platform, ctx, item, removed_set, prior) as target:
                            _append_receipt(core, stream, limit, "intent", path=item["path"])
                            platform.dispose_empty_directory(target)
                        if core.exists_checked(item["path"]):
                            raise ValueError("Directory disappearance is not confirmed")
                        _append_receipt(core, stream, limit, "success", path=item["path"])
                        removed.append(core.key(item["path"]))
                        removed_set.add(core.key(item["path"]))
                        now = core.time.monotonic()
                        if now - last_progress >= 5:
                            print("补充目录进度: " + str(len(removed)) + "/" + str(len(plan["items"])), flush=True)
                            last_progress = now
                    _verify_final_snapshot(core, ctx, removed, prior)
                    _append_receipt(core, stream, limit, "complete", count=len(removed))
                except BaseException as exc:
                    try:
                        _append_receipt(core, stream, limit, "interrupted", completed=len(removed),
                                        error=type(exc).__name__)
                    except BaseException:
                        pass
                    raise
    return {"receipt": paths["receipt"], "directories": len(removed)}


def build_result_context(core, platform, binding_path, binding, parsed, *, plan_sha256,
                         protected_paths=(), _group_protection=None):
    """Rebuild verification evidence after signed roots may have disappeared."""
    binding_path = core.Path(binding_path)
    if core.load_binding(binding_path) != binding or core.binding_digest(binding) != binding["binding_sha256"]:
        raise ValueError("Original binding changed")
    original, dirs_path, dirs_sha = core.load_manifest(
        binding["manifest_path"], binding["manifest_sha256"], binding["directories_sha256"])
    if (original != parsed or original["schema"] != binding["schema"] or
            len(original["rows"]) != binding["count"] or dirs_path != binding["directories_path"]
            or dirs_sha != binding["directories_sha256"]):
        raise ValueError("Original manifest changed")
    if core.read_pin(binding) != binding["binding_sha256"]:
        raise ValueError("Original file pin changed")
    if binding.get("legacy_script") and core.legacy_gate(
            binding["manifest_path"], binding["manifest_sha256"]) != (
            binding["legacy_script"], binding["legacy_script_sha256"], binding["legacy_receipt"]):
        raise ValueError("Legacy gate changed")
    signed = load_plan(core, binding, plan_sha256=plan_sha256)
    plan, paths = signed["plan"], signed["paths"]
    _check_families(core, binding, paths, pin_required=True)
    if core.read_control(paths["pin"]) != canonical(_pin_value(binding, plan_sha256)) + b"\n":
        raise ValueError("Supplement pin mismatch")
    identity = digest([binding["session"], binding["batch"], binding["binding_sha256"]])
    receipt_names = core.control_pattern_names(str(paths["receipt"].parent),
                    "directory-supplement-receipt-" + identity + "-*")
    if receipt_names != {paths["receipt"].name.casefold()}:
        raise ValueError("Supplement receipt is missing or ambiguous")
    _, flow, _ = core.directory_services()
    removed = flow.parse_directory_receipt(core.read_control(str(paths["receipt"])),
                                            plan_sha256, plan["items"], core.key)
    roots = [core.key(root) for root in binding["candidate_roots"]]
    if len(roots) != len(set(roots)):
        raise ValueError("Original root registration is ambiguous")
    root_keys = set(roots)
    for scope in plan["scope"]:
        _, allowed = reviewed_root(core, binding, scope["root"], scope["container"], _root_keys=root_keys)
        if allowed != scope["allow_root"]:
            raise ValueError("Signed root scope changed")
    independent = (flow.protected_paths(core, binding_path, binding) if _group_protection is None
                   else _group_protection.paths(binding_path, binding))
    valid_key = (lambda p: core.key(core.valid_path(p))) if _group_protection is None else _group_protection.valid_key
    protected = {core.key(p) for p in independent}
    protected.update(valid_key(p) for p in (
        r"F:\code\go-tool", r"F:\code\mini-game", r"H:\code\education_project"))
    protected.update(valid_key(p) for p in protected_paths)
    protected = tuple(sorted(protected))
    source = plan["source"]
    if source.get("mode") not in ("future", "verified"):
        raise ValueError("Invalid signed source mode")
    if source["mode"] == "future" and (source.get("file_receipt_sha256") is not None or
                                       source.get("v1_receipt_sha256") is not None):
        raise ValueError("Future source contains a prior receipt")
    file_path = str(core.receipt_path(binding_path))
    if not core.exists_checked(file_path):
        file_path = binding["legacy_receipt"]
    file_sha = hashlib.sha256(core.read_control(file_path)).hexdigest()
    if source["mode"] == "verified" and source.get("file_receipt_sha256") != file_sha:
        raise ValueError("Historical file receipt changed")
    v1_digest, v1_plan, v1_sha, prior = source.get("v1_plan_sha256"), None, None, []
    if v1_digest:
        v1_plan, v1_paths = flow.load_exact_plan(core, binding, v1_digest)
        core.multi_refresh_plan_names(binding, v1_digest)
        flow.read_directory_pin(core, binding, v1_digest)
        v1_receipt_names = core.control_pattern_names(str(core.VERIFY),
            "directory-receipt-" + flow.batch_identity(binding) + "-*")
        if v1_receipt_names != {v1_paths["receipt"].name.casefold()}:
            raise ValueError("Original directory receipt is missing or ambiguous")
        raw = core.read_control(str(v1_paths["receipt"]))
        v1_sha = hashlib.sha256(raw).hexdigest()
        if source["mode"] == "verified" and source.get("v1_receipt_sha256") != v1_sha:
            raise ValueError("Historical directory receipt changed")
        pp = v1_plan["platform_plan"]
        if (pp.get("version") != 1 or pp.get("binding_sha256") != binding["binding_sha256"]
                or pp.get("mode") not in ("future", "completed")
                or pp.get("requires_completed_file_receipt") is not True):
            raise ValueError("Original directory plan contract changed")
        if pp["mode"] == "completed" and v1_plan["file_receipt_sha256"] != file_sha:
            raise ValueError("Original directory plan file receipt changed")
        prior = flow.parse_directory_receipt(raw, v1_digest, pp["items"], core.key)
        protection = platform._inputs(binding, parsed, protected)
        if [(item["root"], item["path"]) for item in pp["items"]] != platform._closure(binding, parsed, protection):
            raise ValueError("Original directory plan scope changed")
        for item in pp["items"]:
            parent = ntpath.dirname(item["path"])
            chain = {}
            while True:
                if parent not in binding["snapshot"]["directories"]:
                    raise ValueError("Original directory ancestor is not bound")
                chain[parent] = binding["snapshot"]["directories"][parent]
                next_parent = ntpath.dirname(parent)
                if next_parent == parent:
                    break
                parent = next_parent
            if (item["ancestor_ids"] != chain or item["metadata"]["identity"] !=
                    binding["snapshot"]["directories"].get(item["path"])):
                raise ValueError("Original directory identities changed")
    else:
        if flow.any_directory_receipt(core, binding):
            raise ValueError("Unexpected original directory receipt")
        _, plans = core.multi_control_inventory()
        if core.multi_load_directory_plan(binding, plans, {}) is not None:
            raise ValueError("Unexpected original directory plan")
    ctx = {"binding_path": binding_path, "binding": binding, "parsed": parsed,
           "scope": plan["scope"], "protected_paths": protected, "v1_plan": v1_plan,
           "source": {"mode": "verified", "file_receipt_sha256": file_sha,
                      "v1_plan_sha256": v1_digest, "v1_receipt_sha256": v1_sha}}
    return ctx, signed, removed, prior


def verify_result(core, platform, ctx, *, plan_sha256, _group_protection=None):
    """Verify a complete supplement receipt without reopening removed roots."""
    ctx, signed, removed, prior = build_result_context(
        core, platform, ctx["binding_path"], ctx["binding"], ctx["parsed"],
        plan_sha256=plan_sha256, protected_paths=ctx.get("protected_paths", ()),
        _group_protection=_group_protection)
    plan = signed["plan"]
    roots = {item["root"] for item in ctx["scope"]}
    extras = _normalize_intermediates(core, plan["explicit_intermediates"])
    inside = [item["path"] for item in extras if any(core.under(item["path"], root) for root in roots)]
    outside = {item["path"] for item in extras if item["path"] not in set(inside)}
    expected = derive_items(core, platform, ctx, extra_dirs=inside)
    fields = ("root", "container", "path", "category", "file_dependencies", "directory_dependencies")
    if ([tuple(item[field] for field in fields) for item in expected] !=
            [tuple(item[field] for field in fields) for item in plan["items"] if item["path"] not in outside]):
        raise ValueError("Supplement membership changed")
    if {item["path"] for item in plan["items"] if item["path"] in outside} != outside:
        raise ValueError("Explicit intermediate set changed")
    protection = platform._protected_index(ctx["protected_paths"])
    done = set()
    for item in plan["items"]:
        path = item["path"]
        if path in done or platform._protected(path, protection):
            raise ValueError("Receipted item is duplicated or protected")
        if item["metadata"]["identity"] != ctx["binding"]["snapshot"]["directories"].get(path):
            raise ValueError("Receipted directory identity is not bound")
        parent = ntpath.dirname(path)
        chain = {}
        while True:
            identity = ctx["binding"]["snapshot"]["directories"].get(parent)
            if identity is None:
                raise ValueError("Receipted directory ancestor is not bound")
            chain[parent] = identity
            next_parent = ntpath.dirname(parent)
            if next_parent == parent:
                break
            parent = next_parent
        if item["ancestor_ids"] != chain:
            raise ValueError("Receipted directory ancestor chain changed")
        if path in outside:
            scopes = [scope for scope in ctx["scope"] if core.under(scope["root"], path)
                      and core.under(path, scope["container"])]
            if (not scopes or {scope["container"] for scope in scopes} != {item["container"]}
                    or _forbidden_intermediate(core, path)
                    or item["category"] != "obsolete_intermediate"
                    or not item["directory_dependencies"]
                    or any(dep not in done for dep in item["directory_dependencies"])):
                raise ValueError("Explicit intermediate dependencies changed")
        done.add(path)
    _verify_final_snapshot(core, ctx, removed, prior)
    return {"status": "verified", "directories": len(removed), "plan_sha256": plan_sha256}


def _with_progress_heartbeat(function):
    """Show periodic terminal activity even during a long individual check."""
    import functools
    import threading
    @functools.wraps(function)
    def run(core, *args, **kwargs):
        if not core.sys.stdin.isatty() or not core.sys.stdout.isatty():
            return function(core, *args, **kwargs)
        stop = threading.Event()
        def report():
            while not stop.wait(5):
                print("\u8865\u5145\u76ee\u5f55: \u4ecd\u5728\u6838\u9a8c\u6216\u5904\u7406\uff0c\u8bf7\u52ff\u5173\u95ed\u7ec8\u7aef\u3002", flush=True)
        thread = threading.Thread(target=report, daemon=True)
        thread.start()
        try:
            return function(core, *args, **kwargs)
        finally:
            stop.set()
            thread.join()
    return run


execute = _with_progress_heartbeat(execute)
