"""Registry checks with a single independently pinned self-registration."""
from dataclasses import dataclass
import hashlib
import json
import ntpath
import re

from . import formal_engine, formal_gojson
from .independent_registry import _relative, conflicts, index_manifest
from .independent_registry_guard import RegistryGuard, _identity, _key, _manifests
from .independent_windows import pinned_directory_chain, pinned_json


def _manifest_digest(value):
    protocol = value.get("protocol")
    if protocol == "python-formal-v1":
        raw = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                         allow_nan=False).encode("ascii")
        return hashlib.sha256(raw).hexdigest()
    if protocol is None:
        return formal_gojson.digest(value, formal_gojson.MANIFEST)
    raise ValueError("unsupported_manifest_protocol")


@dataclass(frozen=True)
class SelfRegistration:
    relative_path: str
    sha256: str
    profile_id: str
    batch_id: str
    manifest_digest: str


class HistoryRegistryGuard(RegistryGuard):
    """Skip only an exact self record supplied by an independent receipt.

    The inherited active-registry check remains conservative and never skips
    active entries. The caller must hold the domain coordination lock.
    """
    def __init__(self, state_root, selected_index, own=None):
        super().__init__(state_root, selected_index)
        self.own = own
        self.own_path = None
        if own is not None:
            if (not isinstance(own, SelfRegistration)
                    or not re.fullmatch(r"[0-9a-f]{64}", own.sha256)
                    or not re.fullmatch(r"[0-9a-f]{64}", own.manifest_digest)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", own.profile_id)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", own.batch_id)):
                raise ValueError("invalid_self_registration")
            relative = _relative(own.relative_path)
            if ntpath.basename(relative).casefold() != "manifest.json":
                raise ValueError("invalid_self_registration")
            self.own_path = _key(ntpath.join(state_root, relative))

    def _formal(self):
        seen = set()
        for path in _manifests(self.root):
            key = _key(path)
            if key in seen:
                raise ValueError("registry_ambiguous")
            seen.add(key)
            with pinned_directory_chain(ntpath.dirname(path)):
                if key not in self._records:
                    value, identity = self._stack.enter_context(pinned_json(path, 512 * 1024 * 1024, with_identity=True))
                    if _identity(path) != identity:
                        raise ValueError("registry_changed")
                    if value.get("protocol") == "python-formal-v1":
                        index = index_manifest(formal_engine.normalize_manifest(value))
                    elif value.get("protocol") is None:
                        index = index_manifest(value)
                    else:
                        raise ValueError("unsupported_manifest_protocol")
                    if key == self.own_path:
                        with open(path, "rb") as source:
                            data = source.read(512 * 1024 * 1024 + 1)
                        if (len(data) > 512 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != self.own.sha256
                                or value.get("profileId") != self.own.profile_id
                                or value.get("batchId") != self.own.batch_id
                                or _manifest_digest(value) != self.own.manifest_digest
                                or index != self.selected):
                            raise ValueError("self_registration_changed")
                    elif conflicts(self.selected, index):
                        raise ValueError("registry_conflict")
                    self._records[key] = identity
                elif _identity(path) != self._records[key]:
                    raise ValueError("registry_changed")
        if seen != self._records.keys() or (self.own_path is not None and self.own_path not in seen):
            raise ValueError("registry_changed")
