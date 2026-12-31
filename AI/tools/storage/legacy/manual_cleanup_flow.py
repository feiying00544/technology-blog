"""Control records and orchestration for separately approved directory cleanup."""
import contextlib
import hashlib
import json


def _encoded(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_encoded(value)).hexdigest()


def compose_directory_plan(binding, platform_plan, file_receipt_sha256=None):
    """Bind the platform prediction to the immutable file cleanup scope."""
    if (not isinstance(platform_plan, dict) or platform_plan.get("version") != 1
            or platform_plan.get("binding_sha256") != binding["binding_sha256"]
            or platform_plan.get("mode") not in ("future", "completed")
            or not isinstance(platform_plan.get("items"), list)):
        raise ValueError("Invalid platform directory plan")
    if platform_plan["mode"] == "completed" and not file_receipt_sha256:
        raise ValueError("Completed mode requires an independently verified file receipt")
    if platform_plan["mode"] == "future" and file_receipt_sha256 is not None:
        raise ValueError("Future mode cannot bind a prior file receipt")
    return {"version": 1, "binding_sha256": binding["binding_sha256"],
            "manifest_sha256": binding["manifest_sha256"],
            "session": binding["session"], "batch": binding["batch"],
            "file_receipt_sha256": file_receipt_sha256,
            "platform_plan": platform_plan}


def directory_plan_digest(plan):
    return _digest(plan)


def compare_snapshot_with_removed(before, after, missing_files, removed_dirs):
    """The only additional allowed difference is an exact directory set."""
    absent = set(missing_files)
    removed = set(removed_dirs)
    if not removed.issubset(before["directories"]):
        raise ValueError("Removed directory not in original snapshot")
    expected_files = {p: v for p, v in before["files"].items() if p not in absent}
    expected_dirs = {p: v for p, v in before["directories"].items() if p not in removed}
    expected_roots = {root: sorted(set(paths) - absent)
                      for root, paths in before["root_files"].items()}
    if (expected_files != after["files"] or expected_dirs != after["directories"]
            or expected_roots != after["root_files"]
            or before["extra_keeper_sha256"] != after["extra_keeper_sha256"]):
        raise ValueError("File, directory or tree membership drift")


def parse_directory_receipt(data, plan_digest, items, key):
    """Accept only a complete ordered receipt tied to the independent plan."""
    if not isinstance(data, bytes) or not data.endswith(b"\n"):
        raise ValueError("Directory receipt is incomplete")
    try:
        events = [json.loads(line) for line in data.splitlines()]
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Directory receipt is invalid") from exc
    if (len(events) != 2 * len(items) + 2 or not events
            or not all(isinstance(event, dict) for event in events)):
        raise ValueError("Directory receipt has unexpected length")
    start = events[0]
    if (start.get("event") != "start" or start.get("plan_sha256") != plan_digest
            or start.get("count") != len(items)):
        raise ValueError("Directory receipt start does not match plan")
    paths = []
    seen = set()
    for index, item in enumerate(items):
        path = item["path"]
        path_key = key(path)
        if path_key in seen:
            raise ValueError("Duplicate directory in plan")
        seen.add(path_key)
        intent, success = events[2 * index + 1:2 * index + 3]
        if (intent.get("event") != "intent" or intent.get("path") != path
                or success.get("event") != "success" or success.get("path") != path):
            raise ValueError("Directory receipt does not match plan order")
        paths.append(path_key)
    complete = events[-1]
    if complete.get("event") != "complete" or complete.get("count") != len(items):
        raise ValueError("Directory receipt did not complete")
    return paths


def make_recovery_map(binding, platform_plan):
    if platform_plan.get("binding_sha256") != binding["binding_sha256"]:
        raise ValueError("Recovery map association mismatch")
    return {"version": 1, "binding_sha256": binding["binding_sha256"],
            "manifest_sha256": binding["manifest_sha256"],
            "session": binding["session"], "batch": binding["batch"],
            "mode": platform_plan["mode"], "items": platform_plan["items"]}


def bind_recovery(plan, recovery):
    if any(plan.get(field) != recovery.get(field)
           for field in ("binding_sha256", "manifest_sha256", "session", "batch")):
        raise ValueError("Recovery map binding mismatch")
    if plan["platform_plan"]["items"] != recovery.get("items"):
        raise ValueError("Recovery map items mismatch")
    return {**plan, "recovery_sha256": _digest(recovery)}


def batch_identity(binding):
    return _digest([binding["session"], binding["batch"], binding["binding_sha256"]])


def exact_control_paths(core, binding, digest):
    if not isinstance(digest, str) or not core.SHA_PATTERN.fullmatch(digest):
        raise ValueError("An exact plan digest is required")
    stem = batch_identity(binding) + "-" + digest
    return {"plan": core.VERIFY / ("directory-plan-" + stem + ".json"),
            "recovery": core.VERIFY / ("directory-recovery-" + stem + ".json"),
            "receipt": core.VERIFY / ("directory-receipt-" + stem + ".jsonl"),
            "pin": core.ntpath.join(core.ntpath.dirname(binding["manifest_path"]),
                                    "directory-pin-" + stem + ".json")}


def persist_plan(core, binding, plan, recovery):
    """Caller holds the operation lock and has verified the current prediction."""
    if not plan["platform_plan"]["items"]:
        raise ValueError("An empty preview must not create control records")
    if _digest(recovery) != plan.get("recovery_sha256"):
        raise ValueError("Recovery map digest mismatch")
    digest = _digest(plan)
    targets = exact_control_paths(core, binding, digest)
    for name in ("plan", "recovery", "receipt", "pin"):
        if core.exists_checked(str(targets[name])):
            raise ValueError("Control record already exists; never overwrite")
    core.write_binding(targets["recovery"], _encoded(recovery) + b"\n")
    core.write_binding(targets["plan"], _encoded(plan) + b"\n")
    return digest, targets


def load_exact_plan(core, binding, digest):
    targets = exact_control_paths(core, binding, digest)
    data = core.read_control(str(targets["plan"]))
    recovery_data = core.read_control(str(targets["recovery"]))
    try:
        plan = json.loads(data.decode("utf-8"))
        recovery = json.loads(recovery_data.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid directory controls") from exc
    if data != _encoded(plan) + b"\n" or recovery_data != _encoded(recovery) + b"\n":
        raise ValueError("Directory controls are not canonical")
    if _digest(plan) != digest or _digest(recovery) != plan.get("recovery_sha256"):
        raise ValueError("Directory control digest mismatch")
    if any(plan.get(field) != binding[field] for field in
           ("session", "batch", "binding_sha256", "manifest_sha256")):
        raise ValueError("Directory plan is associated with a different binding")
    if bind_recovery({k: v for k, v in plan.items() if k != "recovery_sha256"}, recovery) != plan:
        raise ValueError("Recovery map does not match directory plan")
    return plan, targets


def any_directory_receipt(core, binding):
    pattern = "directory-receipt-" + batch_identity(binding) + "-*.jsonl"
    return any(core.exists_checked(str(path)) for path in core.VERIFY.glob(pattern))


def expected_pin(binding, digest):
    return {"version": 1, "session": binding["session"], "batch": binding["batch"],
            "binding_sha256": binding["binding_sha256"], "plan_sha256": digest}


def save_directory_pin(core, binding, digest):
    """Caller independently reviewed the digest and revalidated under lock."""
    plan, paths = load_exact_plan(core, binding, digest)
    if not plan["platform_plan"]["items"] or any_directory_receipt(core, binding):
        raise ValueError("Empty plan or directory execution already attempted")
    target = paths["pin"]
    for _, existing in core.list_bindings():
        for root in existing["candidate_roots"]:
            if core.key(target) == core.key(root) or core.under(target, root):
                raise ValueError("Directory pin must be outside candidate roots")
    guard = core.Guard()
    try:
        guard.directory(core.ntpath.dirname(target))
        flags = core.os.O_CREAT | core.os.O_EXCL | core.os.O_WRONLY | core.os.O_BINARY
        fd = core.os.open(core.extended(target), flags, 0o600)
        with core.os.fdopen(fd, "wb") as stream:
            stream.write(_encoded(expected_pin(binding, digest)) + b"\n")
            stream.flush()
            core.os.fsync(stream.fileno())
    finally:
        guard.close()
    return target


def read_directory_pin(core, binding, digest):
    path = exact_control_paths(core, binding, digest)["pin"]
    raw = core.read_control(path)
    if raw != _encoded(expected_pin(binding, digest)) + b"\n":
        raise ValueError("Directory pin mismatch")
    return path


def protected_paths(core, binding_path, binding):
    paths = {str(core.VERIFY), str(binding_path), binding["manifest_path"],
             core.pin_filename(binding), str(core.receipt_path(binding_path))}
    paths.update(binding["keeper_paths"])
    for field in ("directories_path", "legacy_script", "legacy_receipt"):
        if binding.get(field):
            paths.add(binding[field])
    for other_path, other in core.list_bindings():
        paths.update(other["keeper_paths"])
        paths.update((str(other_path), other["manifest_path"],
                      core.pin_filename(other), str(core.receipt_path(other_path))))
        for field in ("directories_path", "legacy_script", "legacy_receipt"):
            if other.get(field):
                paths.add(other[field])
        if other["binding_sha256"] != binding["binding_sha256"]:
            paths.update(other["candidate_roots"])
            paths.update(other["candidate_paths"])
    return sorted(paths, key=core.key)



class GroupProtectionIndex:
    """Independent binding protection, scoped to one held operation lock."""

    def __init__(self, core):
        import hashlib
        import json
        import ntpath
        if not core.operation_lock_held():
            raise ValueError("Protection index requires the operation lock")
        self.core = core
        self.token = core.operation_lock_token()
        if self.token is None:
            raise ValueError("Protection index requires a lock identity")
        self.active = True
        self.records = core.list_bindings()
        self.names = core.physical_binding_names()
        if {path.name.casefold() for path, _ in self.records} != set(self.names):
            raise ValueError("Registered bindings changed while indexing")
        from collections import Counter, defaultdict
        self.bytes = {}
        self.validated = {}
        self.shared = {str(core.VERIFY)}
        self.candidates = Counter()
        self.by_digest = defaultdict(set)
        self.bindings = {}
        for path, binding in self.records:
            data = core.read_control(str(path), list_directories=True)
            if json.loads(data.decode("utf-8")) != binding:
                raise ValueError("Registered binding changed while indexing")
            self.bytes[str(path)] = hashlib.sha256(data).digest()
            self.bindings[str(path)] = binding["binding_sha256"]
            self.shared.update(binding["keeper_paths"])
            self.shared.update((str(path), binding["manifest_path"],
                                core.pin_filename(binding), str(core.receipt_path(path))))
            self.shared.update(binding[field] for field in
                               ("directories_path", "legacy_script", "legacy_receipt")
                               if binding.get(field))
            roots = binding["candidate_roots"]
            root_keys = {core.key(core.valid_path(root)) for root in roots}
            for candidate in binding["candidate_paths"]:
                checked = core.key(core.valid_path(candidate))
                parent = ntpath.dirname(checked)
                while parent not in root_keys:
                    previous = parent
                    parent = ntpath.dirname(parent)
                    if parent == previous:
                        raise ValueError("Registered candidate is outside its protected roots")
            self.by_digest[binding["binding_sha256"]].update(roots)
        for values in self.by_digest.values():
            self.candidates.update(values)
        if core.physical_binding_names() != self.names:
            raise ValueError("Registered bindings changed while indexing")
        self.records = ()

    def _check(self):
        if (not self.active or not self.core.operation_lock_held()
                or self.core.operation_lock_token() is not self.token):
            raise ValueError("Protection index is outside its operation lock")

    def validate_records(self, records):
        """Bind classified records to this lock's exact registered snapshot."""
        self._check()
        seen = {}
        for path, binding in records:
            path = str(path)
            if path in seen:
                raise ValueError("Duplicate registered binding during group preview")
            seen[path] = binding["binding_sha256"]
        if seen != self.bindings:
            raise ValueError("Registered bindings changed during group preview")

    def paths(self, binding_path, binding):
        self._check()
        identity = binding["binding_sha256"]
        if self.bindings.get(str(binding_path)) != identity:
            raise ValueError("Selected binding is absent from protection index")
        excluded = self.by_digest[identity]
        return self.shared | {path for path, count in self.candidates.items()
                              if count > (1 if path in excluded else 0)}

    def valid_key(self, path):
        self._check()
        if path not in self.validated:
            self.validated[path] = self.core.key(self.core.valid_path(path))
        return self.validated[path]

    def recheck(self):
        import hashlib
        self._check()
        if self.core.physical_binding_names() != self.names:
            raise ValueError("Registered bindings changed during group preview")
        for path, expected in self.bytes.items():
            data = self.core.read_control(path, list_directories=True)
            if hashlib.sha256(data).digest() != expected:
                raise ValueError("Registered binding changed during group preview")
        if self.core.physical_binding_names() != self.names:
            raise ValueError("Registered bindings changed during group preview")

    def close(self, *, verify):
        self._check()
        try:
            if verify:
                self.recheck()
        finally:
            self.active = False
            self.records = ()
            self.shared.clear()
            self.candidates.clear()
            self.by_digest.clear()
            self.bindings.clear()
            self.validated.clear()


def load_file_state(core, session, batch):
    path, binding = core.resolve_binding(session, batch)
    parsed, dirs, dirs_sha = core.load_manifest(binding["manifest_path"], binding["manifest_sha256"],
                                                  binding["directories_sha256"])
    if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"]
            or dirs != binding["directories_path"] or dirs_sha != binding["directories_sha256"]):
        raise ValueError("Manifest and binding mismatch")
    if binding["legacy_script"] and core.legacy_gate(
            binding["manifest_path"], binding["manifest_sha256"]) != (
            binding["legacy_script"], binding["legacy_script_sha256"], binding["legacy_receipt"]):
        raise ValueError("Legacy receipt gate changed")
    completed = core.receipt_exists(path, binding)
    if completed and core.read_pin(binding) != binding["binding_sha256"]:
        raise ValueError("Historical file pin mismatch")
    guard = core.Guard()
    try:
        observed, missing = core.snapshot(parsed, guard, partial=completed)
        core.compare_snapshot(binding["snapshot"], observed, missing)
        if completed and not core.inspect_receipts(path, binding, parsed, missing):
            raise ValueError("File receipt is not complete")
    finally:
        guard.close()
    receipt_sha = None
    if completed:
        receipt = str(core.receipt_path(path))
        if not core.exists_checked(receipt):
            receipt = binding["legacy_receipt"]
        receipt_sha = hashlib.sha256(core.read_control(receipt)).hexdigest()
    return path, binding, parsed, completed, receipt_sha


def preview_directories(core, platform, session, batch):
    with core.operation_lock():
        path, binding, parsed, completed, receipt_sha = load_file_state(core, session, batch)
        if any_directory_receipt(core, binding):
            raise ValueError("A directory attempt already exists; manual reconciliation required")
        protected = protected_paths(core, path, binding)
        mode = "completed" if completed else "future"
        predicted = platform.predict_candidates(binding, parsed, protected, mode)
        phase = "preview_completed" if completed else "preview_future"
        platform.verify_plan(predicted, binding, parsed, protected, phase)
        print("目录候选:", len(predicted["items"]))
        counts = core.collections.Counter(item["root"] for item in predicted["items"])
        for root, count in sorted(counts.items(), key=lambda entry: core.key(entry[0])):
            print("候选根:", root, "子目录:", count)
        print("保护范围：候选根、保留件、控制记录和其他批次。")
        if not predicted["items"]:
            print("零候选：只读预演，未创建计划。")
            return 0
        plan = compose_directory_plan(binding, predicted, receipt_sha)
        recovery = make_recovery_map(binding, predicted)
        plan = bind_recovery(plan, recovery)
        digest, paths = persist_plan(core, binding, plan, recovery)
        print("目录计划 SHA-256:", digest)
        print("目录计划:", paths["plan"], "恢复映射:", paths["recovery"])
        print("独立审阅后才可签署；预演不授权删除。")
        return 0


def seal_directories(core, platform, session, batch, digest):
    with core.operation_lock():
        path, binding, parsed, completed, receipt_sha = load_file_state(core, session, batch)
        plan, _ = load_exact_plan(core, binding, digest)
        if core.read_pin(binding) != binding["binding_sha256"]:
            raise ValueError("File pin mismatch")
        platform_plan = plan["platform_plan"]
        mode = "completed" if completed else "future"
        if platform_plan["mode"] != mode or plan["file_receipt_sha256"] != receipt_sha:
            raise ValueError("File stage changed since directory preview")
        phase = "preview_completed" if completed else "preview_future"
        platform.verify_plan(platform_plan, binding, parsed, protected_paths(core, path, binding), phase)
        pin = save_directory_pin(core, binding, digest)
        print("独立目录确认记录已保存:", pin)
        return 0


def verify_directory_result(core, platform, binding_path, binding, parsed, *, protected=None):
    if core.read_pin(binding) != binding["binding_sha256"]:
        raise ValueError("File pin mismatch")
    prefix = "directory-receipt-" + batch_identity(binding) + "-"
    matches = list(core.VERIFY.glob(prefix + "*.jsonl"))
    if len(matches) != 1:
        raise ValueError("Expected exactly one directory receipt")
    digest = matches[0].name[len(prefix):-len(".jsonl")]
    plan, paths = load_exact_plan(core, binding, digest)
    if paths["receipt"] != matches[0]:
        raise ValueError("Directory receipt location mismatch")
    read_directory_pin(core, binding, digest)
    removed = parse_directory_receipt(core.read_control(str(matches[0])), digest,
                                      plan["platform_plan"]["items"], core.key)
    guard = core.Guard()
    try:
        observed, missing = core.snapshot(parsed, guard, partial=True)
        compare_snapshot_with_removed(binding["snapshot"], observed, missing, removed)
        if not core.inspect_receipts(binding_path, binding, parsed, missing):
            raise ValueError("File receipt did not verify")
    finally:
        guard.close()
    if plan["platform_plan"]["mode"] == "completed":
        source = str(core.receipt_path(binding_path))
        if not core.exists_checked(source):
            source = binding["legacy_receipt"]
        if hashlib.sha256(core.read_control(source)).hexdigest() != plan["file_receipt_sha256"]:
            raise ValueError("File receipt changed")
    if protected is None:
        protected = protected_paths(core, binding_path, binding)
    platform.verify_plan(plan["platform_plan"], binding, parsed, protected, "verify", removed)
    print("目录回执和精确目录差集核验通过:", len(removed))
    return 0


def select_sealed_plan(core, binding):
    prefix = "directory-plan-" + batch_identity(binding) + "-"
    choices = []
    for file in sorted(core.VERIFY.glob(prefix + "*.json")):
        digest = file.name[len(prefix):-len(".json")]
        plan, paths = load_exact_plan(core, binding, digest)
        try:
            read_directory_pin(core, binding, digest)
        except FileNotFoundError:
            continue
        choices.append((digest, plan, paths))
    if not choices:
        raise ValueError("没有已独立签署的目录计划")
    if len(choices) == 1:
        return choices[0]
    for index, (digest, plan, _) in enumerate(choices, 1):
        print(f"[{index}] {digest} | 目录 {len(plan['platform_plan']['items'])} 项")
    choice = input("选择计划编号；输入 0 取消: ").strip()
    if choice in ("", "0"):
        return None
    if not choice.isascii() or not choice.isdecimal() or not 1 <= int(choice) <= len(choices):
        raise ValueError("无效计划编号")
    return choices[int(choice) - 1]


@contextlib.contextmanager
def hold_directory_controls(core, paths, plan, binding, digest):
    guards = []
    expected = ((paths["plan"], _encoded(plan) + b"\n"),
                (paths["recovery"], _encoded(make_recovery_map(binding, plan["platform_plan"])) + b"\n"),
                (paths["pin"], _encoded(expected_pin(binding, digest)) + b"\n"))
    try:
        for path, wanted in expected:
            raw = core.read_control(str(path))
            if raw != wanted:
                raise ValueError("Directory control changed before locking")
            guard = core.Guard()
            guards.append(guard)
            guard.file(str(path), len(raw), hashlib.sha256(raw).hexdigest(), candidate=True)
        yield
    finally:
        for guard in reversed(guards):
            guard.close()


def manual_directories(core, platform, session, batch, selected_path, selected_binding, selected_completed,
                       selection_check=None):
    if not core.sys.stdin.isatty() or not core.sys.stdout.isatty():
        raise ValueError("目录回收仅允许用户在交互式终端操作")
    with core.operation_lock():
        if selection_check is not None:
            selection_check()
        path, binding, parsed, completed, receipt_sha = load_file_state(core, session, batch)
        if path != selected_path or binding != selected_binding or completed != selected_completed:
            raise ValueError("选择后的批次或文件回执状态发生变化")
        if any_directory_receipt(core, binding):
            raise ValueError("A directory attempt already exists")
        choice = select_sealed_plan(core, binding)
        if choice is None:
            return 0
        digest, plan, paths = choice
        pp = plan["platform_plan"]
        if pp["mode"] != ("completed" if completed else "future") or plan["file_receipt_sha256"] != receipt_sha:
            raise ValueError("File stage differs from reviewed plan")
        if core.read_pin(binding) != binding["binding_sha256"]:
            raise ValueError("File pin mismatch")
        protected = protected_paths(core, path, binding)
        phase = "preview_completed" if completed else "preview_future"
        platform.verify_plan(pp, binding, parsed, protected, phase)
        if completed:
            print("批次:", binding["batch"], "绑定:", binding["binding_sha256"][:12])
            print("历史文件已核验，目录阶段不删除文件。")
        else:
            core.manual_review_details(binding, parsed, combined=True)
        print("文件:", 0 if completed else binding["count"], "目录:", len(pp["items"]))
        print("目录计划:", paths["plan"], "恢复映射:", paths["recovery"])
        print("目录计划 SHA-256:", digest)
        counts = core.collections.Counter(item["root"] for item in pp["items"])
        for root, count in sorted(counts.items(), key=lambda entry: core.key(entry[0])):
            print("候选根:", root, "子目录:", count)
        print("保护候选根、保留件、控制记录及其他批次。")
        print("仅限已停止写入的可信本机归档；永久删除，不进入回收站。")
        print("恢复元数据不包含 SACL，恢复后目录身份可能改变。")
        phrase = "DELETE " + str(0 if completed else binding["count"]) + " FILES AND " + str(len(pp["items"])) + " DIRECTORIES PERMANENTLY"
        if input("如确认，请逐字输入 " + phrase + "；其他输入取消: ") != phrase:
            print("已取消。")
            return 0
        if selection_check is not None:
            selection_check()
        if load_file_state(core, session, batch) != (path, binding, parsed, completed, receipt_sha):
            raise ValueError("State changed after confirmation")
        current, _ = load_exact_plan(core, binding, digest)
        if current != plan or any_directory_receipt(core, binding):
            raise ValueError("Directory plan or receipt changed")
        read_directory_pin(core, binding, digest)
        protected = protected_paths(core, path, binding)
        platform.verify_plan(pp, binding, parsed, protected, phase)
        with hold_directory_controls(core, paths, plan, binding, digest):
            if selection_check is not None:
                selection_check()
            if not completed:
                if core.read_pin(binding) != binding["binding_sha256"]:
                    raise ValueError("File pin changed")
                guard = core.Guard()
                try:
                    observed, missing = core.snapshot(parsed, guard, for_delete=True)
                    core.compare_snapshot(binding["snapshot"], observed, missing)
                    core.execute(path, binding, parsed, guard, confirmed=True)
                finally:
                    guard.close()
                np, nb, nparsed, done, _ = load_file_state(core, session, batch)
                if (np, nb, nparsed, done) != (path, binding, parsed, True):
                    raise ValueError("File stage did not complete")
            execute_directory_items(core, platform, path, binding, parsed, digest, plan, paths, protected)
        return 2


def execute_directory_items(core, platform, binding_path, binding, parsed, digest, plan, paths, protected):
    pp, items = plan["platform_plan"], plan["platform_plan"]["items"]
    platform.verify_plan(pp, binding, parsed, protected, "execute")
    if any_directory_receipt(core, binding):
        raise ValueError("Directory receipt already exists")
    limit = 4096 + sum(2 * len(_encoded(item["path"])) + 512 for item in items)
    if limit > core.RECEIPT_LIMIT:
        raise ValueError("Directory receipt exceeds limit")
    budget = core.budget_modules()
    removed = []
    file_parents = {core.ntpath.dirname(p) for p in binding["candidate_paths"]}
    removed_parents = set()
    with budget.run_worktree_budget.shared_write_guard(core.PROJECT, limit, 1):
        budget.enforce(core.PROJECT, paths["receipt"], limit, 1)
        flags = core.os.O_CREAT | core.os.O_EXCL | core.os.O_WRONLY | core.os.O_BINARY
        fd = core.os.open(str(paths["receipt"]), flags, 0o600)
        with core.os.fdopen(fd, "wb") as stream:
            streams = [stream]
            core.append_event(streams, "start", plan_sha256=digest, count=len(items))
            try:
                for item in items:
                    with platform.open_verified_target(item, pp, protected, removed) as target:
                        changed_child = item["path"] in removed_parents
                        changed_file = pp["mode"] == "future" and item["path"] in file_parents
                        if not (changed_child or changed_file) and target.metadata["written"] != item["metadata"]["written"]:
                            raise ValueError("Directory write time changed")
                        core.append_event(streams, "intent", path=item["path"])
                        platform.dispose_empty_directory(target)
                    if core.exists_checked(item["path"]):
                        raise ValueError("Directory disappearance is not confirmed")
                    core.append_event(streams, "success", path=item["path"])
                    removed.append(core.key(item["path"]))
                    removed_parents.add(core.ntpath.dirname(item["path"]))
                platform.verify_plan(pp, binding, parsed, protected, "verify", removed)
                guard = core.Guard()
                try:
                    observed, missing = core.snapshot(parsed, guard, partial=True)
                    compare_snapshot_with_removed(binding["snapshot"], observed, missing, removed)
                    if not core.inspect_receipts(binding_path, binding, parsed, missing):
                        raise ValueError("File receipt failed final verification")
                    if pp["mode"] == "completed":
                        source = str(core.receipt_path(binding_path))
                        if not core.exists_checked(source):
                            source = binding["legacy_receipt"]
                        if hashlib.sha256(core.read_control(source)).hexdigest() != plan["file_receipt_sha256"]:
                            raise ValueError("Historical file receipt changed")
                finally:
                    guard.close()
                core.append_event(streams, "complete", count=len(removed))
            except BaseException as exc:
                try:
                    core.append_event(streams, "interrupted", completed=len(removed), error=type(exc).__name__)
                except BaseException:
                    pass
                raise
    print("目录回执:", paths["receipt"])
