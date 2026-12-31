"""Synthetic native-provider boundaries; no real filesystem operations."""
from contextlib import ExitStack, nullcontext
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_native as subject


ACL = "a" * 64
IDENTITY = (1, 2, ACL)
INFO = (1, 2, 0, 16, 0, 0, ACL)


def provider(raw=b"{}"):
    return subject.WindowsMigrationProvider(
        directory_pins={subject._STATE: IDENTITY},
        acl_policy={"directory": ACL, "file": ACL, "consumedFile": ACL},
        approval_pin={"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "identity": IDENTITY},
        budget={"max_records": 100, "max_bytes": 10000})


class NativeProviderTest(unittest.TestCase):
    def test_requires_independent_pins_policy_and_budget(self):
        for key, bad in (("directory_pins", {}), ("acl_policy", {}), ("approval_pin", {}), ("budget", {})):
            args = dict(directory_pins={subject._STATE: IDENTITY},
                        acl_policy={"directory": ACL, "file": ACL, "consumedFile": ACL},
                        approval_pin={"bytes": 2, "sha256": "b" * 64, "identity": IDENTITY},
                        budget={"max_records": 100, "max_bytes": 10000})
            args[key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                subject.WindowsMigrationProvider(**args)

    def test_requires_held_guard_and_single_destination_component(self):
        p = provider()
        with self.assertRaisesRegex(ValueError, "guard_not_held"):
            p.check()
        with patch.object(p, "check"), patch.object(subject, "path_is_absent", return_value=True):
            self.assertTrue(p.target_absent(subject._NEW_MINI + r"\legacy"))
            with self.assertRaisesRegex(ValueError, "invalid_migration_destination"):
                p.target_absent(subject._NEW_MINI + r"\legacy\nested")

    def test_ancestor_pins_are_checked_without_weakening_leaf(self):
        p = provider()
        root, leaf = "f:\\", r"f:\leaf"
        p.pins = {root: IDENTITY, leaf: IDENTITY}
        api = unittest.mock.Mock()
        api.inspect.return_value = INFO
        chain = ((1, (1, 2)), (2, (1, 2)))
        with ExitStack() as stack:
            p.stack = stack
            with patch.object(subject, "pinned_directory_chain", return_value=nullcontext((api, 2, chain))), \
                 patch.object(subject, "ancestor_identity", return_value=IDENTITY):
                p._pin(leaf)
                api.inspect.assert_called_once_with(2, directory=True)
        p.held = {}
        with ExitStack() as stack:
            p.stack = stack
            with patch.object(subject, "pinned_directory_chain", return_value=nullcontext((api, 2, chain))), \
                 patch.object(subject, "ancestor_identity", side_effect=[IDENTITY, (1, 3, ACL)]):
                with self.assertRaisesRegex(ValueError, "directory_pin_mismatch"):
                    p._pin(leaf)
        p.held = {}
        api.inspect.side_effect = ValueError("explicit DACL entry is unsupported")
        with ExitStack() as stack:
            p.stack = stack
            with patch.object(subject, "pinned_directory_chain", return_value=nullcontext((api, 2, chain))), \
                 patch.object(subject, "ancestor_identity", return_value=IDENTITY):
                with self.assertRaisesRegex(ValueError, "explicit DACL"):
                    p._pin(leaf)

    def test_exact_approval_bytes_identity_and_claim(self):
        claim = {"nonce": "b" * 32, "kind": "history-copy-approval-v1"}
        raw = json.dumps(claim).encode()
        p = provider(raw)
        approval = {"sha256": hashlib.sha256(raw).hexdigest()}
        with patch.object(p, "check"), patch.object(subject, "pinned_json", return_value=nullcontext(claim)), \
             patch("builtins.open", unittest.mock.mock_open(read_data=raw)), \
             patch.object(subject, "exclusive_file", return_value=nullcontext((None, None, INFO))):
            self.assertFalse(p.verify_external_approval(claim, {"sha256": "0" * 64}))
            self.assertTrue(p.verify_external_approval(claim, approval))
            self.assertTrue(p.approved[1].endswith(claim["nonce"] + ".json"))
        with patch.object(p, "check"), patch.object(subject, "pinned_json", return_value=nullcontext({})), \
             patch("builtins.open", unittest.mock.mock_open(read_data=raw)):
            self.assertFalse(p.verify_external_approval(claim, approval))
        bad_info = (1, 9, 0, 16, 0, 0, ACL)
        with patch.object(p, "check"), patch.object(subject, "pinned_json", return_value=nullcontext(claim)), \
             patch("builtins.open", unittest.mock.mock_open(read_data=raw)), \
             patch.object(subject, "exclusive_file", return_value=nullcontext((None, None, bad_info))):
            self.assertFalse(p.verify_external_approval(claim, approval))

    def test_exactly_32_scoped_mini_manifests(self):
        p = provider()
        rows = [(subject._OLD_MINI + "\\minibattle\\batch%02d\\manifest.json" % n, b"{}") for n in range(32)]
        rows.append((subject._KEEP_GO + r"\batch\manifest.json", b"{}"))
        with patch.object(p, "check"), patch.object(p, "_inventory", return_value=(rows, {})):
            self.assertEqual(len(p.inventory_originals()), 33)
        for bad in (rows[:-2] + rows[-1:], rows[:-2] + [(subject._OLD_MINI + r"\minibattle\x\y\manifest.json", b"{}")] + rows[-1:]):
            with patch.object(p, "check"), patch.object(p, "_inventory", return_value=(bad, {})):
                with self.assertRaisesRegex(ValueError, "mini_manifest_scope_mismatch"):
                    p.inventory_originals()

    def test_consumption_requires_exact_verified_approval_and_readback(self):
        p = provider()
        claim = {"nonce": "b" * 32}
        digest = p.approval_pin["sha256"]
        with patch.object(p, "check"):
            with self.assertRaisesRegex(ValueError, "external_approval_required"):
                p.consume_new(claim, {"sha256": digest})
            p.approved = (dict(claim), subject._ISSUED + r"\approved.json")
            p.pins[subject._CONSUMED] = IDENTITY
            api = unittest.mock.Mock()
            api.ancestor_identity.return_value = (1, 2)
            with patch.object(p, "_pin", return_value=(api, 1, (), ())), \
                 patch.object(subject, "_file_creation_parent", return_value=nullcontext((api, 2, INFO))), \
                 patch.object(subject, "copy_verified") as copy, \
                 patch.object(subject, "pinned_json", return_value=nullcontext(claim)):
                api.inspect.return_value = INFO
                p.consume_new(claim, {"sha256": digest})
                self.assertTrue(p.consumed)
                self.assertEqual(copy.call_args.args[5], claim["nonce"] + ".json")

    def test_copy_row_refuses_out_of_scope_before_creation(self):
        p = provider()
        p.consumed, p.destination, p.records = True, subject._NEW_MINI + r"\legacy", []
        with patch.object(p, "check"), patch.object(subject, "create_child") as create:
            with self.assertRaisesRegex(ValueError, "migration_row_out_of_scope"):
                with p.copy_parent({"original": r"f:\elsewhere\manifest.json", "current": r"f:\elsewhere\out"}):
                    pass
            create.assert_not_called()

    def test_copy_parent_creates_only_expected_chain_once(self):
        p = provider()
        p.consumed, p.destination = True, subject._NEW_MINI + r"\legacy"
        old = subject._OLD_MINI + r"\minibattle\batch\manifest.json"
        row = {"original": old, "current": p.destination + r"\minibattle\batch\manifest.json"}
        p.records = [(old, b"{}")]
        p.pins[subject._NEW_MINI] = IDENTITY
        api = unittest.mock.Mock()
        api.ancestor_identity.return_value = (1, 2)
        with ExitStack() as stack:
            p.stack = stack
            with patch.object(p, "check"), patch.object(p, "_pin", return_value=(api, 1, (), ())), \
                 patch.object(subject, "open_create_directory", return_value=nullcontext((api, 2, INFO))), \
                 patch.object(subject, "_file_creation_parent", return_value=nullcontext((api, 3, INFO))), \
                 patch.object(subject, "create_child", side_effect=lambda *args: nullcontext((api, 4, INFO))) as create:
                for _ in range(2):
                    with p.copy_parent(row) as result:
                        self.assertEqual(result, (3, INFO, "manifest.json", ACL))
                self.assertEqual([call.args[1] for call in create.call_args_list], ["legacy", "minibattle", "batch"])


if __name__ == "__main__":
    unittest.main()
