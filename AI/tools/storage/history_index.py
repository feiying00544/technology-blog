"""Pure path-conflict index for offline archive migration review.

This module grants no archive authority. Callers must independently validate and
pin complete manifests, volume identities, relocation evidence and runtime state.
Aliases describe known relocation prefixes and retain both original and relocated
names. Keeper-to-keeper overlap alone is not an archive conflict.
"""

import ntpath


def _component(part):
    if (not part or part in ('.', '..') or part.endswith(('.', ' '))
            or any(piece.endswith(' ') for piece in part.split('.')[:-1])
            or any(character in part for character in '<>:"|?*')
            or any(ord(character) < 32 for character in part)):
        raise ValueError("unsafe Windows path component")
    base = part.split('.', 1)[0].upper()
    if (base in ('CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$')
            or (len(base) == 4 and base[:3] in ('COM', 'LPT') and base[3] in '0123456789¹²³')):
        raise ValueError("reserved Windows device name")


def _path(value):
    if not isinstance(value, str) or not value or '\x00' in value:
        raise ValueError("invalid absolute path")
    value = value.replace('/', '\\')
    drive, tail = ntpath.splitdrive(value)
    if (len(drive) != 2 or drive[1] != ':' or drive[0].lower() not in 'abcdefghijklmnopqrstuvwxyz'
            or not tail.startswith('\\')):
        raise ValueError("absolute drive path required")
    for part in tail.split('\\'):
        if part:
            _component(part)
    return ntpath.normcase(ntpath.normpath(value))


def _relative(value):
    if not isinstance(value, str) or not value:
        raise ValueError("relative path required")
    value = value.replace('/', '\\')
    if ntpath.splitdrive(value)[0] or value.startswith('\\'):
        raise ValueError("absolute relative path rejected")
    for part in value.split('\\'):
        _component(part)
    return value


def _join(root, value):
    return _path(ntpath.join(root, _relative(value)))


def _under(path, root):
    return path == root or path.startswith(root.rstrip('\\') + '\\')


def _ancestors(path):
    while True:
        yield path
        parent = ntpath.dirname(path)
        if parent == path:
            return
        path = parent


class ConflictIndex:
    """Compare either endpoint of a mapping against mappings and keepers."""

    def __init__(self, aliases=()):
        self.aliases = tuple((_path(old), _path(new)) for old, new in aliases)
        prefixes = [p for pair in self.aliases for p in pair]
        if any(ntpath.dirname(p) == p for p in prefixes):
            raise ValueError("drive-root relocation alias rejected")
        for i, left in enumerate(prefixes):
            for right in prefixes[i + 1:]:
                if _under(left, right) or _under(right, left):
                    raise ValueError("ambiguous relocation prefixes")
        self.mappings = set()
        self.mapping_ancestors = set()
        self.keepers = set()
        self.keeper_ancestors = set()

    def _variants(self, value):
        path = _path(value)
        yield path
        for old, new in self.aliases:
            for source, target in ((old, new), (new, old)):
                if _under(path, source):
                    yield target + path[len(source):]

    def add_mapping(self, source, destination):
        paths = tuple(self._variants(source)) + tuple(self._variants(destination))
        for path in paths:
            self.mappings.add(path)
            self.mapping_ancestors.update(_ancestors(path))

    @staticmethod
    def _manifest_paths(manifest):
        try:
            source = _path(manifest['sourceRoot']['canonicalPath'])
            destination = _path(manifest['destinationRoot']['canonicalPath'])
            entries = manifest['entries']
            retained = manifest.get('retainedPaths', [])
            if not isinstance(entries, list) or not isinstance(retained, list):
                raise ValueError("invalid manifest paths")
            mappings, keepers = [], []
            for entry in entries:
                mappings.append((_join(source, entry['sourceRelativePath']),
                                 _join(destination, entry['destinationRelativePath'])))
                if entry.get('identicalRetainedPath', ''):
                    keepers.append(_join(source, entry['identicalRetainedPath']))
            keepers.extend(_join(source, value) for value in retained)
        except (KeyError, TypeError) as exc:
            raise ValueError("invalid manifest paths") from exc
        return mappings, keepers

    def manifest_conflicts(self, manifest):
        """Compare all mappings and keepers without mutating either index.

        This path-only result does not establish completeness, relocation
        provenance, root identity or authority to perform any operation.
        """
        mappings, keepers = self._manifest_paths(manifest)
        return (any(self.mapping_conflicts(left, right) for left, right in mappings)
                or any(self.keeper_conflicts(value) for value in keepers))

    def add_validated_manifest(self, manifest):
        """Index a pinned, independently validated manifest; does not validate its authority.

        All path fields are checked before the index is changed. Validation and
        pinning of identity, manifest bytes and completeness belong to the caller.
        Call manifest_conflicts first when cross-batch overlaps must be rejected.
        """
        mappings, keepers = self._manifest_paths(manifest)
        for left, right in mappings:
            self.add_mapping(left, right)
        for keeper in keepers:
            self.add_keeper(keeper)

    def add_keeper(self, value):
        for path in self._variants(value):
            self.keepers.add(path)
            self.keeper_ancestors.update(_ancestors(path))

    @staticmethod
    def _overlaps(path, entries, ancestors):
        return path in ancestors or any(parent in entries for parent in _ancestors(path))

    def mapping_conflicts(self, source, destination):
        for value in (source, destination):
            for path in self._variants(value):
                if (self._overlaps(path, self.mappings, self.mapping_ancestors)
                        or self._overlaps(path, self.keepers, self.keeper_ancestors)):
                    return True
        return False

    def keeper_conflicts(self, value):
        for path in self._variants(value):
            if self._overlaps(path, self.mappings, self.mapping_ancestors):
                return True
        return False
