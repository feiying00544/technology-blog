"""Review-only classification of V2 inventory rows; no filesystem access."""
import re

_PROJECTS = {"go-tool", "mini-game", "education_project"}
_PROFILES = _PROJECTS | {"codex", "chatgpt", "generic"}


def _parts(path):
    return tuple(part.casefold() for part in path.replace("\\", "/").split("/") if part and part != ".")


def _inside(path, prefix):
    return path[:len(prefix)] == prefix


def build_context(profile, rows, source_path=""):
    if profile not in _PROFILES:
        raise ValueError("unknown profile")
    source = _parts(source_path)
    aliases = {"go-tool": ("go-tool",), "mini-game": ("mini-game",),
               "education_project": ("education_project",),
               "codex": (".codex", "codex"), "chatgpt": ("chatgpt",)}
    positions = [i for i, part in enumerate(source) if part in aliases.get(profile, ()) or (profile in ("codex", "chatgpt") and part.startswith("openai." + profile + "_"))]
    history_root = profile in ("codex", "chatgpt") and source and source[-1] in ("sessions", "archived_sessions")
    # An explicit non-matching source cannot be assumed to be a project root.
    valid = not source or bool(positions) or bool(history_root) or profile == "generic"
    prefix = source[positions[-1] + 1:] if positions else ((source[-1],) if history_root else ())
    entries = {}
    aliases_seen = set()
    for row in rows:
        key = prefix + _parts(row.get("path", ""))
        if key in entries:
            aliases_seen.add(key)
        entries[key] = row
    uncertain = set()
    for key in aliases_seen:
        uncertain.update(key[:i] for i in range(len(key) + 1))
    for path, row in entries.items():
        if row.get("kind") in ("error", "skipped"):
            uncertain.update(path[:i] for i in range(len(path) + 1))
    buckets = {}
    for path, item in entries.items():
        if (len(path) == 8 and path[:2] == ("output", "test-runs") and
                path[3] == "invocations" and path[5] == "tmp" and
                re.fullmatch(r"go-build[0-9]+", path[6]) and
                re.fullmatch(r"b[0-9]{3,}", path[7]) and item.get("kind") == "directory"):
            buckets[path[:7]] = buckets.get(path[:7], 0) + 1
    copy_projects = set()
    for path, item in entries.items():
        if (_inside(path, ("resource", "verify")) and path[-1:] == ("minibattle",)
                and item.get("kind") == "directory"
                and entries.get(path + ("assets",), {}).get("kind") == "directory"
                and any(entries.get(path + (marker,), {}).get("kind") == "file"
                        for marker in ("package.json", "project.json"))):
            copy_projects.add(path)
    return {"profile": profile, "entries": entries, "prefix": prefix,
            "source": source, "raw_source": source_path, "valid": valid, "uncertain": uncertain,
            "aliases": aliases_seen, "copy_projects": copy_projects, "buckets": buckets}


def independent_build_candidate(row, context):
    """Identify a possible private build product without proving ownership or safety."""
    if context.get("profile") != "go-tool" or row.get("kind") != "file":
        return None
    relative = row.get("path", "")
    if not isinstance(relative, str) or "\\" in relative or any(x in ("", ".", "..") for x in relative.split("/")):
        return None
    source = context.get("raw_source", "").replace("\\", "/").rstrip("/")
    full = source + "/" + relative
    match = re.fullmatch(r"(?i:f:/(?:tmp|code/go-tool/output/independent)/go-tool-session-build-)([A-Za-z0-9][A-Za-z0-9._-]{0,63})/wb-[0-9a-f]{32}/(.+)", full)
    if not match or match.group(1).endswith(".") or match.group(1).casefold() == "archive-runtime":
        return None
    path = match.group(2)
    parts = path.lower().split("/")
    protected = {".git", ".ssh", ".aws", ".gnupg", ".codex", ".config", ".env", "id_rsa", "id_ed25519", "data", "recovery", "backups"}
    if any(p in protected or p.startswith(".env.") or re.search(r"(?:^|[._-])(credentials?|secrets?|tokens?|passwords?|private[._-]?keys?)(?:$|[._-])", p) or p.endswith((".key", ".pem", ".p12", ".pfx", ".crt", ".cer", ".dpapi", ".kdbx", ".db", ".sqlite", ".sqlite3")) for p in parts):
        return None
    cache = re.fullmatch(r"gocache/([0-9a-f]{2})/([0-9a-f]{64})-[ad]", path)
    if cache and cache.group(1) == cache.group(2)[:2]:
        return "gocache"
    if re.fullmatch(r"tmp/go-build[0-9]+/b[0-9]+/(_pkg_\.a|[A-Za-z0-9_.-]+\.o|importcfg(?:\.link)?)", path):
        return "tmp"
    if re.fullmatch(r"gomodcache/cache/download/.+\.(zip|ziphash|mod|info)", path):
        return "gomodcache"
    if path == "out/go-tool.exe":
        return "executable"
    return None


def _result(tier, rule, purpose, keep, rebuild, review):
    return dict(tier=tier, rule=rule, purpose=purpose, keep_reason=keep,
                rebuild=rebuild, review=review)


def classify(row, context):
    p = context["prefix"] + _parts(row.get("path", ""))
    kind = row.get("kind")
    entries = context["entries"]
    full = context["source"] + _parts(row.get("path", ""))
    name = p[-1] if p else (full[-1] if full else "")
    def out(tier, rule, purpose, keep, rebuild, review):
        return _result(tier, rule, purpose, keep, rebuild, review + "；仅供审核，无执行授权")
    if kind not in ("file", "directory"):
        return out("E", "unknown_coverage", "未采集项", "扫描不完整", "未知", "检查错误与边界")
    if row.get("hard_link") or (isinstance(row.get("identity"), (list, tuple)) and len(row["identity"]) > 6 and row["identity"][6] > 1 and kind == "file"):
        return out("D", "protected_hardlink", "硬链接", "共享文件身份", "未知", "核对全部链接")
    if p in context["uncertain"]:
        return out("E", "unknown_descendant_coverage", "覆盖不完整", "子项未完整采集", "未知", "补齐扫描")
    if any(x in full for x in (".git", ".ssh", ".aws", "credentials", "secrets", "keychains")) or name.startswith(".env") or name in ("credentials.json", "auth.json", "config.toml") or name.endswith((".pem", ".key", ".p12", ".pfx")):
        return out("D", "protected_sensitive", "敏感信息", "凭据或配置", "不适用", "保护并确认用途")
    if (any(x in full for x in ("sessions", "archived_sessions", "attachments", "accounts", "account", "indexeddb", "local storage"))
            or name in ("session_index.jsonl", "cookies", "cookies-journal", "auth.json", "config.toml")
            or name.startswith(("thread_history_", "state_", "turn_metadata_"))):
        return out("D", "history_or_account", "会话、附件或账号状态", "个人记录和恢复关系", "不可推断", "仅按元数据核对")
    if name in (".run-tests-owned", ".run-tests-fingerprint.json") and "test-runs" in p:
        return out("D", "go_run_binding", "测试批次绑定信息", "关联与续跑证据", "不可推断", "保留并核对配对关系")
    if context["profile"] in _PROJECTS:
        if (context["profile"] == "go-tool" and context["valid"]
                and p[:2] in (("verify", "workspace-archive"), ("output", "workspace-archive"), ("verify", "archive"))):
            return out("D", "go_archive_state", "归档状态", "恢复关系与历史记录", "不可推断", "核对回执和恢复映射")
        if any(part == "manual-cleanup" or part.startswith(("manual-cleanup-", ".workspace-archive-"))
               or part in ("workspace-archive", "_receipts", "receipts") for part in full):
            return out("D", "archive_controls", "归档与清理控制资料", "绑定、回执和恢复依赖", "不可推断", "保留至独立核验和恢复义务结束")
        if any(part in ("gpupersistentcache", "session storage", "service worker")
               or part.startswith("receiver-selfcheck-") for part in full):
            return out("D", "protected_session_state", "保留的会话状态", "持久数据或受保护的验收目录", "不可推断", "不得按普通缓存处理")
        if (any(part in full for part in (".local", "_workspace-archive-state", "go-tool-session-build-archive-runtime"))
                or name.endswith(".dpapi") or name == "coordination.lock"):
            return out("D", "project_local_state", "本机保留资料", "工具、绑定、控制或唯一证据", "不可推断", "保留并核对用途")
        if p[:2] == ("output", "skills") or p[:1] == ("tests",) or p[:4] == ("code", "client", "minibattle", "tests"):
            return out("D", "maintained_inputs", "正式测试或运行工具", "维护输入与关联依赖", "不可推断", "检查调用方和版本管理")
        if context["profile"] == "education_project" and (p[:2] == ("verify", "gewu-3d") or
                p[:1] in (("gewu-3d",), ("deliverables",), ("design",), ("docs",), ("prototypes",), ("tools",))):
            return out("D", "education_inputs", "正式工程或历史测试输入", "交付或复现所需", "不可推断", "迁移前核对源路径和引用")
    if name.endswith((".py", ".ps1", ".sh", ".bat", ".cmd", ".js", ".mjs", ".cjs", ".ts", ".go", ".tsx", ".jsx")):
        return out("D", "protected_script", "脚本或源码", "可能不可再生", "未知", "确认所有者与依赖")
    if any(part in ("data", "userdata", "user-data", "config", "configs") for part in p) or name.endswith((".sqlite", ".sqlite-wal", ".sqlite-shm", ".sqlite-journal", ".db", ".db-wal", ".db-shm")):
        return out("D", "protected_persistent_data", "持久数据或配置", "可能包含正式数据", "未知", "确认所有者与恢复关系")
    if not context["valid"]:
        return out("E", "unknown_source", "未知来源", "来源不匹配项目", "未知", "确认来源")
    profile = context["profile"]
    if profile in _PROJECTS:
        task_name = r"session-[a-z0-9][a-z0-9_-]{0,95}"
        archived = ((profile == "mini-game" and p[:2] == ("resource", "verify")
                     and len(p) > 3 and re.fullmatch("archived-" + task_name, p[2])) or
                    (profile != "mini-game" and len(p) > 3 and p[0] in ("output", "verify")
                     and p[1] == "archived" and re.fullmatch(task_name, p[2])))
        if archived and kind == "file":
            cache_path = "/".join(p[3:])
            go_cache = (profile == "go-tool" and re.fullmatch(
                r"(?:go-cache|gocache|cache)/([a-f0-9]{2})/\1[a-f0-9]{62}-[ad]", cache_path))
            browser_cache = re.fullmatch(
                r"(?:default/(?:cache/cache_data|gpucache|dawngraphitecache|dawnwebgpucache)|shadercache|grshadercache)/"
                r"(?:[a-f0-9]{16}_[0-2s]|index|index-dir/the-real-index|data_[0-9]+|f_[a-f0-9]+)", cache_path)
            if go_cache or browser_cache:
                return out("B", "archived_task_cache", "已归档任务中的缓存形态", "仍需核对归属和恢复关系",
                           "需对应程序和输入", "确认任务已结束、未被 Git 管理、无恢复义务及其他清单交集，独立核对后由用户手动处理")
        if (profile != "mini-game" and kind == "directory" and len(p) == 3
                and p[0] in ("verify", "output") and p[1] in ("active", "archived")
                and re.fullmatch(task_name, p[2])):
            return out("B", "task_" + p[1], "任务输出", "名称不证明归属或可清理性", "需验证", "核对使用状态、唯一材料和任务边界")
        if (profile == "mini-game" and p[:2] == ("resource", "verify") and len(p) == 3
                and kind == "directory" and re.fullmatch(r"(?:archived-)?" + task_name, p[2])):
            state = "archived" if p[2].startswith("archived-") else "active"
            return out("B", "task_" + state, "验收任务", "可能有唯一证据", "需验证", "核对任务及保护项")
    if profile == "education_project" and p[:1] in (("verify",), ("output",)):
        return out("C", "education_evidence", "历史验收或运行输出", "可能包含唯一资料", "不可推断", "按任务核对正式输入和证据")
    if profile == "go-tool":
        if p[:2] == ("output", "independent") and independent_build_candidate(row, context):
            return out("B", "go_private_build_product", "独立构建候选", "可能仍在使用", "需证明", "核对批次绑定与可再生性")
        if len(p) >= 3 and p[:2] in (("verify", "test-runs"), ("output", "test-runs")):
            run = p[2]
            def iskind(path, k):
                return entries.get(path, {}).get("kind") == k
            v = ("verify", "test-runs", run)
            o = ("output", "test-runs", run)
            paired = all(iskind(x, k) for x, k in ((v, "directory"), (o, "directory"), (v + (".run-tests-owned",), "file"), (o + (".run-tests-owned",), "file"), (o + ("gocache",), "directory"), (o + ("gomodcache",), "directory")))
            if p == v or p == o:
                return out("B" if paired else "E", "go_run_paired" if paired else "go_run_incomplete", "测试批次", "续跑可能依赖配对记录与缓存", "需核对源与环境", "仅观察路径；绑定内容与续跑能力未验证")
            if p[:3] == o and len(p) >= 4 and p[3] in ("gocache", "gomodcache"):
                return out("B", "go_build_cache" if p[3] == "gocache" else "go_module_cache", "测试缓存", "可能被续跑或离线构建使用", "依赖源码、模块与环境", "核对配对和离线依赖")
            if p[:3] == o and len(p) >= 7 and p[3] == "invocations" and p[5] == "tmp" and re.fullmatch(r"go-build[0-9]+", p[6]):
                base = p[:7]
                count = context["buckets"].get(base, 0)
                rule = "go_tmp_no_bucket" if not count else "go_tmp_single_bucket" if count == 1 else "go_tmp_multi_bucket"
                return out("B", rule, "Go 临时构建树", "可能仍被运行任务引用", "依赖相同构建输入", "核对进程、桶完整性与批次状态")
            if name == ".run-tests-owned" or "invocations" in p:
                return out("C", "go_run_evidence", "测试批次记录", "关联与续跑证据", "未知", "检查配对及运行状态")
        if p[:2] in (("output", "test-runs"), ("verify", "test-runs")):
            return out("E", "go_run_root", "测试批次集合", "批次关系待核", "未知", "逐批核对")
        if len(p) >= 2 and p[0] in ("output", "verify") and (p[1] == "dependency-audit" or p[1].startswith("dependency-audit-")):
            if any("offline" in part for part in p[2:]):
                return out("B", "go_offline_dependency", "离线依赖", "可能支持离线运行", "需确认离线来源", "核对离线依赖")
            if any(part in ("gocache", "go-cache", "gomodcache") for part in p[2:]):
                return out("B", "go_dependency_audit_cache", "依赖审计缓存", "可能用于重跑或离线核对", "依赖模块及审计环境", "核对审计和离线依赖")
            return out("C", "go_dependency_audit", "依赖审计", "审计证据", "取决于输入", "核对审计用途")
        if p and p[0] in ("output", "verify") and any("offline" in part for part in p):
            return out("B", "go_offline_dependency", "离线依赖", "可能支持离线运行", "需确认离线来源", "核对离线依赖")
        if p and p[0] in ("output", "verify") and any(part in ("gocache", "go-cache", "gomodcache") for part in p):
            return out("B", "go_legacy_cache", "历史 Go 缓存", "可能被构建或续跑使用", "依赖源码、模块与环境", "核对离线和批次依赖")
        if p and p[0] == "output" and ("bin" in p or name.endswith((".exe", ".a", ".o"))):
            return out("B", "go_offline_binary", "编译物", "可能供现有工作使用", "需确认构建环境", "核对来源和离线用途")
        if p and p[0] == "verify" and len(p) > 1:
            return out("C", "go_historical_evidence", "历史验证材料", "可能包含验收或恢复证据", "不可推断", "核对所属任务")
    if profile == "mini-game":
        if _inside(p, ("code", "client", "minibattle", "build", "mini-battle")):
            return out("D", "mini_canonical_build", "固定微信构建输出", "固定输出及可能包含 QA 配置", "需 Creator 和源项目", "逐项核对 QA 与配置")
        if _inside(p, ("code", "client", "minibattle", "assets")) or (p and p[0] == "resource" and (len(p) < 2 or p[1] != "verify")):
            return out("D", "mini_original_asset", "素材原件", "原始素材", "不可推断", "保留原件")
        if (re.search(r"(?:^|[._-])(?:manifest|config|settings|project|appid|env)(?:[._-]|$)", name) or name.endswith((".yaml", ".yml", ".ini", ".toml"))) and ("verify" in p or "build" in p):
            return out("D", "mini_qa_config", "QA 清单或配置", "可能不可再生", "未知", "核对 QA 依赖")
        if _inside(p, ("resource", "verify")):
            if any(p[:i] in context["copy_projects"] for i in range(3, len(p) + 1)):
                return out("C", "mini_project_copy", "项目副本", "可能含修改与验收证据", "依赖具体源码及版本", "对照项目标识、资源和改动")
            if any(part == "snapshot" or part.endswith("-snapshot") or part.startswith(("proof-checkouts-", "session-commit-")) for part in p[2:]):
                return out("C", "mini_snapshot_evidence", "快照或会话证据", "可能含独有历史状态", "不可推断", "核对来源、改动及恢复关系")
            indexes = [i for i, part in enumerate(p) if i >= 2 and part in ("capture-sessions", "proof-capture-sessions")]
            if indexes and entries.get(p[:indexes[0] + 1], {}).get("kind") == "directory":
                return out("C", "mini_capture_session", "录帧采集", "验收原始证据", "不可推断", "核对采集与关联材料")
        if _inside(p, ("resource", "verify")) and name.endswith((".mp4", ".webm", ".gif", ".png", ".jpg", ".jpeg")):
            return out("C", "mini_derived_media", "验收图像或视频", "可能为证据或唯一副本", "需原始输入", "核对原件与引用")
        if p[:3] == ("code", "client", "minibattle") and len(p) >= 4 and p[3] == "node_modules":
            return out("B", "mini_node_modules", "项目依赖", "可能被本机工具使用", "依赖锁文件与安装环境", "核对锁文件和离线依赖")
        if p[:3] == ("code", "client", "minibattle") and len(p) >= 5 and p[3] == "build":
            return out("C", "mini_historical_build", "历史构建", "可能含 QA 材料和配置", "需对应项目和 Creator", "核对平台、脚本及配置")
        if p[:3] == ("code", "client", "minibattle") and len(p) >= 4 and p[3] in ("library", "temp", "local"):
            return out("B", "mini_creator_cache", "Creator 本地缓存", "可能包含本机状态", "依赖 Creator 和项目", "确认占用及本机配置")
    if profile in ("codex", "chatgpt"):
        if any(x in p for x in ("sessions", "archived_sessions", "attachments", "accounts", "account")) or re.fullmatch(r"thread_history_.*\.sqlite(?:-wal|-shm|-journal)?", name) or name.startswith(("state_", "turn_metadata_")):
            return out("D", "history_or_account", "会话、附件或账号状态", "个人记录和恢复关系", "不可推断", "仅按元数据核对")
        if any(part in ("cache", "caches", "code cache", "gpucache", "gpu cache", "grshadercache", "shadercache", "dawngraphitecache", "dawnwebgpucache") for part in p):
            return out("B", "app_cache", "应用缓存", "可能含活动状态", "依赖应用与重建条件", "确认应用已退出、权限及重建条件")
        if any(part in ("log", "logs") for part in p) or (".sandbox" in p and name.endswith(".log")):
            return out("C", "app_log", "运行日志", "故障及审计证据", "不可推断", "核对保留需求")
    if (kind == "file" and context["source"] and context["profile"] in ("go-tool", "mini-game")
            and len(p) >= 2 and p[-2] == "__pycache__"):
        match = re.fullmatch(r"([a-z_][a-z0-9_]*)\.cpython-3[0-9]{2}(?:\.opt-[0-9]+)?\.pyc", name)
        source = p[:-2] + ((match.group(1) + ".py",) if match else ())
        source_row = entries.get(source, {})
        identity = source_row.get("identity")
        source_link = source_row.get("hard_link") or (isinstance(identity, (list, tuple)) and len(identity) > 6 and identity[6] > 1)
        if match and source not in context["aliases"] and source_row.get("kind") == "file" and not source_link:
            return out("A", "python_bytecode_with_source", "Python 字节码", "运行可能使用缓存", "对应源文件及 Python 可重新编译", "核对解释器版本与使用状态")
    return out("E", "unknown", "未知对象", "用途或来源未确认", "未知", "人工确认")
