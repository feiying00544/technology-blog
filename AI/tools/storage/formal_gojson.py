"""Conservative Go encoding/json projection for the documented archive types.

Unknown or missing required fields are rejected instead of guessing a version.
This is an integrity calculation, not a digital signature or authorization.
"""
import hashlib
import json


def field(name, kind, optional=False):
    return (name, kind, optional)


ROOT = [field("canonicalPath", "str"), field("volumeId", "str"), field("fileId", "str", True)]
SOURCE = [field("format", "str"), field("sha256", "str"), field("importedAt", "str"),
          field("inputPath", "str"), field("raw", "raw", True), field("originalText", "str")]
ENTRY = [field("sourceRelativePath", "str"), field("destinationRelativePath", "str"), field("bytes", "int"),
         field("bytesKnown", "bool"), field("sha256", "str"), field("identicalRetainedPath", "str", True),
         field("state", "str"), field("inputIndex", "int")]
MANIFEST = [field("schemaVersion", "int"), field("toolVersion", "str"), field("profileId", "str"),
            field("batchId", "str"), field("batchMode", "str"), field("sourceManifest", SOURCE),
            field("sourceRoot", ROOT), field("destinationRoot", ROOT), field("entries", ("list", ENTRY)),
            field("retainedPaths", ("list", "str"), True)]
FILE = [field("path", "str"), field("kind", "str"), field("bytes", "int"), field("sha256", "str", True),
        field("identity", "str", True), field("modifiedNs", "int", True), field("error", "str", True)]
RESULT = [field("entry", ENTRY), field("state", "str"), field("reason", "str", True), field("source", FILE),
          field("destination", FILE), field("retained", ("ptr", FILE), True)]
SNAPSHOT = [field("root", ROOT), field("digest", "str"), field("files", ("list", FILE)), field("bytes", "int"),
            field("excludedFiles", "int"), field("excludedBytes", "int"), field("deniedCount", "int"), field("reparseCount", "int")]
SCOPE = [field("sourceRoot", ROOT), field("destinationRoot", ROOT), field("sourceRelativePath", "str"), field("destinationRelativePath", "str")]
VOLUME = [field("status", "str"), field("observedAt", "str"), field("root", "str"), field("volumeId", "str"),
          field("freeBytes", ("ptr", "uint"), True), field("availableBytes", ("ptr", "uint"), True),
          field("totalBytes", ("ptr", "uint"), True), field("error", "str", True)]
TREE = [field("status", "str"), field("logicalBytes", "int"), field("excludedControlFiles", "int"),
        field("excludedControlBytes", "int"), field("deniedCount", "int"), field("reparseCount", "int")]
MEASUREMENT = [field("observedAt", "str"), field("source", TREE), field("destination", TREE), field("volumes", ("list", VOLUME))]
MEASUREMENTS = [field("before", MEASUREMENT), field("after", MEASUREMENT)]
RECEIPT = [field("schemaVersion", "int"), field("recoveryVersion", "int", True), field("recoveryDigest", "str", True),
           field("profileId", "str"), field("batchId", "str"), field("operation", "str"), field("manifestDigest", "str"),
           field("issuerStateDigest", "str", True), field("approvalDigest", "str"), field("createdAt", "str"), field("expiresAt", "str"),
           field("entries", ("list", RESULT)), field("counts", ("map", "int")), field("conflictCount", "int"),
           field("totalBytes", "int"), field("canExecute", "bool"), field("sourceSnapshot", SNAPSHOT),
           field("destinationSnapshot", SNAPSHOT), field("retainedBaseline", ("list", FILE)), field("baselineDigest", "str"),
           field("overlaps", ("list", "str"), True), field("sidecar", "str", True), field("error", "str", True),
           field("measurements", ("ptr", MEASUREMENTS), True), field("snapshotScope", ("ptr", SCOPE), True),
           field("snapshotMode", "str", True), field("moveEvidence", ("list", "str"), True),
           field("executionStates", ("list", "str"), True), field("preflightControlDigest", "str", True)]
JOURNAL = [field("schemaVersion", "int"), field("time", "str"), field("approval", "str"), field("operation", "str"), field("phase", "str"), field("result", RESULT)]
PROOF = [field("schemaVersion", "int"), field("approvalDigest", "str"), field("issuerStateDigest", "str"),
         field("manifestDigest", "str"), field("operation", "str"), field("receiptDigest", "str")]
OBSERVATION = [field("Source", FILE), field("Destination", FILE), field("Retained", FILE),
               field("SourceRootIdentity", "str"), field("DestinationRootIdentity", "str"),
               field("FileDACL", "str"), field("KeeperDACL", "str"), field("SourceParentIdentity", "str"),
               field("SourceParentDACL", "str"), field("DestinationAncestorIdentity", "str"),
               field("DestinationAncestorDACL", "str"), field("DestinationParentDACL", "str"),
               field("CandidateSingleLink", "bool"), field("KeeperSingleLink", "bool"), field("SafeParents", "bool")]
CLOSURE_PLAN = [field("schemaVersion", "int"), field("manifestDigest", "str"), field("issuerStateDigest", "str"),
                field("oldApprovalDigest", "str"), field("recoveryDirectoryId", "str"), field("recoveryDirectorySecurity", "str"),
                field("recoveryChainDigest", "str"), field("journalSha256", "str"), field("journalBytes", "int"),
                field("tailDigest", "str"), field("evidenceDigest", "str"), field("index", "int"), field("status", "str"),
                field("observation", OBSERVATION), field("createdAt", "str"), field("expiresAt", "str"), field("approvalDigest", "str")]
CLOSURE = [field("schemaVersion", "int"), field("plan", CLOSURE_PLAN), field("consumedAt", "str")]
SUCCESSOR = [field("version", "int"), field("sequence", "int"), field("previous", "str"),
             field("kind", "str"), field("approval", "str"), field("record", ("ptr", JOURNAL), True),
             field("finalDigest", "str", True)]
SUCCESS = [field("schemaVersion", "int"), field("index", "int"), field("operation", "str"),
           field("identity", "str"), field("bytes", "int"), field("sha256", "str"), field("resultDigest", "str")]
SUCCESSOR_BINDING = [field("closure", "str"), field("head", "str")]
SNAPSHOT_DIGEST = [field("Root", ROOT), field("Files", ("list", FILE))]


def _project(value, schema):
    if isinstance(schema, list):
        if not isinstance(value, dict) or any(key not in {f[0] for f in schema} for key in value):
            raise ValueError("unknown_or_invalid_go_struct")
        result = {}
        for name, kind, optional in schema:
            if name not in value:
                if optional:
                    continue
                raise ValueError("missing_go_field")
            item = value[name]
            projected = _project(item, kind)
            is_pointer = isinstance(kind, tuple) and kind[0] == "ptr"
            if optional and kind != "raw" and (item is None or (not is_pointer and item in ("", 0, [], {}))):
                continue
            result[name] = projected
        return result
    if isinstance(schema, tuple):
        form, inner = schema
        if form == "ptr":
            return None if value is None else _project(value, inner)
        if value is None:
            return None
        if form == "list" and isinstance(value, list):
            return [_project(item, inner) for item in value]
        if form == "map" and isinstance(value, dict) and all(isinstance(k, str) for k in value):
            return {k: _project(value[k], inner) for k in sorted(value)}
        raise ValueError("invalid_go_collection")
    if schema == "str" and isinstance(value, str):
        return value
    if schema == "bool" and type(value) is bool:
        return value
    if schema in ("int", "uint") and type(value) is int:
        if (schema == "int" and -(2**63) <= value < 2**63) or (schema == "uint" and 0 <= value < 2**64):
            return value
    if schema == "raw":
        return _raw(value)
    raise ValueError("invalid_go_value")


def _raw(value):
    if value is None or type(value) in (str, bool, int):
        return value
    if isinstance(value, list):
        return [_raw(v) for v in value]
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        return {k: _raw(v) for k, v in value.items()}
    raise ValueError("unsupported_raw_json")


def encode(value, schema):
    projected = _project(value, schema)
    text = json.dumps(projected, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return _escape_go(text)


def _escape_go(text):
    text = text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return text.encode("utf-8", errors="strict")


def encode_indent(value, schema):
    projected = _project(value, schema)
    text = json.dumps(projected, ensure_ascii=False, indent=2, separators=(",", ": "), allow_nan=False)
    return _escape_go(text) + b"\n"


def digest(value, schema):
    return hashlib.sha256(encode(value, schema)).hexdigest()


def approval_digest(receipt):
    clone = dict(receipt)
    clone["approvalDigest"] = ""
    return digest(clone, RECEIPT)
