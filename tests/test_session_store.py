# SPDX-License-Identifier: GPL-3.0-or-later
"""Crash/recovery regression tests using an isolated, in-memory Secrets double."""
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "qml" / "python"))
from felisplug_store import SessionStore, StorageError


def token(suffix="1"):
    return {"session_id": "TEST-SESSION-" + suffix,
            "rf_session_id": "TEST-REFRESH-" + suffix,
            "api_url": "apiieu.ezvizlife.com",
            "account": "test@example.invalid", "username": "dummy"}


class FakeSecrets:
    def __init__(self):
        self.items = {}
        self.fail_store = False
        self.fail_delete = False
        self.bad_readback = False

    def __call__(self, op, key, data=None):
        if op == "store":
            if self.fail_store:
                raise StorageError("Injected store failure")
            self.items[key] = data
            return True
        if op == "read":
            return b"mismatch" if self.bad_readback else self.items.get(key)
        if op == "delete":
            if self.fail_delete:
                raise StorageError("Injected delete failure")
            self.items.pop(key, None)
            return True
        raise AssertionError("Unexpected operation")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name) / "config"
        self.secrets = FakeSecrets()
        self.store = SessionStore(self.directory, self.secrets)

    def state(self):
        return json.loads(self.store.state_file.read_text())

    def legacy(self, value=None):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.store.legacy_file.write_text(json.dumps(value if value is not None else token()))
        self.store.legacy_file.chmod(0o600)

    def test_new_session_has_no_plaintext_token_file(self):
        self.assertTrue(self.store.save(token()))
        self.assertEqual(self.store.load(), token())
        self.assertFalse(self.store.legacy_file.exists())
        self.assertEqual(len(self.secrets.items), 1)
        self.assertNotIn("TEST-SESSION", self.store.state_file.read_text())
        self.assertNotIn("TEST-REFRESH", self.store.state_file.read_text())

    def test_successful_legacy_migration(self):
        self.legacy()
        orphan = self.directory / "session-abcdefgh.json"
        orphan.write_text("TEST-SESSION-orphan")
        self.assertEqual(self.store.load(), token())
        self.assertFalse(self.store.legacy_file.exists())
        self.assertFalse(orphan.exists())
        self.assertTrue(self.state()["legacy_consumed"])
        self.assertEqual(self.store.load(), token())

    def test_failed_migration_retains_legacy_until_retry(self):
        self.legacy()
        self.secrets.fail_store = True
        with self.assertRaises(StorageError):
            self.store.load()
        self.assertTrue(self.store.legacy_file.exists())
        self.assertTrue(self.state()["pending"])
        self.secrets.fail_store = False
        self.assertEqual(self.store.load(), token())
        self.assertFalse(self.store.legacy_file.exists())
        self.assertEqual(len(self.secrets.items), 1)

    def test_migration_readback_mismatch_is_not_committed(self):
        self.legacy()
        self.secrets.bad_readback = True
        with self.assertRaises(StorageError):
            self.store.load()
        self.assertTrue(self.store.legacy_file.exists())
        self.assertFalse(self.state()["active"])
        self.assertTrue(self.state()["pending"])
        self.secrets.bad_readback = False
        self.assertEqual(self.store.load(), token())
        self.assertEqual(len(self.secrets.items), 1)

    def test_rotation_retires_old_secret(self):
        self.store.save(token("1"))
        old = self.state()["active"]
        self.store.save(token("2"))
        self.assertNotIn(old, self.secrets.items)
        self.assertEqual(len(self.secrets.items), 1)
        self.assertEqual(self.store.load(), token("2"))

    def test_rotation_write_failure_preserves_active_pointer(self):
        self.store.save(token("1"))
        old = self.state()["active"]
        self.secrets.fail_store = True
        with self.assertRaises(StorageError):
            self.store.save(token("2"))
        self.assertEqual(self.state()["active"], old)
        self.secrets.fail_store = False
        self.assertEqual(self.store.load(), token("1"))
        self.assertEqual(len(self.secrets.items), 1)

    def test_interrupted_pointer_commit_retires_uncommitted_secret(self):
        self.store.save(token("1"))
        old = self.state()["active"]
        original = self.store._write_state
        def fail_commit(state):
            if state["active"] and state["active"] != old:
                raise StorageError("Injected pointer commit failure")
            original(state)
        with patch.object(self.store, "_write_state", side_effect=fail_commit):
            with self.assertRaises(StorageError):
                self.store.save(token("2"))
        self.assertEqual(self.state()["active"], old)
        self.assertEqual(len(self.secrets.items), 2)
        self.assertEqual(self.store.load(), token("1"))
        self.assertEqual(len(self.secrets.items), 1)

    def test_committed_pointer_survives_retired_cleanup_failure(self):
        self.store.save(token("1"))
        self.secrets.fail_delete = True
        with self.assertRaises(StorageError):
            self.store.save(token("2"))
        self.assertTrue(self.state()["retired"])
        self.secrets.fail_delete = False
        self.assertEqual(self.store.load(), token("2"))
        self.assertEqual(len(self.secrets.items), 1)

    def test_logout_tombstone_prevents_resurrection_when_delete_fails(self):
        self.store.save(token())
        self.secrets.fail_delete = True
        self.assertFalse(self.store.clear("test@example.invalid"))
        self.assertFalse(self.state()["active"])
        self.assertTrue(self.state()["retired"])
        with self.assertRaises(StorageError):
            self.store.load()
        self.secrets.fail_delete = False
        self.assertEqual(self.store.load(), {"account": "test@example.invalid"})
        self.assertEqual(self.secrets.items, {})

    def test_plaintext_is_not_used_after_secure_pointer_commit(self):
        self.store.save(token("new"))
        self.legacy(token("old"))
        self.assertEqual(self.store.load(), token("new"))
        self.assertFalse(self.store.legacy_file.exists())

    def test_logout_deletes_legacy_even_without_native_secret(self):
        self.legacy()
        self.assertTrue(self.store.clear("test"))
        self.assertFalse(self.store.legacy_file.exists())
        self.assertEqual(self.store.load(), {"account": "test"})

    def test_no_fallback_to_legacy_when_active_secret_missing(self):
        self.store.save(token())
        self.secrets.items.clear()
        self.legacy(token("old"))
        with self.assertRaises(StorageError):
            self.store.load()
        self.assertFalse(self.store.legacy_file.exists())

    def test_permissions(self):
        self.store.save(token())
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.store.state_file.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.directory / "secure-session.lock").stat().st_mode), 0o600)

    def test_reject_legacy_symlink(self):
        self.directory.mkdir()
        target = Path(self.tmp.name) / "target.json"
        target.write_text(json.dumps(token()))
        self.store.legacy_file.symlink_to(target)
        with self.assertRaises(StorageError):
            self.store.load()
        self.assertEqual(self.secrets.items, {})
        self.assertTrue(target.exists())

    def test_reject_duplicate_secret_identifiers(self):
        self.store.save(token())
        state = self.state()
        state["pending"] = state["active"]
        self.store.state_file.write_text(json.dumps(state))
        with self.assertRaises(StorageError):
            self.store.load()
        self.assertEqual(len(self.secrets.items), 1)

    def test_parallel_storage_operation_fails_closed(self):
        with self.store._locked():
            with self.assertRaises(StorageError):
                self.store.save(token())

    def test_logged_out_legacy_migrates_without_secret(self):
        self.legacy({"account": "test", "api_url": "apiieu.ezvizlife.com"})
        self.assertEqual(self.store.load(), {"account": "test"})
        self.assertFalse(self.store.legacy_file.exists())
        self.assertEqual(self.secrets.items, {})

    def test_invalid_pending_identifier_is_never_passed_to_secrets(self):
        self.store.save(token())
        state = self.state()
        state["pending"] = "../invalid"
        self.store.state_file.write_text(json.dumps(state))
        with self.assertRaises(StorageError):
            self.store.load()


if __name__ == "__main__":
    unittest.main()
