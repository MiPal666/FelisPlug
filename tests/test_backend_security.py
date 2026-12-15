# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline regression tests. No real EZVIZ credentials or network required."""
import io
import json
from pathlib import Path
import ssl
import sys
import time
import unittest
from unittest.mock import patch, Mock
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "qml" / "python"))
import felisplug_backend as backend


def ok(**fields):
    return dict(meta={"code": 200}, **fields)


def login_payload(host="apiieu.ezvizlife.com"):
    return ok(loginSession={"sessionId": "dummy-session", "rfSessionId": "dummy-refresh"},
              loginArea={"apiDomain": host}, loginUser={"username": "dummy"})


class BackendTests(unittest.TestCase):
    def setUp(self):
        backend._clear_pending()
        backend._token = {}
        self.addCleanup(backend._clear_pending)

    def test_allowed_regional_hosts(self):
        for host in ("apiieu.ezvizlife.com", "apiius.ezvizlife.com", "apiiindia.ezvizlife.com"):
            self.assertEqual(backend._validated_host(host), host)

    def test_reject_untrusted_hosts(self):
        for host in ("example.org", "apiieu.ezvizlife.com.example.org",
                     "apiieu.ezvizlife.com@bad.example", "apiieu.ezvizlife.com:443",
                     "https://apiieu.ezvizlife.com", "apiieu.ezvizlife.com/",
                     "apiieu.ezvizlife.com.", "apiieu.ezvizlife.com\n",
                     "foo.ezvizlife.com", "127.0.0.1", "", None):
            with self.subTest(host=host), self.assertRaises(backend.TransportError):
                backend._validated_host(host)

    def test_invalid_saved_host_never_opens_connection(self):
        backend._token = {"api_url": "example.org", "session_id": "dummy"}
        with patch.object(backend, "_make_opener") as opener:
            with self.assertRaises(backend.TransportError):
                backend._http_json("GET", "/test")
            opener.assert_not_called()

    def test_tls_verification_enabled(self):
        handler = next(h for h in backend._make_opener().handlers
                       if isinstance(h, urllib.request.HTTPSHandler))
        self.assertTrue(handler._context.check_hostname)
        self.assertEqual(handler._context.verify_mode, ssl.CERT_REQUIRED)

    def test_redirect_handler_rejects_all_locations(self):
        handler = backend._NoRedirect()
        request = urllib.request.Request("https://apiieu.ezvizlife.com/test")
        for code in (301, 302, 303, 307, 308):
            for target in ("https://apiieu.ezvizlife.com/other",
                           "https://example.org/", "http://apiieu.ezvizlife.com/"):
                self.assertIsNone(handler.redirect_request(request, None, code, "", {}, target))

    def test_http_error_does_not_expose_body_or_url(self):
        response = urllib.error.HTTPError("https://example.org/?token=PRIVATE", 302,
                                         "PRIVATE", {}, io.BytesIO(b"PRIVATE"))
        with patch.object(backend, "_make_opener") as factory:
            factory.return_value.open.side_effect = response
            with self.assertRaises(backend.TransportError) as error:
                backend._http_json("GET", "/test")
        self.assertNotIn("PRIVATE", str(error.exception))

    def test_http_401_refresh_only_for_authenticated_requests(self):
        backend._token = {"session_id": "dummy", "rf_session_id": "refresh"}
        error = urllib.error.HTTPError("https://example.org", 401, "", {}, io.BytesIO(b""))
        with patch.object(backend, "_make_opener") as factory, patch.object(backend, "_refresh_session") as refresh:
            factory.return_value.open.side_effect = error
            with self.assertRaises(backend.TransportError):
                backend._http_json("POST", "/test", include_session=False)
            refresh.assert_not_called()

    def test_http_401_retries_once(self):
        backend._token = {"session_id": "dummy", "rf_session_id": "refresh"}
        error = urllib.error.HTTPError("https://example.org", 401, "", {}, io.BytesIO(b""))
        with patch.object(backend, "_make_opener") as factory, patch.object(backend, "_refresh_session") as refresh:
            factory.return_value.open.side_effect = [error, io.BytesIO(b'{"meta":{"code":200}}')]
            self.assertEqual(backend._http_json("GET", "/test"), ok())
            refresh.assert_called_once()
            self.assertEqual(factory.return_value.open.call_count, 2)

    def test_refresh_endpoint_failure_does_not_enable_legacy_retry(self):
        backend._token = {"session_id": "dummy", "rf_session_id": "refresh"}
        error = urllib.error.HTTPError("https://example.org", 401, "", {}, io.BytesIO(b""))
        with patch.object(backend, "_make_opener") as factory, patch.object(
                backend, "_refresh_session", side_effect=backend.EzvizError("Unsupported", 404)):
            factory.return_value.open.side_effect = error
            with self.assertRaises(backend.TransportError):
                backend._set_switch_request("dummy", True)
            self.assertEqual(factory.return_value.open.call_count, 1)

    def test_json_response_size_limit(self):
        with patch.object(backend, "MAX_RESPONSE_BYTES", 16):
            with self.assertRaises(backend.TransportError):
                backend._json_from_response(io.BytesIO(b" " * 17))

    def test_json_depth_and_structure(self):
        payload = {"x": 1}
        for _ in range(40):
            payload = {"x": payload}
        for raw in (json.dumps(payload).encode(), b"[]", b"null", b"PRIVATE invalid", b"\xff"):
            with self.subTest(raw=raw[:12]), self.assertRaises(backend.TransportError) as error:
                backend._json_from_response(io.BytesIO(raw))
            self.assertNotIn("PRIVATE", str(error.exception))

    def test_page_budget(self):
        budget = [8]
        self.assertEqual(backend._json_from_response(io.BytesIO(b'{"x":1}'), budget), {"x": 1})
        with self.assertRaises(backend.TransportError):
            backend._json_from_response(io.BytesIO(b'{"x":2}'), budget)

    def test_region_rejects_foreign_host_before_second_request(self):
        reply = {"meta": {"code": 1100}, "loginArea": {"apiDomain": "evil.example"}}
        with patch.object(backend, "_http_json", return_value=reply) as http:
            with self.assertRaises(backend.TransportError):
                backend._perform_login("test", "dummy-hash")
            http.assert_called_once()

    def test_region_loop_bounded(self):
        reply = {"meta": {"code": 1100}, "loginArea": {"apiDomain": backend.DEFAULT_API}}
        with patch.object(backend, "_http_json", return_value=reply) as http:
            with self.assertRaises(backend.TransportError):
                backend._perform_login("test", "dummy-hash")
            http.assert_called_once()

    def test_region_success_without_mutating_current_token(self):
        backend._token = {"account": "old"}
        reply = {"meta": {"code": 1100}, "loginArea": {"apiDomain": "apiius.ezvizlife.com"}}
        with patch.object(backend, "_http_json", side_effect=[reply, login_payload("apiius.ezvizlife.com")]) as http:
            candidate = backend._perform_login("new", "dummy-hash")
            self.assertEqual(candidate["api_url"], "apiius.ezvizlife.com")
            self.assertEqual(candidate["account"], "new")
            self.assertEqual(backend._token, {"account": "old"})
            self.assertEqual(http.call_args.kwargs["host"], "apiius.ezvizlife.com")

    def test_login_failure_does_not_retain_hash(self):
        with patch.object(backend, "_perform_login", side_effect=backend.EzvizError("Incorrect password", 1014)):
            self.assertEqual(backend.login("test", "dummy")["status"], "error")
        self.assertIsNone(backend._pending)

    def test_mfa_cancel_clears_pending(self):
        with patch.object(backend, "_perform_login", side_effect=backend.MfaRequired(backend.DEFAULT_API)):
            self.assertEqual(backend.login("test", "dummy")["status"], "mfa_required")
        self.assertIsNotNone(backend._pending)
        self.assertEqual(backend.cancel_mfa()["status"], "login_required")
        self.assertIsNone(backend._pending)

    def test_mfa_expired_context_cannot_be_submitted(self):
        self.assertFalse(backend._set_pending("test", "hash", backend.DEFAULT_API, time.monotonic() - 1))
        with patch.object(backend, "_perform_login") as login:
            self.assertEqual(backend.submit_mfa("123456")["status"], "login_required")
            login.assert_not_called()

    def test_mfa_wrong_code_keeps_original_deadline(self):
        backend._set_pending("test", "hash", backend.DEFAULT_API)
        deadline = backend._pending[3]
        with patch.object(backend, "_perform_login", side_effect=backend.EzvizError("Invalid code", 1011)):
            self.assertEqual(backend.submit_mfa("123456")["status"], "error")
        self.assertEqual(backend._pending[3], deadline)

    def test_mfa_preserves_leading_zero_and_clears_context(self):
        backend._set_pending("test", "hash", backend.DEFAULT_API)
        with patch.object(backend, "_perform_login", return_value={"session_id": "dummy"}) as login, \
                patch.object(backend, "_commit_login", return_value={"status": "ok"}):
            self.assertEqual(backend.submit_mfa("012345")["status"], "ok")
            self.assertEqual(login.call_args.args[3], "012345")
        self.assertIsNone(backend._pending)

    def test_mfa_transport_failure_requires_new_login(self):
        backend._set_pending("test", "hash", backend.DEFAULT_API)
        with patch.object(backend, "_perform_login", side_effect=backend.TransportError("Network error")):
            self.assertEqual(backend.submit_mfa("123456")["status"], "login_required")
        self.assertIsNone(backend._pending)

    def test_logout_offline_is_not_reported_as_remote_success(self):
        backend._token = {"account": "test", "session_id": "dummy", "rf_session_id": "dummy"}
        with patch.object(backend, "_http_json", side_effect=backend.TransportError("Offline")), \
                patch.object(backend, "_save_token") as save:
            result = backend.logout()
        self.assertEqual(result["status"], "login_required")
        self.assertIn("could not be confirmed", result["error"])
        self.assertNotIn("session_id", backend._token)
        self.assertNotIn("session_id", save.call_args.args[0])

    def test_logout_persistence_failure_is_not_reported_as_success(self):
        backend._token = {"session_id": "dummy"}
        with patch.object(backend, "_http_json", return_value=ok()), \
                patch.object(backend, "_save_token", side_effect=OSError("PRIVATE")):
            result = backend.logout()
        self.assertEqual(result["status"], "error")
        self.assertNotIn("PRIVATE", result["error"])

    def test_no_legacy_retry_when_relay_outcome_unknown(self):
        with patch.object(backend, "_http_json", side_effect=backend.TransportError("Network error")) as http:
            with self.assertRaises(backend.TransportError):
                backend._set_switch_request("dummy", True)
            http.assert_called_once()

    def test_no_legacy_retry_on_auth_storage_or_ambiguous_api_error(self):
        for error in (backend.AuthRequired("Session expired"),
                      backend.EzvizError("Secure storage unavailable"),
                      backend.EzvizError("Unexpected API error", 500),
                      backend.EzvizError("Device unavailable", 2003)):
            with self.subTest(error=error), patch.object(backend, "_http_json", side_effect=error) as http:
                with self.assertRaises(backend.EzvizError):
                    backend._set_switch_request("dummy", True)
                http.assert_called_once()

    def test_legacy_fallback_only_for_unsupported_endpoint(self):
        for code in (404, 405, 501):
            with self.subTest(code=code), patch.object(
                    backend, "_http_json",
                    side_effect=[backend.EzvizError("Unsupported", code), ok()]) as http:
                backend._set_switch_request("dummy", True)
                self.assertEqual(http.call_count, 2)
                self.assertEqual(http.call_args.args[:2], ("POST", backend.SWITCH_LEGACY_PATH))

    def test_unknown_relay_not_switched(self):
        for plugs in ([], [{"serial": "dummy", "online": False, "is_on": False}],
                      [{"serial": "dummy", "online": True, "is_on": None}]):
            with patch.object(backend, "_get_plugs_raw", return_value=plugs), \
                    patch.object(backend, "_set_switch_request") as switch:
                result = backend.set_plug("dummy", True)
                self.assertEqual(result["status"], "error")
                switch.assert_not_called()

    def test_switch_returns_confirmed_state(self):
        old = [{"serial": "dummy", "online": True, "is_on": False}]
        new = [{"serial": "dummy", "online": True, "is_on": True}]
        with patch.object(backend, "_get_plugs_raw", side_effect=[old, new]), \
                patch.object(backend, "_set_switch_request") as switch, patch.object(backend.time, "sleep"):
            self.assertEqual(backend.set_plug("dummy", True)["plugs"], new)
            switch.assert_called_once_with("dummy", True)

    def test_unexpected_error_is_sanitized(self):
        self.assertNotIn("PRIVATE", backend._result_error(ValueError("PRIVATE"))["error"])


if __name__ == "__main__":
    unittest.main()
