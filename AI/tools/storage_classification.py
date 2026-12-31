"""Review-only classification of validated V2 inventory rows."""
from collections import Counter
import gzip
import itertools
import json
import os
from pathlib import Path

import asset_inspector as asset
import storage_profiles
import storage_git_guard
import v2_manifest

TIERS = 'ABCDE'


def _unscanned_category(item):
    if item['kind'] == 'error':
        return 'error'
    reason = item.get('reason')
    return reason if reason in ('protected', 'excluded') else 'other'


def build_classification(manifest, rows, profiles, repos=None, protected=None):
    repos, protected = repos or {}, protected or {}
    sources = {s['root_id']: s for s in manifest['sources']}
    if set(profiles) - set(sources) or set(repos) - set(sources) or set(protected) - set(sources):
        raise ValueError('mapping root IDs must refer to sources; omitted profiles default to generic')
    groups = {root: [] for root in sources}
    for row in rows:
        groups[row['root_id']].append(row)
    output = []
    repo_unverified = False
    for root, source in sources.items():
        current = groups[root]
        context = storage_profiles.build_context(profiles.get(root, 'generic'), current, source_path=source['path'])
        guard = storage_git_guard.build_guard(source, current, repo=repos.get(root), protected=protected.get(root, ()))
        if root in repos and guard.get('state') != 'verified':
            repo_unverified = True
        for row in current:
            base = storage_profiles.classify(row, context)
            extra = storage_git_guard.guard_row(row, guard)
            tier = base['tier']
            if tier not in TIERS or extra['guard_tier'] not in ('', 'D', 'E'):
                raise ValueError('invalid classifier tier')
            base_tier = tier
            if tier == 'D' or extra['guard_tier'] == 'D':
                tier = 'D'
            elif extra['guard_tier'] == 'E' or row['kind'] in ('skipped', 'error'):
                tier = 'E'
            result = {k: row[k] for k in ('root_id', 'path', 'kind', 'size_bytes', 'reason') if k in row}
            result.update(base)
            result.update({k: extra[k] for k in ('git_state', 'guard_reason')})
            result['base_tier'] = base_tier
            result['guard_tier'] = extra['guard_tier']
            result['tier'] = tier
            result['_ordinary_candidate'] = storage_profiles.independent_build_candidate(row, context)
            output.append(result)
    dirs = {}
    for item in output:
        if item['kind'] == 'directory':
            item['subtree'] = {tier: {'files': 0, 'bytes': 0} for tier in TIERS}
            item['summary'] = {'files': 0, 'logical_bytes': 0, 'directories': 0,
                               'coverage': manifest['status'], 'unscanned_reasons': {}}
            dirs[(item['root_id'], item['path'])] = item
    totals = {tier: {'files': 0, 'bytes': 0} for tier in TIERS}
    for item in reversed(output):
        if item['kind'] == 'directory':
            populated = [t for t in TIERS if item['subtree'][t]['files']]
            if manifest['status'] != 'complete' or item['summary']['unscanned_reasons']:
                if item['tier'] != 'D':
                    item['tier'] = 'E'
                item['review'] += '；覆盖不完整，须人工复核'
            elif len(populated) > 1:
                if TIERS.index(item['tier']) < TIERS.index('D'):
                    item['tier'] = 'D'
                item['review'] += '；子树类别混合，须人工复核'
        if item['kind'] == 'file':
            bucket = totals[item['tier']]
            bucket['files'] += 1
            bucket['bytes'] += item['size_bytes']
        if not item['path']:
            continue
        parent_path = item['path'].rpartition('/')[0]
        parent = dirs.get((item['root_id'], parent_path))
        if parent is None:
            continue
        stats, tree = parent['summary'], parent['subtree']
        if item['kind'] == 'file':
            stats['files'] += 1
            stats['logical_bytes'] += item['size_bytes']
            tree[item['tier']]['files'] += 1
            tree[item['tier']]['bytes'] += item['size_bytes']
        elif item['kind'] == 'directory':
            child = item['summary']
            stats['files'] += child['files']
            stats['logical_bytes'] += child['logical_bytes']
            stats['directories'] += 1 + child['directories']
            for tier in TIERS:
                for key in ('files', 'bytes'):
                    tree[tier][key] += item['subtree'][tier][key]
            for reason, count in child['unscanned_reasons'].items():
                stats['unscanned_reasons'][reason] = stats['unscanned_reasons'].get(reason, 0) + count
        else:
            reason = _unscanned_category(item)
            stats['unscanned_reasons'][reason] = stats['unscanned_reasons'].get(reason, 0) + 1
        if item['tier'] == 'D' or parent['tier'] == 'D':
            parent['tier'] = 'D'
        elif TIERS.index(item['tier']) > TIERS.index(parent['tier']):
            parent['tier'] = item['tier']
    incomplete = (manifest['status'] != 'complete' or bool(manifest.get('changes')) or
                  not manifest.get('checkpoint', {}).get('exhausted', True) or repo_unverified or
                  any(item['kind'] in ('skipped', 'error') for item in output))
    # Path patterns do not prove a finished build or authorize an action.
    evidence_rules = {'go_run_evidence', 'go_dependency_audit', 'go_historical_evidence',
                      'mini_project_copy', 'mini_snapshot_evidence', 'mini_capture_session',
                      'mini_derived_media', 'mini_historical_build', 'education_evidence', 'app_log'}
    for item in output:
        candidate = item.pop('_ordinary_candidate', None)
        suggestion = 'retain'
        reason = '用途、归属、保护状态或覆盖仍需核实，暂时留存'
        needed = ['确认完整覆盖、所有权、用途和保护状态']
        if (not incomplete and item['kind'] == 'file' and not item['guard_tier']
                and item['tier'] != 'D' and candidate and item['rule'] in ('unknown_source', 'go_private_build_product')):
            suggestion = 'ordinary_candidate'
            reason = '路径形态符合独立构建私有产物候选；仅凭名称不能证明可再生或未占用'
            needed = ['核对当前用户的构建绑定和清单，Direct 要求成功且空闲，revision 2 要求 finished', '取得并核验批次 lease 与活动占用',
                      '证明私有归属、可再生成及非敏感', '复核精确路径、身份、大小、哈希及目标']
            if candidate == 'gomodcache':
                needed.append('Direct 保留模块缓存。其他受支持路径逐项比对可信本地代理并检查 ZIP 内保护项')
            elif candidate == 'executable':
                needed.append('验证可重新构建的可执行文件身份与哈希，确认不是当前运行时')
        elif (not incomplete and item['kind'] == 'file' and not item['guard_tier']
              and item['tier'] == 'C' and item['rule'] in evidence_rules):
            suggestion = 'recoverable_review'
            reason = '可能是重要历史或验收证据；需审阅归档及恢复关系'
            needed = ['确认所有权、用途和保留要求', '审阅完整清单、恢复方案和正式归档授权']
        item.update(archive_suggestion=suggestion, suggestion_reason=reason,
                    required_evidence=needed, executable=False)
    summary = {'type': 'storage_classification_review', 'schema_version': 1,
               'status': 'partial' if incomplete else 'complete',
               'authority': 'review_only_no_move_or_delete', 'execution_candidates': 0,
               'measurement': 'logical_bytes_not_reclaimable',
               'input': {'manifest_sha256': manifest.get('manifest_sha256'), 'status': manifest['status'],
                         'sources': len(sources), 'rows': len(rows)}, 'tiers': totals,
               'profiles': {root: profiles.get(root, 'generic') for root in sources},
               'directories': len(dirs),
               'blocked_entries': sum(item['tier'] in ('D', 'E') for item in output),
               'git_states': dict(Counter(item['git_state'] for item in output)),
               'unscanned_reasons': dict(Counter(_unscanned_category(item) for item in output if item['kind'] in ('skipped', 'error')))}
    return summary, output


def parse_mappings(values, repeated=False):
    result = {}
    for value in values:
        root, sep, target = value.partition('=')
        if not sep or not root or not target or (not repeated and root in result):
            raise ValueError('expected ROOT_ID=VALUE mappings')
        if repeated:
            target = asset.relative_path(target)
            result.setdefault(root, []).append(target)
        else:
            result[root] = target
    return result


def classify_cli(args):
    manifest_path = Path(args.manifest).absolute()
    manifest, rows = v2_manifest.load_report(manifest_path)
    profiles = parse_mappings(args.profile)
    repos = parse_mappings(args.repo)
    protected = parse_mappings(args.protect, repeated=True)
    for path in repos.values():
        if not Path(path).is_absolute():
            raise ValueError('repo path must be absolute')
    summary, classified = build_classification(manifest, rows, profiles, repos, protected)
    if args.output:
        from storage_inventory_v2 import _ordinary_directory, _physical_volume
        output = Path(args.output)
        if not output.is_absolute() or not output.name.lower().endswith('.jsonl.gz'):
            raise ValueError('output must be an absolute new .jsonl.gz path')
        if (any(c in output.name for c in '<>:"|?*') or output.name in ('.', '..') or
                output.name.endswith((' ', '.')) or output.name.split('.')[0].upper() in v2_manifest.WINDOWS_DEVICES):
            raise ValueError('invalid output name')
        # Validate all recorded roots before lexical checks; never access those roots.
        all_sources = manifest.get('all_sources', manifest['sources'])
        v2_manifest._metadata({**manifest, 'sources': all_sources})
        by_id = {source['root_id']: source for source in all_sources}
        if any(by_id.get(source['root_id']) != source for source in manifest['sources']):
            raise ValueError('source metadata mismatch')
        output_path = Path(os.path.abspath(output))
        report_root = Path(os.path.abspath(manifest_path.parent))
        def overlaps(left, right):
            a, b = os.path.normcase(str(left)), os.path.normcase(str(right))
            try:
                common = os.path.commonpath((a, b))
            except ValueError:
                return False
            return common == a or common == b
        if overlaps(output_path, report_root):
            raise ValueError('output overlaps input report tree')
        for source in all_sources:
            if overlaps(output_path, Path(os.path.abspath(source['path']))):
                raise ValueError('output overlaps source tree')
        parent = _ordinary_directory(output.parent)
        output_path = parent / output.name
        if overlaps(output_path, report_root) or any(overlaps(output_path, Path(os.path.abspath(source['path']))) for source in all_sources):
            raise ValueError('output overlaps input or source tree')
        output_volume = _physical_volume(parent)
        if not isinstance(output_volume, str) or not output_volume or any(
                not isinstance(source.get('physical_volume'), str)
                or not source['physical_volume']
                or source['physical_volume'] != output_volume
                for source in manifest['sources']):
            raise ValueError('output must match the physical volume of every local source')
        # Exclusive creation refuses existing files and symlinks. A failed write is retained.
        fd = os.open(str(parent / output.name), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb') as stream:
            for entry in itertools.chain(({'record': 'summary', 'data': summary},), ({'record': 'entry', 'data': r} for r in classified)):
                stream.write((json.dumps(entry, ensure_ascii=True, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8'))
        summary['output'] = str(parent / output.name)
    return summary
