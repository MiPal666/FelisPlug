# SPDX-License-Identifier: GPL-3.0-or-later
"""Owner-only Sailfish Secrets storage and crash-recoverable session migration."""
import base64
import ctypes
from contextlib import contextmanager
import fcntl
import hmac
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid

MAX_SECRET_BYTES = 32 * 1024
MAX_RPC_BYTES = 64 * 1024
MAX_FILE_BYTES = 64 * 1024


class StorageError(Exception):
    pass


def _native_rpc(op, secret_id, data=None):
    """Call the private native launcher ABI without exposing tokens to QML."""
    request = {"op": op, "id": secret_id}
    if data is not None:
        request["data"] = base64.b64encode(data).decode("ascii")
    payload = json.dumps(request, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_RPC_BYTES:
        raise StorageError("Secure storage request too large")
    try:
        # CDLL releases the Python GIL during the native call.
        call = ctypes.CDLL(None).felisplug_secrets_rpc
        call.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
        call.restype = ctypes.c_int
        buffer = ctypes.create_string_buffer(MAX_RPC_BYTES)
        length = call(payload, len(payload), buffer, len(buffer))
        if not 0 < length <= MAX_RPC_BYTES:
            raise StorageError("Secure storage unavailable")
        result = json.loads(buffer.raw[:length].decode("utf-8"))
        if not isinstance(result, dict):
            raise StorageError("Invalid secure storage response")
        status = result.get("status")
        if status == "missing":
            return None
        if status != "ok":
            raise StorageError("Secure storage operation failed")
        if op == "read":
            value = base64.b64decode(result["data"], validate=True)
            if not 0 < len(value) <= MAX_SECRET_BYTES:
                raise StorageError("Invalid stored session size")
            return value
        return True
    except (AttributeError, OSError, TypeError, ValueError, KeyError, RecursionError):
        raise StorageError("Secure storage unavailable") from None
    finally:
        if "buffer" in locals():
            ctypes.memset(buffer, 0, len(buffer))


def _valid_id(value):
    try:
        parsed = uuid.UUID(value)
        return bool(parsed.int) and str(parsed) == value
    except (ValueError, TypeError, AttributeError):
        return False


def _session_bytes(token):
    if not isinstance(token, dict):
        raise StorageError("Invalid session")
    clean = {}
    for key in ("session_id", "rf_session_id", "api_url", "account", "username"):
        value = token.get(key, "")
        if not isinstance(value, str):
            raise StorageError("Invalid session field")
        clean[key] = value
    if not all(clean[k] for k in ("session_id", "rf_session_id", "api_url")):
        raise StorageError("Incomplete session")
    payload = json.dumps(clean, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_SECRET_BYTES:
        raise StorageError("Session too large")
    return payload


def _decode_session(payload):
    if not isinstance(payload, bytes) or len(payload) > MAX_SECRET_BYTES:
        raise StorageError("Invalid stored session")
    try:
        return json.loads(_session_bytes(json.loads(payload.decode("utf-8"))).decode("utf-8"))
    except (ValueError, TypeError, RecursionError):
        raise StorageError("Invalid stored session") from None


def _account(value):
    if not isinstance(value, str) or len(value) > 1024:
        raise StorageError("Invalid account metadata")
    return value


class SessionStore:
    def __init__(self, directory, rpc=_native_rpc):
        self.directory = Path(directory)
        self.legacy_file = self.directory / "session.json"
        # This file contains only opaque secret IDs and optional logout metadata.
        self.state_file = self.directory / "secure-session.json"
        self.rpc = rpc

    def _ensure_directory(self):
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(fd)
                if info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode):
                    raise StorageError("Unsafe session directory")
                os.fchmod(fd, 0o700)
            finally:
                os.close(fd)
        except OSError:
            raise StorageError("Cannot protect session directory") from None

    @contextmanager
    def _locked(self):
        self._ensure_directory()
        fd = None
        try:
            fd = os.open(self.directory / "secure-session.lock",
                         os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode):
                raise StorageError("Unsafe secure session lock")
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            if fd is not None:
                os.close(fd)
            raise StorageError("Secure session storage is busy or unavailable") from None
        except StorageError:
            if fd is not None:
                os.close(fd)
            raise
        try:
            yield
        finally:
            os.close(fd)

    def _sync_directory(self):
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _read_json(self, path):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError:
            raise StorageError("Cannot read session configuration") from None
        try:
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    raise StorageError("Unsafe session configuration")
                os.fchmod(handle.fileno(), 0o600)
                raw = handle.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                raise StorageError("Session configuration too large")
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise StorageError("Invalid session configuration")
            return data
        except (OSError, ValueError, RecursionError):
            raise StorageError("Cannot read session configuration") from None

    @staticmethod
    def _validate_state(state):
        if not isinstance(state, dict) or state.get("format") != 2:
            raise StorageError("Invalid secure session state")
        active, pending, retired = state.get("active"), state.get("pending"), state.get("retired")
        if not isinstance(active, str) or not isinstance(pending, str) or not isinstance(retired, list):
            raise StorageError("Invalid secure session state")
        if len(retired) > 4 or any(not isinstance(item, str) for item in retired):
            raise StorageError("Invalid secure session state")
        if type(state.get("legacy_consumed")) is not bool:
            raise StorageError("Invalid secure session state")
        ids = [item for item in (active, pending) if item] + retired
        if any(not _valid_id(item) for item in ids) or len(ids) != len(set(ids)):
            raise StorageError("Invalid secure session identifiers")
        if not state["legacy_consumed"] and (active or retired):
            raise StorageError("Inconsistent secure session state")
        return {"format": 2, "active": active, "pending": pending, "retired": retired[:],
                "legacy_consumed": state["legacy_consumed"], "account": _account(state.get("account", ""))}

    def _read_state(self):
        state = self._read_json(self.state_file)
        if state is None:
            return {"format": 2, "active": "", "pending": "", "retired": [],
                    "legacy_consumed": False, "account": ""}
        return self._validate_state(state)

    def _write_state(self, state):
        state = self._validate_state(state)
        name = None
        try:
            fd, name = tempfile.mkstemp(prefix=".secure-session-", dir=self.directory)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                os.fchmod(handle.fileno(), 0o600)
                json.dump(state, handle, ensure_ascii=False, separators=(",", ":"))
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, self.state_file)
            self._sync_directory()
        except OSError:
            raise StorageError("Cannot commit secure session state") from None
        finally:
            if name is not None:
                try:
                    os.unlink(name)
                except FileNotFoundError:
                    pass

    def _remove_legacy(self):
        # Remove the original plaintext and only old mkstemp artifacts matching
        # the previous implementation. Never recursively delete other files.
        paths = [self.legacy_file]
        paths.extend(path for path in self.directory.glob("session-*.json")
                     if re.fullmatch(r"session-[a-z0-9_]{8}\.json", path.name))
        try:
            for path in paths:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            self._sync_directory()
        except OSError:
            raise StorageError("Plaintext session cleanup incomplete") from None

    def _cleanup(self, state):
        if state["pending"]:
            if self.rpc("delete", state["pending"]) is not True:
                raise StorageError("Pending secret cleanup failed")
            state = dict(state, pending="")
            self._write_state(state)
        while state["retired"]:
            if self.rpc("delete", state["retired"][0]) is not True:
                raise StorageError("Retired secret cleanup failed")
            state = dict(state, retired=state["retired"][1:])
            self._write_state(state)
        return state

    def load(self):
        with self._locked():
            return self._load_locked()

    def _load_locked(self):
        state = self._read_state()
        if state["legacy_consumed"]:
            # Remove plaintext before attempting deletion of retired secrets.
            self._remove_legacy()
        state = self._cleanup(state)
        if state["legacy_consumed"]:
            # The active pointer is authoritative. Never fall back to plaintext.
            if state["active"]:
                return _decode_session(self.rpc("read", state["active"]))
            return {"account": state["account"]} if state["account"] else {}

        legacy = self._read_json(self.legacy_file)
        if legacy is None or not (legacy.get("session_id") or legacy.get("rf_session_id")):
            account = _account((legacy or {}).get("account", ""))
            if not self._clear_locked(account):
                raise StorageError("Plaintext session cleanup incomplete")
            return {"account": account} if account else {}
        token = _decode_session(_session_bytes(legacy))
        self._save_locked(token)
        return token

    def save(self, token):
        with self._locked():
            return self._save_locked(token)

    def _save_locked(self, token):
        payload = _session_bytes(token)
        state = self._read_state()
        if state["legacy_consumed"]:
            self._remove_legacy()
        state = self._cleanup(state)

        # Persist an opaque pending ID before the native write. A crash before
        # pointer commit leaves the old active secret (or plaintext) authoritative.
        secret_id = str(uuid.uuid4())
        pending_state = dict(state, pending=secret_id)
        self._write_state(pending_state)
        if self.rpc("store", secret_id, payload) is not True:
            raise StorageError("Cannot store session")
        readback = self.rpc("read", secret_id)
        if not isinstance(readback, bytes) or not hmac.compare_digest(payload, readback):
            raise StorageError("Secure session verification failed")

        retired = [state["active"]] if state["active"] else []
        committed = dict(pending_state, active=secret_id, pending="", retired=retired,
                         legacy_consumed=True, account="")
        self._write_state(committed)
        # Plaintext is removed only after store, readback and pointer commit.
        self._remove_legacy()
        self._cleanup(committed)
        return True

    def clear(self, account=""):
        with self._locked():
            return self._clear_locked(account)

    def _clear_locked(self, account):
        state = self._read_state()
        retired = state["retired"] + [item for item in (state["active"], state["pending"]) if item]
        tombstone = dict(state, active="", pending="", retired=retired,
                         legacy_consumed=True, account=_account(account))
        # Commit logout BEFORE attempting deletion. A failed/offline Secrets
        # service must never cause the next start to resurrect old credentials.
        self._write_state(tombstone)
        try:
            self._remove_legacy()
            self._cleanup(tombstone)
        except (StorageError, OSError):
            return False
        return True
