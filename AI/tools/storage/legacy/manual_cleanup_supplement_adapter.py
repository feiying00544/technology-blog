"""Fail-closed workbench transport primitives for directory supplements.

These functions inspect supplied control *names* only; they do not open receipts,
authorize disposition, or substitute for the independently verified engine.
"""
import contextlib
import hashlib
import json
import ntpath
import re
import threading

_HEX = re.compile(r"[0-9a-f]{64}\Z")
_NAME = re.compile(r"directory-supplement-(plan|recovery|pin|receipt)-([0-9a-f]{64})-(.*)\Z", re.IGNORECASE)


def parse_single_selection(value):
    if not isinstance(value, str) or not value.startswith("supplement-v1:"):
        raise ValueError("Invalid supplement selection")
    selected = value[len("supplement-v1:"):]
    if not _HEX.fullmatch(selected):
        raise ValueError("Invalid supplement selection")
    return selected


def index_control_names(names):
    """Index recognized control names without opening any file or directory."""
    result = {}
    for name in names:
        if not isinstance(name, str):
            raise ValueError("Invalid control name")
        match = _NAME.fullmatch(name)
        if not match:
            continue
        kind, identity, suffix = (part.casefold() for part in match.groups())
        extension = ".jsonl" if kind == "receipt" else ".json"
        digest = suffix[:-len(extension)] if suffix.endswith(extension) else "invalid"
        if not _HEX.fullmatch(digest):
            digest = "invalid"
        record = result.setdefault(identity, {"plan": [], "recovery": [], "pin": [], "receipt": []})
        record[kind].append(digest)
        if sum(map(len, record.values())) > 10000:
            raise ValueError("Too many supplement controls")
    return result


def unavailable_status(control, file_receipt, directory_receipt):
    """Never claim a signed supplement or completed receipt without the engine."""
    if file_receipt not in ("absent", "present", "unknown") or directory_receipt not in (
            "absent", "present", "unknown"):
        raise ValueError("Invalid receipt observation")
    values = {key: sorted(control.get(key, [])) for key in ("plan", "recovery", "pin", "receipt")}
    if file_receipt == "unknown" or directory_receipt == "unknown":
        receipt_state = "unknown"
    elif file_receipt == "present" or directory_receipt == "present":
        receipt_state = "pending"
    else:
        receipt_state = "none"
    if values["receipt"]:
        status = "receipted"
    elif control.get("unknown") or any(values[key] for key in ("plan", "recovery", "pin")):
        status = "blocked"
    elif receipt_state == "unknown":
        status = "blocked"
    else:
        status = "none"
    values["unknown"] = bool(control.get("unknown"))
    values["root_state"] = control.get("root_state")
    values["pin_parent_identity"] = control.get("pin_parent_identity")
    encoded = json.dumps(values, ensure_ascii=True, sort_keys=True,
                         separators=(",", ":")).encode("ascii")
    return {"supplement_status": status, "empty_count": 0, "root_count": 0,
            "intermediate_count": 0, "file_ancestor_count": 0, "receipt_state": receipt_state,
            "fingerprint": hashlib.sha256(encoded).hexdigest()}


def parse_review_request(data, *, validate_path, session_pattern, batch_pattern):
    """Validate explicitly reviewed scopes; names never imply authorization."""
    if not isinstance(data, bytes) or len(data) > 16 * 1024 * 1024:
        raise ValueError("Supplement review input exceeds limit")
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON member")
            result[key] = value
        return result
    try:
        request = json.loads(data.decode("utf-8"), object_pairs_hook=unique_pairs)
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid supplement review JSON") from exc
    if (not isinstance(request, dict) or set(request) != {"version", "batches"} or
            type(request["version"]) is not int or request["version"] != 1 or
            not isinstance(request["batches"], list) or not 1 <= len(request["batches"]) <= 120):
        raise ValueError("Invalid supplement review envelope")
    seen = set()
    for batch in request["batches"]:
        if (not isinstance(batch, dict) or set(batch) not in (
                {"session", "batch", "binding_sha256", "scopes", "extra_dirs"},
                {"session", "batch", "binding_sha256", "scopes", "extra_dirs", "retained_roots"}) or
                not isinstance(batch["session"], str) or not session_pattern.fullmatch(batch["session"]) or
                not isinstance(batch["batch"], str) or not batch_pattern.fullmatch(batch["batch"]) or
                not isinstance(batch["binding_sha256"], str) or not _HEX.fullmatch(batch["binding_sha256"])):
            raise ValueError("Invalid explicitly reviewed batch")
        identity = (batch["session"].casefold(), batch["batch"].casefold())
        if identity in seen:
            raise ValueError("Duplicate reviewed batch")
        seen.add(identity)
        scopes = batch["scopes"]
        if not isinstance(scopes, list) or not 1 <= len(scopes) <= 10000:
            raise ValueError("Invalid reviewed scope count")
        roots = set()
        for scope in scopes:
            if not isinstance(scope, dict) or set(scope) != {"root", "container"}:
                raise ValueError("Invalid reviewed scope")
            root = validate_path(scope["root"])
            validate_path(scope["container"])
            normalized = ntpath.normcase(root)
            if normalized in roots:
                raise ValueError("Duplicate reviewed root")
            roots.add(normalized)
        extras = batch["extra_dirs"]
        if not isinstance(extras, list) or len(extras) > 10000:
            raise ValueError("Invalid reviewed intermediate count")
        if "retained_roots" in batch:
            retained = batch["retained_roots"]
            if not isinstance(retained, list) or len(retained) > 10000 or extras:
                raise ValueError("Invalid retained root request")
            normalized_retained = [ntpath.normcase(validate_path(path)) for path in retained]
            if len(normalized_retained) != len(set(normalized_retained)) or roots.intersection(normalized_retained):
                raise ValueError("Duplicate or overlapping reviewed and retained roots")
        paths = set()
        for extra in extras:
            if not isinstance(extra, dict) or set(extra) != {"path", "evidence"}:
                raise ValueError("Invalid reviewed intermediate")
            normalized = ntpath.normcase(validate_path(extra["path"]))
            if normalized in paths:
                raise ValueError("Duplicate reviewed intermediate")
            paths.add(normalized)
            evidence = extra["evidence"]
            if not isinstance(evidence, dict) or set(evidence) != {"ownership", "obsolete"}:
                raise ValueError("Invalid intermediate evidence")
            if any(not isinstance(value, str) or not value.strip() or len(value) > 1024 or
                   any(ord(char) < 32 or ord(char) == 127 for char in value)
                   for value in evidence.values()):
                raise ValueError("Invalid intermediate evidence")
    return request["batches"]



def retained_scope_roots(core, binding, plan):
    """Derive omitted registered roots from the binding and digest-bound scope."""
    original = [core.key(core.valid_path(root)) for root in binding["candidate_roots"]]
    selected = [core.key(core.valid_path(item["root"])) for item in plan["scope"]]
    if (not selected or len(original) != len(set(original)) or
            len(selected) != len(set(selected)) or not set(selected).issubset(original)):
        raise ValueError("Signed scope is not a unique subset of the binding")
    retained = set(original) - set(selected)
    if retained:
        if plan["source"]["mode"] != "verified" or plan["explicit_intermediates"]:
            raise ValueError("Retained roots require a verified historical plan without intermediates")
        if any(core.under(left, right) or core.under(right, left)
               for left in selected for right in retained):
            raise ValueError("Selected and retained roots overlap")
    return sorted(retained)


class PreviewBatchError(RuntimeError):
    def __init__(self, completed, session, batch, remaining, cause):
        super().__init__("Supplement preview stopped: " + type(cause).__name__)
        self.completed = list(completed)
        self.session = session
        self.batch = batch
        self.remaining = list(remaining)


def preview_reviewed_batches(core, platform, engine, batches, protected_for_binding):
    """Bridge an explicitly reviewed input to the engine under its operation lock.

    The caller supplies a complete, independently reviewed protection provider.
    Already persisted plans remain intact if a later batch fails; no retry occurs.
    """
    required = ("build_context", "preview", "persist_preview", "digest")
    if any(not callable(getattr(engine, name, None)) for name in required):
        raise RuntimeError("Supplement preview engine is not ready")
    if not callable(protected_for_binding):
        raise ValueError("An explicit protection provider is required")
    results = []
    with core.operation_lock():
        for index, batch in enumerate(batches):
            try:
                path = core.binding_filename(batch["session"], batch["batch"])
                binding = core.load_binding(path)
                if binding["binding_sha256"] != batch["binding_sha256"]:
                    raise ValueError("Reviewed binding changed")
                if core.read_pin(binding) != binding["binding_sha256"]:
                    raise ValueError("Independent file pin changed")
                parsed, directories, directory_sha = core.load_manifest(
                    binding["manifest_path"], binding["manifest_sha256"], binding["directories_sha256"])
                if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"] or
                        directories != binding["directories_path"] or directory_sha != binding["directories_sha256"]):
                    raise ValueError("Manifest binding changed")
                reviewed = [(scope["root"], scope["container"]) for scope in batch["scopes"]]
                mode = "verified" if core.receipt_exists(path, binding) else "future"
                requested_retained = batch.get("retained_roots", [])
                if "retained_roots" in batch and (mode != "verified" or batch["extra_dirs"]):
                    raise ValueError("Retained roots require historical verified source")
                expected = retained_scope_roots(core, binding, {
                    "scope": [{"root": root} for root, _ in reviewed],
                    "source": {"mode": mode}, "explicit_intermediates": batch["extra_dirs"]})
                provided = [core.key(core.valid_path(root)) for root in requested_retained]
                if len(provided) != len(set(provided)) or set(expected) != set(provided):
                    raise ValueError("Reviewed and retained roots must exactly cover the binding")
                protected = protected_for_binding(binding)
                if not protected:
                    raise ValueError("Complete protected paths are required")
                ctx = engine.build_context(core, platform, path, binding, parsed, protected,
                                           requested_mode=mode, reviewed_scopes=reviewed)
                preview = engine.preview(core, platform, ctx, extra_dirs=batch["extra_dirs"])
                if (not isinstance(preview, dict) or not isinstance(preview.get("plan"), dict) or
                        not isinstance(preview.get("recovery"), dict) or
                        not isinstance(preview.get("plan_sha256"), str) or
                        not _HEX.fullmatch(preview["plan_sha256"]) or
                        not isinstance(preview.get("counts"), dict)):
                    raise ValueError("Invalid supplement preview result")
                plan, recovery, counts = preview["plan"], preview["recovery"], preview["counts"]
                categories = ("candidate_root", "original_empty", "file_ancestor", "obsolete_intermediate")
                if (plan.get("version") != 2 or
                        any(plan.get(field) != binding[field] for field in
                            ("session", "batch", "binding_sha256", "manifest_sha256")) or
                        not isinstance(plan.get("items"), list) or
                        engine.digest(plan) != preview["plan_sha256"] or
                        engine.digest(recovery) != plan.get("recovery_sha256") or
                        recovery.get("items") != plan["items"] or
                        set(counts) != set(categories) or any(type(counts[name]) is not int or counts[name] < 0
                                                             for name in categories)):
                    raise ValueError("Supplement preview integrity mismatch")
                planned_scopes = plan.get("scope")
                if (not isinstance(planned_scopes, list) or
                        len(planned_scopes) != len(reviewed) or
                        {(core.key(item["root"]), core.key(item["container"])) for item in planned_scopes} !=
                        {(core.key(root), core.key(container)) for root, container in reviewed}):
                    raise ValueError("Supplement plan scope differs from review")
                expected_extras = sorted(
                    ({"path": core.key(core.valid_path(item["path"])), "evidence": item["evidence"]}
                     for item in batch["extra_dirs"]), key=lambda item: item["path"])
                if plan.get("explicit_intermediates") != expected_extras:
                    raise ValueError("Supplement intermediate evidence differs from review")
                actual = {name: sum(item.get("category") == name for item in plan["items"])
                          for name in categories}
                if any(not isinstance(item, dict) or item.get("category") not in categories
                       for item in plan["items"]) or actual != counts:
                    raise ValueError("Supplement preview counts do not match items")
                if plan["items"]:
                    physical_guard(core, [{"binding_path": path, "binding": binding, "signed": {"plan": plan}}])
                    engine.persist_preview(core, ctx, preview)
                results.append({"session": batch["session"], "batch": batch["batch"],
                                "plan_sha256": preview["plan_sha256"], "counts": preview["counts"],
                                "persisted": bool(plan["items"])})
            except (Exception, KeyboardInterrupt) as exc:
                remaining = [{"session": item.get("session"), "batch": item.get("batch")}
                             for item in batches[index + 1:]]
                raise PreviewBatchError(results, batch.get("session"), batch.get("batch"), remaining, exc) from exc
    return results



class PhysicalRegistryIndex:
    """Compact target identity references for one guarded, immutable registry."""

    def __init__(self, core, entries, protection):
        protection.recheck()
        self.core = core
        self.protection = protection
        self.names = core.physical_binding_names()
        self.tracked = {tuple(item["metadata"]["identity"]) for entry in entries
                        for item in entry["signed"]["plan"]["items"]}
        self.refs = {}
        self.controls = []
        self.digests = {}
        for path, binding, _ in core.identity_registry_records():
            path_key = str(path)
            if protection.bindings.get(path_key) != binding["binding_sha256"]:
                raise ValueError("Registered binding changed while indexing identities")
            self.controls.append(core.physical_control_descriptor(path, binding))
            self.digests[path_key] = binding["binding_sha256"]
            snap = binding["snapshot"]
            for role, records in (("file", snap["files"]), ("directory", snap["directories"])):
                for item_path, metadata in records.items():
                    identity = tuple(metadata[:2])
                    if len(identity) != 2:
                        raise ValueError("Incomplete registered identity")
                    if identity in self.tracked:
                        self.refs.setdefault(identity, []).append((path_key, core.key(item_path), role))
        if core.physical_binding_names() != self.names:
            raise ValueError("Registered bindings changed during identity guard")
        protection.recheck()


def physical_guard(core, selected_batches, *, _registry_index=None):
    """Check selected V2 identities against one complete registered snapshot.

    Caller holds operation_lock. Control identities are supplied by the core's
    guarded, stable name/identity inventory; no candidate tree is scanned here.
    """
    if not selected_batches:
        raise ValueError("No selected supplement batches")
    selected = {}
    targets = []
    target_ids = set()
    target_paths = set()
    for entry in selected_batches:
        path = str(entry["binding_path"])
        if path in selected:
            raise ValueError("Duplicate selected binding")
        selected[path] = entry
        binding = entry["binding"]
        if core.binding_digest(binding) != binding["binding_sha256"]:
            raise ValueError("Selected binding digest mismatch")
        for item in entry["signed"]["plan"]["items"]:
            target_path = core.key(core.valid_path(item["path"]))
            target_id = tuple(item["metadata"]["identity"])
            if (len(target_id) != 2 or target_path in target_paths or target_id in target_ids or
                    binding["snapshot"]["directories"].get(target_path) != list(target_id)):
                raise ValueError("Supplement target identity is duplicated or not bound")
            target_paths.add(target_path)
            target_ids.add(target_id)
            targets.append((path, target_path, target_id))
    names_before = core.physical_binding_names()
    if _registry_index is None:
        index = {}
        controls = []
        binding_digests = {}
        found = set()
        for path, binding, _ in core.identity_registry_records():
            path_key = str(path)
            if path_key in selected:
                if binding["binding_sha256"] != selected[path_key]["binding"]["binding_sha256"]:
                    raise ValueError("Selected binding changed")
                found.add(path_key)
            controls.append(core.physical_control_descriptor(path, binding))
            binding_digests[path_key] = binding["binding_sha256"]
            snap = binding["snapshot"]
            for role, records in (("file", snap["files"]), ("directory", snap["directories"])):
                for item_path, metadata in records.items():
                    identity = tuple(metadata[:2])
                    if len(identity) != 2:
                        raise ValueError("Incomplete registered identity")
                    if identity in target_ids:
                        index.setdefault(identity, []).append((path_key, core.key(item_path), role))
        if found != set(selected) or core.physical_binding_names() != names_before:
            raise ValueError("Registered bindings changed during identity guard")
    else:
        _registry_index.protection._check()
        if (_registry_index.core is not core or names_before != _registry_index.names
                or not target_ids.issubset(_registry_index.tracked)):
            raise ValueError("Physical registry index is stale or incomplete")
        index, controls, binding_digests = (_registry_index.refs, _registry_index.controls,
                                            _registry_index.digests)
        if any(binding_digests.get(path) != entry["binding"]["binding_sha256"]
               for path, entry in selected.items()):
            raise ValueError("Selected binding changed")
    for owner, target_path, target_id in targets:
        refs = index.get(target_id, [])
        if (owner, target_path, "directory") not in refs:
            raise ValueError("Selected directory identity was not registered")
        if any(ref != (owner, target_path, "directory") for ref in refs):
            raise ValueError("Supplement target conflicts with another registered identity")
    control_ids = core.physical_control_identities(controls)
    if target_ids & set(control_ids):
        raise ValueError("Supplement target conflicts with a control identity")
    if _registry_index is None:
        for path, expected in binding_digests.items():
            if core.load_binding(core.Path(path))["binding_sha256"] != expected:
                raise ValueError("Registered binding changed during identity guard")
    else:
        _registry_index.protection.recheck()
    if core.physical_binding_names() != names_before:
        raise ValueError("Registered bindings changed during control guard")
    return {"bindings": len(controls), "targets": len(targets)}


def _group_phase_functions(core, selection_ids, prepare_group):
    """Build read-only preparation, commitment and protection checks."""
    fields = ("file_count", "directory_count", "logical_bytes", "v1_directory_count", "root_count",
              "empty_count", "file_ancestor_count", "intermediate_count")
    def prepare():
        entries = prepare_group(selection_ids)
        if len(entries) != len(selection_ids) or [e["selection_id"] for e in entries] != list(selection_ids):
            raise ValueError("Selected group changed")
        for entry in entries:
            if any(type(entry[field]) is not int or entry[field] < 0 for field in fields):
                raise ValueError("Invalid group total")
            if entry["mode"] not in ("future", "residual", "file_only"):
                raise ValueError("Unsupported group mode")
            if entry["mode"] == "residual" and (entry["file_count"] or entry["logical_bytes"] or entry["v1_directory_count"]):
                raise ValueError("Historical batch cannot repeat original disposition")
            counts = sum(entry[field] for field in ("root_count", "empty_count", "file_ancestor_count", "intermediate_count"))
            if entry["directory_count"] != entry["v1_directory_count"] + counts:
                raise ValueError("Directory counts do not match the selected scope")
            if entry["mode"] != "file_only":
                signed = entry.get("signed")
                if (not isinstance(signed, dict) or not isinstance(signed.get("plan"), dict) or
                        not isinstance(signed["plan"].get("items"), list) or not signed["plan"]["items"] or
                        not isinstance(signed.get("plan_sha256"), str) or not _HEX.fullmatch(signed["plan_sha256"]) or
                        counts != len(signed["plan"]["items"])):
                    raise ValueError("Independently signed supplement is required")
                categories = {"candidate_root": "root_count", "original_empty": "empty_count",
                              "file_ancestor": "file_ancestor_count", "obsolete_intermediate": "intermediate_count"}
                actual = {field: 0 for field in categories.values()}
                for item in signed["plan"]["items"]:
                    if not isinstance(item, dict) or item.get("category") not in categories:
                        raise ValueError("Invalid supplement category")
                    actual[categories[item["category"]]] += 1
                if any(actual[field] != entry[field] for field in actual):
                    raise ValueError("Supplement category counts changed")
            elif counts:
                raise ValueError("File-only batch has supplement items")
        return entries
    def commitment(entry):
        return (entry["selection_id"], entry["mode"], *(entry[field] for field in fields),
                entry["binding"]["binding_sha256"], entry.get("v1_digest"),
                (entry.get("signed") or {}).get("plan_sha256"))
    def guarded(entries, registry_index=None):
        originals = [{"id": entry["selection_id"], "path": entry["binding_path"],
                      "digest": entry["binding"]["binding_sha256"]}
                     for entry in entries if entry["mode"] in ("future", "file_only")]
        if originals:
            core.multi_recheck_registry(originals)
        supplements = [entry for entry in entries if entry["mode"] != "file_only"]
        if supplements:
            if registry_index is None:
                physical_guard(core, supplements)
            else:
                physical_guard(core, supplements, _registry_index=registry_index)
    return prepare, commitment, guarded


def _mixed_disposition_selection(core, mixed):
    """Validate only the fixed disposition selection; never authorize execution."""
    if not isinstance(mixed, tuple) or len(mixed) != 3:
        raise ValueError("Invalid mixed disposition selection")
    disposition, ids, digest = mixed
    if disposition.core is not core:
        raise ValueError("Mixed queues must share one core and lock")
    value, groups, snap, _, count, size = disposition.inspect_selection(ids, digest)
    by_id = {group["id"]: group for group in groups}
    groups = [by_id[identity] for identity in ids]
    paths = [disposition.BASE / ("receipt-" + digest + "-" + group["id"] + ".jsonl")
             for group in groups]
    return value, groups, snap, paths, count, size


_GROUP_CONFIRMATION = threading.local()


@contextlib.contextmanager
def _group_confirmation(core, phrase, commitments, cross_digest, mixed_review, disposition=None, digest=None):
    if not core.sys.stdin.isatty() or not core.sys.stdout.isatty():
        raise ValueError("Interactive terminal required")
    if getattr(_GROUP_CONFIRMATION, "commitments", None) is not None:
        raise ValueError("Confirmation is not reentrant")
    context = (disposition._terminal_confirmation(phrase, mixed_review[1], digest)
               if mixed_review is not None else contextlib.nullcontext(None))
    with context as mixed_approved:
        approved = mixed_approved if mixed_review is not None else (
            input("如确认请逐字输入 " + phrase + "；其他输入取消: ") == phrase)
        if not approved:
            yield False
            return
        _GROUP_CONFIRMATION.commitments = (tuple(commitments), cross_digest)
        try:
            yield True
        finally:
            del _GROUP_CONFIRMATION.commitments


def _terminal_notice(*args, **kwargs):
    try:
        print(*args, **kwargs)
    except Exception:
        pass


def _console_writer(core):
    """Return a console-only writer that does not acquire Python stdout's lock."""
    try:
        if not core.sys.stdin.isatty() or not core.sys.stdout.isatty():
            return None
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetConsoleMode.restype = wintypes.BOOL
        kernel.WriteConsoleW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel.WriteConsoleW.restype = wintypes.BOOL
        handle = kernel.GetStdHandle(0xfffffff5)
        mode = wintypes.DWORD()
        if not handle or not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return None
        def write(message):
            count = wintypes.DWORD()
            kernel.WriteConsoleW(handle, message, len(message), ctypes.byref(count), None)
        return write
    except Exception:
        return None


class _ProgressPulse:
    """Best-effort terminal progress without touching normal output streams."""
    def __init__(self, core, stage, interval=10, confirmed=False, _writer=None):
        import time
        self.stage = stage
        self._stop = threading.Event()
        self._worker = None
        self._confirmed = confirmed
        try:
            writer = _console_writer(core) if _writer is None else _writer
            if writer is None:
                return
            started = time.monotonic()
            def report():
                while not self._stop.wait(interval):
                    try:
                        elapsed = int(time.monotonic() - started)
                        writer(self.stage + "：仍在处理（已等待 " + str(elapsed) + " 秒；" + time.strftime("%H:%M:%S") + " 采样）。\r\n")
                    except Exception:
                        return
            self._worker = threading.Thread(target=report, daemon=True)
            self._worker.start()
        except Exception:
            self._worker = None

    def stop(self):
        try:
            self._stop.set()
            if self._worker is not None:
                self._worker.join(timeout=0.2 if self._confirmed else None)
                self._worker = None
        except Exception:
            pass


class _SilentPulse:
    stage = ""

    def stop(self):
        pass


@contextlib.contextmanager
def _progress_heartbeat(core, stage, interval=10, confirmed=False, _writer=None):
    try:
        pulse = _ProgressPulse(core, stage, interval, confirmed, _writer)
    except Exception:
        pulse = _SilentPulse()
    try:
        yield pulse
    finally:
        pulse.stop()


def orchestrate_group(core, engine, selection_ids, prepare_group, complete_original, *, protection_factory=None, _mixed=None, _cross=None):
    """Coordinate one confirmation around fully verified batch callbacks."""
    if not core.sys.stdin.isatty() or not core.sys.stdout.isatty():
        raise ValueError("Interactive terminal required")
    if not selection_ids or len(selection_ids) > 120 or len(set(selection_ids)) != len(selection_ids):
        raise ValueError("Invalid group selection")
    if (not callable(prepare_group) or not callable(complete_original)
            or (protection_factory is not None and not callable(protection_factory))):
        raise ValueError("Complete group callbacks are required")
    if any(not callable(getattr(engine, name, None)) for name in ("verify_ready", "execute", "verify_result")):
        raise RuntimeError("Supplement engine is not ready")
    if _mixed is not None:
        if (not isinstance(_mixed, tuple) or len(_mixed) != 3
                or not isinstance(_mixed[1], (list, tuple))
                or not _mixed[1] or len(selection_ids) + len(_mixed[1]) > 120):
            raise ValueError("Invalid mixed disposition selection")
        expected_cross = (_mixed[0], _mixed[2])
        if _cross is not None and _cross != expected_cross:
            raise ValueError("Mixed cross protection mismatch")
        _cross = expected_cross
    if _cross is not None:
        if (not isinstance(_cross, tuple) or len(_cross) != 2 or _cross[0].core is not core
                or not isinstance(_cross[1], str) or not _HEX.fullmatch(_cross[1])):
            raise ValueError("Invalid cross protection")
    cross_digest = _cross[1] if _cross is not None else None
    prepare, commitment, guarded = _group_phase_functions(core, selection_ids, prepare_group)
    with _progress_heartbeat(core, "正在等待保护锁并检查已登记批次") as pulse:
        with core.operation_lock():
            reviewed = prepare()
            pulse.stage = "已登记批次逐项检查结束，正在核对跨批保护"
            guarded(reviewed)
            if _cross is not None:
                _cross[0].check_legacy_cross(reviewed, cross_digest)
            mixed_review = None
            if _mixed is not None:
                disposition, mixed_ids, mixed_pin = _mixed
                mixed_review = _mixed_disposition_selection(core, _mixed)
                _, extra_groups, extra_snap, _, _, _ = mixed_review
                pulse.stage = "正在核对历史处置组与保护域"
                print("正在检查历史处置组的保护域与逐文件状态。", flush=True)
                with disposition.protections_held(extra_groups, extra_snap):
                    disposition.check_items(extra_groups, extra_snap, progress=True)
    files = sum(entry["file_count"] for entry in reviewed)
    directories = sum(entry["directory_count"] for entry in reviewed)
    size = sum(entry["logical_bytes"] for entry in reviewed)
    if mixed_review is not None:
        _, extra_groups, _, _, extra_count, extra_size = mixed_review
        _terminal_notice("确认前预检通过：已登记批次", len(reviewed), "/", len(selection_ids),
              "；历史处置组", len(extra_groups), "/", len(mixed_ids),
              "；合计", len(reviewed) + len(extra_groups), "组。尚未执行本次删除。", flush=True)
        files += extra_count
        size += extra_size
        print("新处置逐项清单:", disposition.MANIFEST, "摘要:", mixed_pin)
        for group in extra_groups:
            print("新处置组:", group["id"], "根:", group["root"], "文件:", len(group["files"]),
                  "逻辑字节:", sum(item["size"] for item in group["files"]),
                  "用途:", group["purpose"], "损失:", group["loss"])
    if _cross is not None and mixed_review is None:
        print("受保护的新队列清单:", _cross[0].MANIFEST, "摘要:", cross_digest)
    commitments = [commitment(entry) for entry in reviewed]
    names = [(entry["selection_id"], entry["binding"]["session"], entry["binding"]["batch"]) for entry in reviewed]
    for entry in reviewed:
        print("会话:", entry["binding"]["session"], "批次:", entry["binding"]["batch"],
              "状态:", entry["mode"], "文件:", entry["file_count"], "逻辑字节:", entry["logical_bytes"],
              "v1目录:", entry["v1_directory_count"], "候选根:", entry["root_count"],
              "原本空目录:", entry["empty_count"], "文件后空目录:", entry["file_ancestor_count"],
              "中间目录:", entry["intermediate_count"])
    del reviewed
    if mixed_review is None:
        print("批次数:", len(names), "文件数:", files, "目录数:", directories, "逻辑字节:", size)
    else:
        print("总组数:", len(names) + len(extra_groups), "旧批次数:", len(names),
              "新处置组数:", len(extra_groups), "文件数:", files, "目录数:", directories, "逻辑字节:", size)
    print("永久删除，不进入回收站；失败立即停止，不自动续跑。")
    if mixed_review is None:
        phrase = f"DELETE {len(names)} BATCHES {files} FILES AND {directories} DIRECTORIES PERMANENTLY"
    else:
        phrase = f"DELETE {len(names) + len(extra_groups)} GROUPS {files} FILES AND {directories} DIRECTORIES PERMANENTLY"
    with _group_confirmation(core, phrase, commitments, cross_digest, mixed_review,
                             disposition if mixed_review is not None else None,
                             mixed_pin if mixed_review is not None else None) as approved:
        if not approved:
            print("已取消，未删除任何文件。")
            return 0
        with _progress_heartbeat(core, "确认后正在处理及核验，部分项目可能已处理", confirmed=True):
            return _execute_confirmed_group(core, engine, selection_ids, complete_original, protection_factory,
                                            _mixed, mixed_review, _cross, prepare, commitment, guarded,
                                            commitments, names, extra_groups if mixed_review is not None else None,
                                            extra_count if mixed_review is not None else 0,
                                            extra_size if mixed_review is not None else 0)


def _execute_confirmed_group(core, engine, selection_ids, complete_original, protection_factory,
                             mixed, mixed_review, cross, prepare, commitment, guarded, commitments, names,
                             extra_groups, extra_count, extra_size):
    """Execute only under this thread's exact terminal-confirmed commitments."""
    cross_digest = cross[1] if cross is not None else None
    if getattr(_GROUP_CONFIRMATION, "commitments", None) != (tuple(commitments), cross_digest):
        raise ValueError("Terminal confirmation required")
    if mixed_review is not None:
        disposition, mixed_ids, mixed_pin = mixed
        if getattr(disposition._CONFIRMATION, "selection", None) != (mixed_pin, tuple(group["id"] for group in extra_groups)):
            raise ValueError("Mixed terminal confirmation required")
    completed = []
    current = None
    attempted = False
    original_verified = False
    extra_progress = {"completed": [], "active": None, "attempted": False}
    try:
        with core.operation_lock():
            refreshed = prepare()
            if [commitment(entry) for entry in refreshed] != commitments:
                raise ValueError("Selection changed after confirmation")
            guarded(refreshed)
            if cross is not None:
                cross[0].check_legacy_cross(refreshed, cross_digest)
            if mixed_review is not None:
                current_mixed = _mixed_disposition_selection(core, mixed)
                _, active_groups, active_snap, receipt_paths, active_count, active_size = current_mixed
                if ([group["id"] for group in active_groups] != [group["id"] for group in extra_groups]
                        or active_count != extra_count or active_size != extra_size):
                    raise ValueError("Mixed disposition selection changed")
                print("确认后重新核验新人工处置组。", flush=True)
                with disposition.protections_held(active_groups, active_snap) as held_protection:
                    disposition.check_items(active_groups, active_snap, progress=True)
                    if disposition.load_manifest()[1] != mixed_pin:
                        raise ValueError("Mixed manifest changed")
                    disposition.check_pin(mixed_pin)
                    disposition._execute_prechecked(active_groups, active_snap, receipt_paths, mixed_pin,
                                                     held_protection, extra_progress)
            with contextlib.ExitStack() as cross_stack:
                if cross is not None:
                    cross_disposition = cross[0]
                    cross_stack.enter_context(cross_disposition.pinned_directory_chain(str(cross_disposition.BASE)))
                    locked_manifest = cross_stack.enter_context(cross_disposition.pinned_json(str(cross_disposition.MANIFEST), cross_disposition.LIMIT))
                    locked_pin = cross_stack.enter_context(cross_disposition.pinned_json(str(cross_disposition.PIN), 65536))
                    if (cross_disposition.hashlib.sha256(cross_disposition.canonical(locked_manifest)).hexdigest() != cross_digest
                            or locked_pin != {"version": 1, "manifest_sha256": cross_digest}
                            or type(locked_pin.get("version")) is not int):
                        raise ValueError("Cross queue controls changed")
                    cross_disposition.check_legacy_cross_value(refreshed, locked_manifest)
                protection = protection_factory() if protection_factory is not None else None
                try:
                    supplements = [entry for entry in refreshed if entry["mode"] != "file_only"]
                    registry_index = (PhysicalRegistryIndex(core, supplements, protection)
                                      if protection is not None and supplements else None)
                    for number, entry in enumerate(refreshed, 1):
                        current = entry
                        if protection is not None:
                            protection.recheck()
                            entry["_group_protection"] = protection
                        attempted = False
                        original_verified = entry["mode"] == "residual"
                        print(f"已登记批次执行 [{number}/{len(refreshed)}] 会话: {entry['binding']['session']} 批次: {entry['binding']['batch']}", flush=True)
                        guarded([entry], registry_index)
                        if entry["mode"] != "residual":
                            attempted = True
                            original = complete_original(entry)
                            if not isinstance(original, dict) or original.get("verified") is not True:
                                raise ValueError("Original stage was not completely verified")
                            verified_ctx = original.get("ctx")
                            if entry["mode"] != "file_only" and verified_ctx is None:
                                raise ValueError("Verified original context is required")
                            original_verified = True
                        else:
                            verified_ctx = entry["ctx"]
                        if entry["mode"] != "file_only":
                            if entry["mode"] == "future":
                                if registry_index is None:
                                    physical_guard(core, [entry])
                                else:
                                    physical_guard(core, [entry], _registry_index=registry_index)
                            protection_kw = ({"_group_protection": protection} if protection is not None else {})
                            engine.verify_ready(core, entry["platform"], verified_ctx, entry["signed"],
                                                phase="before_disposition", **protection_kw)
                            attempted = True
                            engine.execute(core, entry["platform"], verified_ctx, entry["signed"], **protection_kw)
                            result = engine.verify_result(core, entry["platform"], verified_ctx,
                                                          plan_sha256=entry["signed"]["plan_sha256"], **protection_kw)
                            if (not isinstance(result, dict) or result.get("status") != "verified" or
                                    result.get("plan_sha256") != entry["signed"]["plan_sha256"] or
                                    type(result.get("directories")) is not int or
                                    result["directories"] != len(entry["signed"]["plan"]["items"])):
                                raise ValueError("Supplement receipt is not verified")
                        if protection is not None:
                            protection.recheck()
                            entry.pop("_group_protection", None)
                        completed.append((entry["selection_id"], entry["binding"]["session"], entry["binding"]["batch"]))
                        print(f"已登记批次执行 [{number}/{len(refreshed)}] 已核验: {entry['binding']['session']}/{entry['binding']['batch']}", flush=True)
                        refreshed[number - 1] = None
                finally:
                    if protection is not None and protection.active:
                        protection.close(verify=False)
                current = None
    except (Exception, KeyboardInterrupt) as exc:
        print("已停止:", type(exc).__name__)
        if mixed_review is not None:
            print("新处置回执已记录组（待核验）:", ", ".join(extra_progress["completed"]) or "无")
            if extra_progress["active"] is not None:
                print("新处置失败组:", extra_progress["active"],
                      "；可能部分执行，须核验回执" if extra_progress["attempted"] else "；未确认执行")
            remaining_extra = [group["id"] for group in extra_groups
                               if group["id"] not in extra_progress["completed"] and group["id"] != extra_progress["active"]]
            print("新处置未执行组:", ", ".join(remaining_extra) or "无")
        print("已核验批次:", ", ".join(session + "/" + batch for _, session, batch in completed) or "无")
        if current is not None:
            print("失败批次:", current["binding"]["session"] + "/" + current["binding"]["batch"],
                  "；可能部分执行" if attempted else "；尚未执行")
            if original_verified and current["mode"] != "file_only":
                print("原文件及所需 v1 目录已核验；补充目录未完成或未核验。")
            elif current.get("_file_verified"):
                print("文件回执已核验；v1 目录或后续补充阶段未完成或未核验。")
        failed_id = current["selection_id"] if current is not None else None
        completed_ids = {selection_id for selection_id, _, _ in completed}
        remaining = [session + "/" + batch for selection_id, session, batch in names
                     if selection_id not in completed_ids and selection_id != failed_id]
        print("未执行批次:", ", ".join(remaining) or "无")
        return 1
    if mixed_review is not None:
        _terminal_notice("本次执行阶段结束：已登记批次已核验", len(completed), "/", len(names),
              "；历史处置回执已记录", len(extra_progress["completed"]), "/", len(extra_groups),
              "；合计", len(completed) + len(extra_progress["completed"]),
              "组。历史处置实物仍需只读核验。", flush=True)
    return 0
