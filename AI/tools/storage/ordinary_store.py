"""One protected control record per newly completed ordinary session."""
from contextlib import contextmanager
import ntpath
import os
import hashlib

from .ordinary_binding import decode, encode
from .ordinary_scan import _ancestors
from .ordinary_windows import user_protect
from .project_policy import batch_id, project_for_root, scope_from_batch


MAX_BINDINGS = 1024
_PARTS = (".local", "archive", "ordinary-session-v1")


@contextmanager
def _directory(root, api, *, create):
    project_for_root(root)
    handles = []
    try:
        for path in _ancestors(ntpath.join(root, "placeholder")):
            handles.append(api.open(path, directory=True, ancestor=True))
        path = root
        for part in _PARTS:
            path = ntpath.join(path, part)
            if create:
                try:
                    os.mkdir(path)
                except FileExistsError:
                    pass
            handles.append(api.open(path, directory=True, ancestor=True))
        yield path
    finally:
        for handle in reversed(handles):
            api.close(handle)


def save(scope, identity, summary, api):
    """Create one non-overwriting, current-user-protected binding."""
    protected = user_protect(encode(scope, identity, summary))
    with _directory(scope.root, api, create=True) as directory:
        api.write_new_control(ntpath.join(directory, batch_id(scope) + ".dpapi"), protected)


def load(scope, api):
    with _directory(scope.root, api, create=False) as directory:
        protected, control_identity = api.read_control(ntpath.join(directory, batch_id(scope) + ".dpapi"))
    found_scope, identity, summary = decode(scope.root, user_protect(protected, decrypt=True))
    if found_scope != scope:
        raise ValueError("binding scope mismatch")
    return identity, summary, (control_identity, hashlib.sha256(protected).hexdigest())


def consume(scope, control_proof, api):
    """Remove the unchanged ordinary binding after its payload is completed."""
    identity, digest = control_proof
    with _directory(scope.root, api, create=False) as directory:
        api.consume_control(ntpath.join(directory, batch_id(scope) + ".dpapi"), identity, digest)


def list_selectors(root, api):
    """List bounded binding names only, without scanning project payload roots."""
    try:
        with _directory(root, api, create=False) as directory:
            found, invalid = [], 0
            with os.scandir("\\\\?\\" + directory) as entries:
                for item in entries:
                    if not item.name.endswith(".dpapi"):
                        continue
                    selector = item.name[:-6]
                    try:
                        scope_from_batch(root, selector)
                        found.append(selector)
                    except ValueError:
                        invalid += 1
                    if len(found) + invalid > MAX_BINDINGS:
                        raise ValueError("too many bindings")
            return sorted(found), invalid
    except FileNotFoundError:
        return [], 0
