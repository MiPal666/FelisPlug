# SPDX-License-Identifier: GPL-3.0-or-later
# Parts based on pyEzvizApi by RenierM26 and contributors (Apache-2.0).
# Modified for FelisPlug; see THIRD_PARTY.md and docs/Apache-2.0.txt.
"""Minimal EZVIZ cloud backend for Felis Plug.

Only the consumer-cloud operations needed by the application are implemented:
login/session refresh, MFA, dynamic smart-plug discovery and relay switching.

No account password is persisted. EZVIZ session credentials are stored in
owner-only Sailfish Secrets; the private config holds only opaque IDs.
"""

import hashlib
import json
import re
import ssl
from pathlib import Path
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from felisplug_store import SessionStore, StorageError


DEFAULT_API = "apiieu.ezvizlife.com"
TIMEOUT = 25
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_PAGE_BYTES = 16 * 1024 * 1024
MAX_JSON_DEPTH = 32
MAX_REGION_HOPS = 4
MFA_TTL = 300
PLUG_SWITCH_TYPE = 14

LOGIN_PATH = "/v3/users/login/v5"
LOGOUT_PATH = "/v3/users/logout/v2"
REFRESH_PATH = "/v3/apigateway/login"
MFA_SEND_PATH = "/v3/sms/nologin/checkcode"
PAGELIST_PATH = "/v3/userdevices/v1/resources/pagelist"
SWITCH_LEGACY_PATH = "/api/device/switchStatus"

CONFIG_DIR = Path.home() / ".config" / "cz.feliscatus" / "felisplug"
SESSION_FILE = CONFIG_DIR / "session.json"

_token = {}
_pending = None
_pending_timer = None
_pending_lock = threading.Lock()


class EzvizError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class TransportError(EzvizError):
    """The request outcome is unknown or its transport was rejected."""


class AuthRequired(EzvizError):
    pass


class MfaRequired(EzvizError):
    def __init__(self, host):
        super().__init__("Verification code sent")
        self.host = host


def _feature_code():
    mac = uuid.getnode()
    mac_text = ":".join(
        "{:02x}".format((mac >> shift) & 0xFF)
        for shift in range(40, -1, -8)
    )
    return hashlib.md5(mac_text.encode("utf-8")).hexdigest()


FEATURE_CODE = _feature_code()


def _headers(include_session=True):
    headers = {
        "featureCode": FEATURE_CODE,
        "clientType": "3",
        "osVersion": "",
        "clientVersion": "",
        "netType": "WIFI",
        "customno": "1000001",
        "ssid": "",
        "clientNo": "web_site",
        "appId": "ys7",
        "language": "en_GB",
        "lang": "en",
        "User-Agent": "okhttp/3.12.1",
    }
    if include_session and _token.get("session_id"):
        headers["sessionId"] = str(_token["session_id"])
    else:
        headers["sessionId"] = ""
    return headers


def _load_token():
    global _token
    _token = {}
    try:
        candidate = SessionStore(CONFIG_DIR).load()
        if candidate.get("session_id"):
            _validated_host(candidate.get("api_url"))
        _token = candidate
        return _token
    except (StorageError, OSError):
        raise EzvizError("Secure session storage unavailable. Restart or retry.") from None


def _save_token(candidate=None):
    candidate = _token if candidate is None else candidate
    try:
        store = SessionStore(CONFIG_DIR)
        if candidate.get("session_id") or candidate.get("rf_session_id"):
            _validated_host(candidate.get("api_url"))
            return store.save(candidate)
        return store.clear(candidate.get("account", ""))
    except (StorageError, OSError):
        raise EzvizError("Secure session storage unavailable. Restart or retry.") from None


def _validated_host(host):
    # Consumer regional API hosts, not arbitrary EZVIZ subdomains.
    # Do not accept URL syntax, ports, credentials, Unicode or trailing dots.
    if not isinstance(host, str) or not re.fullmatch(
            r"api[a-z0-9]{0,24}\.ezvizlife\.com", host, re.ASCII):
        raise TransportError("Untrusted EZVIZ API host")
    return host


def _api_host():
    return _validated_host(_token.get("api_url") or DEFAULT_API)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _make_opener():
    # HTTP redirects are not part of the consumer API region negotiation.
    return urllib.request.build_opener(
        _NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context())
    )


def _check_json_depth(value, depth=0):
    if depth > MAX_JSON_DEPTH:
        raise TransportError("EZVIZ JSON nesting limit exceeded")
    if isinstance(value, dict):
        for child in value.values():
            _check_json_depth(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _check_json_depth(child, depth + 1)


def _json_from_response(response, budget=None):
    raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise TransportError("EZVIZ response is too large")
    if budget is not None:
        budget[0] -= len(raw)
        if budget[0] < 0:
            raise TransportError("EZVIZ device list is too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise TransportError("EZVIZ returned invalid JSON") from None
    if not isinstance(payload, dict):
        raise TransportError("EZVIZ returned an invalid response")
    _check_json_depth(payload)
    return payload


def _http_json(method, path, params=None, data=None, host=None,
               include_session=True, retry_401=True, budget=None):
    host = _validated_host(host) if host is not None else _api_host()

    query = ""
    if params:
        query = "?" + urllib.parse.urlencode(params)

    url = "https://{}{}{}".format(host, path, query)
    body = None
    headers = _headers(include_session=include_session)

    if data is not None:
        body = urllib.parse.urlencode(data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    request = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with _make_opener().open(request, timeout=TIMEOUT) as response:
            return _json_from_response(response, budget)
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        if status == 401 and include_session and retry_401 and _token.get("rf_session_id"):
            try:
                _refresh_session()
            except AuthRequired:
                raise
            except EzvizError:
                # A failure on the refresh endpoint is not a rejection of the
                # relay endpoint; it must never enable a legacy relay retry.
                raise TransportError("Could not refresh EZVIZ session") from None
            return _http_json(
                method,
                path,
                params=params,
                data=data,
                host=_api_host(),
                include_session=include_session,
                retry_401=False,
                budget=budget,
            )
        if 300 <= status < 400:
            raise TransportError("EZVIZ HTTP redirect refused") from None
        # Explicit unsupported endpoint responses permit legacy API fallback.
        if status in (404, 405, 501):
            raise EzvizError("EZVIZ endpoint unavailable", code=status) from None
        # Do not include an untrusted error body, URL or headers in UI/logs.
        raise TransportError("EZVIZ HTTP error ({})".format(status)) from None
    except (urllib.error.URLError, OSError):
        raise TransportError("EZVIZ network or TLS error") from None


def _meta_code(payload):
    meta = payload.get("meta")
    if isinstance(meta, dict):
        return meta.get("code")
    return None


def _is_ok(payload):
    code = _meta_code(payload)
    if code is not None:
        return code in (200, "200")
    result = payload.get("resultCode")
    return result in (0, "0")


def _refresh_session():
    global _token
    if not _token.get("rf_session_id"):
        raise AuthRequired("Login required")

    payload = _http_json(
        "PUT",
        REFRESH_PATH,
        data={
            "refreshSessionId": _token["rf_session_id"],
            "featureCode": FEATURE_CODE,
        },
        retry_401=False,
    )

    code = _meta_code(payload)
    if code in (200, "200"):
        info = payload.get("sessionInfo") or {}
        candidate = dict(_token,
                         session_id=str(info.get("sessionId") or ""),
                         rf_session_id=str(info.get("refreshSessionId") or ""))
        if not candidate["session_id"] or not candidate["rf_session_id"]:
            raise AuthRequired("EZVIZ returned an incomplete session")
        try:
            _save_token(candidate)
        except Exception:
            # The cloud may already have rotated the previous refresh token.
            # Do not keep using the old in-memory session after a storage error.
            _token = {}
            raise
        _token = candidate
        return

    if code in (403, "403"):
        candidate = {"account": str(_token.get("account") or ""), "api_url": DEFAULT_API}
        _token = candidate
        clean = _save_token(candidate)
        raise AuthRequired("Session expired" if clean else
                           "Session expired. Secure storage cleanup is pending.")

    raise EzvizError("Could not refresh EZVIZ session")


def _send_mfa_code(account, host):
    payload = _http_json(
        "POST",
        MFA_SEND_PATH,
        data={"from": account, "bizType": "TERMINAL_BIND"},
        host=host,
        include_session=False,
        retry_401=False,
    )
    if not _is_ok(payload):
        raise EzvizError("Could not request MFA code")


def _perform_login(account, password_hash, host=DEFAULT_API, sms_code=None, visited=()):
    host = _validated_host(host)
    if host in visited or len(visited) >= MAX_REGION_HOPS:
        raise TransportError("EZVIZ region negotiation limit exceeded")
    payload = {
        "account": account,
        "password": password_hash,
        "featureCode": FEATURE_CODE,
        "msgType": "3" if sms_code else "0",
        "bizType": "TERMINAL_BIND" if sms_code else "",
        "cuName": "SGFzc2lv",
        "smsCode": sms_code if sms_code else "",
    }

    result = _http_json(
        "POST",
        LOGIN_PATH,
        data=payload,
        host=host,
        include_session=False,
        retry_401=False,
    )
    code = _meta_code(result)

    if code in (1100, "1100"):
        area = result.get("loginArea") or {}
        new_host = area.get("apiDomain")
        if not new_host:
            raise EzvizError("EZVIZ did not return the account region")
        return _perform_login(account, password_hash, _validated_host(new_host),
                              sms_code, visited + (host,))

    if code in (6002, "6002") and not sms_code:
        _send_mfa_code(account, host)
        raise MfaRequired(host)

    if code in (1011, "1011", 1012, "1012"):
        raise EzvizError("Invalid verification code", code=int(code))
    if code in (1013, "1013"):
        raise EzvizError("Incorrect account", code=1013)
    if code in (1014, "1014"):
        raise EzvizError("Incorrect password", code=1014)
    if code in (1015, "1015"):
        raise EzvizError("Account is locked", code=1015)
    if code in (1226, "1226"):
        raise EzvizError("Incorrect account or password", code=1226)
    if code not in (200, "200"):
        try:
            error_code = int(code)
        except (TypeError, ValueError):
            error_code = None
        raise EzvizError("EZVIZ login failed", code=error_code)

    login_session = result.get("loginSession") or {}
    login_area = result.get("loginArea") or {}
    login_user = result.get("loginUser") or {}

    candidate = {
        "session_id": str(login_session.get("sessionId") or ""),
        "rf_session_id": str(login_session.get("rfSessionId") or ""),
        "username": str(login_user.get("username") or ""),
        "api_url": _validated_host(login_area.get("apiDomain") or host),
        "account": account,
    }

    if not candidate["session_id"] or not candidate["rf_session_id"]:
        raise EzvizError("EZVIZ returned an incomplete login session")
    return candidate


def _clear_pending_locked():
    global _pending, _pending_timer
    _pending = None
    if _pending_timer is not None:
        _pending_timer.cancel()
        _pending_timer = None


def _clear_pending():
    with _pending_lock:
        _clear_pending_locked()


def _expire_pending(generation):
    with _pending_lock:
        if _pending is not None and _pending[4] is generation:
            _clear_pending_locked()


def _set_pending(account, password_hash, host, deadline=None):
    global _pending, _pending_timer
    with _pending_lock:
        _clear_pending_locked()
        if deadline is None:
            deadline = time.monotonic() + MFA_TTL
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        generation = object()
        _pending = (account, password_hash, host, deadline, generation)
        _pending_timer = threading.Timer(remaining, _expire_pending, args=(generation,))
        _pending_timer.daemon = True
        _pending_timer.start()
        return True


def _take_pending():
    with _pending_lock:
        context = _pending
        _clear_pending_locked()
        if context is not None and context[3] > time.monotonic():
            return context[:4]
        return None


def _login_required(account="", error=None):
    result = {"status": "login_required", "account": account}
    if error:
        result["error"] = error
    return result


def cancel_mfa():
    _clear_pending()
    return _login_required()


def _commit_login(candidate):
    global _token
    _save_token(candidate)
    _token = candidate
    try:
        return _result_ok()
    except AuthRequired as exc:
        return _login_required(candidate["account"], str(exc))
    except Exception:
        # Authentication is complete even if device discovery fails.
        return {"status": "ok", "plugs": [], "account": candidate["account"],
                "error": "Signed in. Device list unavailable; refresh to retry."}


def _as_bool(value):
    if isinstance(value, str):
        value = value.strip().lower()
        if value in ("1", "true", "yes", "on"):
            return True
        if value in ("0", "false", "no", "off"):
            return False
    elif type(value) is bool:
        return value
    elif type(value) is int and value in (0, 1):
        return bool(value)
    return None


def _fetch_pagelist_filter(page_filter):
    offset = 0
    limit = 30
    budget = [MAX_PAGE_BYTES]

    merged = {
        "deviceInfos": [],
        "resourceInfos": [],
        page_filter: {},
    }

    while True:
        payload = _http_json(
            "GET",
            PAGELIST_PATH,
            params={
                "groupId": -1,
                "limit": limit,
                "offset": offset,
                "filter": page_filter,
            },
            budget=budget,
        )

        if not _is_ok(payload):
            raise EzvizError("Could not load devices")

        device_infos = payload.get("deviceInfos")
        if isinstance(device_infos, list):
            merged["deviceInfos"].extend(device_infos)

        resource_infos = payload.get("resourceInfos")
        if isinstance(resource_infos, list):
            merged["resourceInfos"].extend(resource_infos)

        section = payload.get(page_filter)
        if isinstance(section, dict):
            merged[page_filter].update(section)

        page = payload.get("page") or {}
        if not page.get("hasNext"):
            break

        offset += limit
        if offset > 3000:
            raise EzvizError("Too many EZVIZ devices")

    return merged


def _fetch_pagelist():
    switch_page = _fetch_pagelist_filter("SWITCH")
    status_page = _fetch_pagelist_filter("STATUS")

    merged = switch_page
    merged["STATUS"] = status_page.get("STATUS") or {}

    known_devices = {
        str(item.get("deviceSerial"))
        for item in merged.get("deviceInfos", [])
        if isinstance(item, dict) and item.get("deviceSerial")
    }
    for item in status_page.get("deviceInfos", []):
        if not isinstance(item, dict):
            continue
        serial = item.get("deviceSerial")
        if serial and str(serial) not in known_devices:
            merged["deviceInfos"].append(item)
            known_devices.add(str(serial))

    return merged


def _get_plugs_raw():
    page = _fetch_pagelist()

    names = {}
    for item in page.get("deviceInfos", []):
        if not isinstance(item, dict):
            continue
        serial = item.get("deviceSerial")
        name = item.get("name") or item.get("deviceName") or item.get("deviceAlias")
        if serial and name:
            names[str(serial)] = str(name)

    resource_names = {}
    group_ids = {}
    for item in page.get("resourceInfos", []):
        if not isinstance(item, dict):
            continue
        serial = item.get("deviceSerial")
        if not serial:
            continue
        serial = str(serial)

        resource_name = item.get("resourceName")
        if resource_name and serial not in resource_names:
            resource_names[serial] = str(resource_name)

        group_id = item.get("groupId")
        if group_id not in (None, -1, "-1") and serial not in group_ids:
            group_ids[serial] = group_id

    plugs = []
    switches = page.get("SWITCH") or {}
    statuses = page.get("STATUS") or {}

    for serial, entries in switches.items():
        if not isinstance(entries, list):
            continue

        relay_state = None
        found = False
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                switch_type = int(entry.get("type"))
            except (TypeError, ValueError):
                continue

            if switch_type == PLUG_SWITCH_TYPE:
                found = True
                if "enable" in entry:
                    relay_state = _as_bool(entry.get("enable"))
                elif "status" in entry:
                    relay_state = _as_bool(entry.get("status"))
                break

        if not found:
            continue

        serial = str(serial)
        status_entry = statuses.get(serial) or {}
        optionals = status_entry.get("optionals") or {}
        online_raw = optionals.get("OnlineStatus")
        online = None
        try:
            online_value = int(online_raw)
            if online_value == 1:
                online = True
            elif online_value == 2:
                online = False
        except (TypeError, ValueError):
            pass

        plugs.append(
            {
                "serial": serial,
                "name": names.get(serial) or resource_names.get(serial) or serial,
                "is_on": relay_state,
                "online": online,
                "online_status": online_raw,
                "group_id": group_ids.get(serial),
            }
        )

    plugs.sort(key=lambda item: item["name"].casefold())
    return plugs


def _set_switch_request(serial, enabled):
    enable_flag = 1 if bool(enabled) else 0
    v3_path = "/v3/devices/{}/0/{}/{}/switchStatus".format(
        urllib.parse.quote(str(serial), safe=""),
        enable_flag,
        PLUG_SWITCH_TYPE,
    )

    first_error = None
    try:
        payload = _http_json("PUT", v3_path)
        if not _is_ok(payload):
            error_code = _meta_code(payload)
            if error_code is None:
                error_code = payload.get("resultCode")
            try:
                error_code = int(error_code)
            except (TypeError, ValueError):
                error_code = None
            raise EzvizError("V3 switch request failed", code=error_code)
        return
    except TransportError:
        # A failed response does not prove that the relay was not switched.
        # Never issue a second command via the legacy endpoint in this case.
        raise
    except AuthRequired:
        raise
    except EzvizError as exc:
        # Only an explicit unsupported endpoint permits the compatibility
        # fallback. Authentication, storage and other errors are not evidence
        # that the first command was rejected before execution.
        if exc.code not in (404, 405, 501):
            raise
        first_error = exc

    payload = _http_json(
        "POST",
        SWITCH_LEGACY_PATH,
        data={
            "serial": str(serial),
            "enable": str(enable_flag),
            "type": str(PLUG_SWITCH_TYPE),
            "channel": "0",
        },
    )
    if not _is_ok(payload):
        if first_error is not None:
            raise first_error
        error_code = _meta_code(payload)
        if error_code is None:
            error_code = payload.get("resultCode")
        try:
            error_code = int(error_code)
        except (TypeError, ValueError):
            error_code = None
        raise EzvizError("Switch request failed", code=error_code)


def _result_ok(plugs=None):
    return {
        "status": "ok",
        "plugs": plugs if plugs is not None else _get_plugs_raw(),
        "account": str(_token.get("account") or ""),
    }


def _result_error(message, plugs=None, serial=None, device_name=None, error_kind=None):
    result = {
        "status": "error",
        "error": str(message) if isinstance(message, (EzvizError, str)) else "Unexpected EZVIZ backend error",
        "account": str(_token.get("account") or ""),
    }
    error_code = getattr(message, "code", None)
    if error_code is not None:
        result["error_code"] = error_code
    if error_kind:
        result["error_kind"] = str(error_kind)
    if plugs is not None:
        result["plugs"] = plugs
    if serial:
        result["serial"] = str(serial)
    if device_name:
        result["device_name"] = str(device_name)
    return result


def initialize():
    """Load saved session and, when possible, return the live plug list."""
    try:
        _load_token()
        account = str(_token.get("account") or "")
        if not _token.get("session_id") or not _token.get("rf_session_id"):
            return _login_required(account)
        _refresh_session()
        return _result_ok()
    except AuthRequired as exc:
        return _login_required(str(_token.get("account") or ""), str(exc))
    except Exception as exc:
        return _result_error(exc)


def login(account, password):
    """Authenticate without persisting the password or its reusable hash."""
    _clear_pending()
    account = str(account or "").strip()
    password = str(password or "")
    if not account or not password:
        return _result_error("Enter account and password")
    if len(account) > 1024 or len(password) > 4096:
        return _result_error("Invalid account or password length")

    password_hash = hashlib.md5(password.encode("utf-8")).hexdigest()
    del password
    try:
        # Region negotiation is isolated from the currently stored account.
        candidate = _perform_login(account, password_hash)
        return _commit_login(candidate)
    except MfaRequired as exc:
        _set_pending(account, password_hash, exc.host)
        return {
            "status": "mfa_required",
            "account": account,
            "message": "Verification code sent",
        }
    except Exception as exc:
        result = _result_error(exc)
        result["account"] = account
        return result


def submit_mfa(code):
    context = _take_pending()
    if context is None:
        return _login_required(error="Verification expired. Sign in again.")
    account, password_hash, host, deadline = context
    code = str(code or "").strip()
    if not re.fullmatch(r"[0-9]{1,12}", code):
        if _set_pending(account, password_hash, host, deadline):
            result = _result_error("Verification code must contain digits only")
            result["account"] = account
            return result
        return _login_required(account, "Verification expired. Sign in again.")

    try:
        # Keep leading zeros; the service expects the code as text.
        candidate = _perform_login(account, password_hash, host, code)
        return _commit_login(candidate)
    except EzvizError as exc:
        if exc.code in (1011, 1012) and _set_pending(account, password_hash, host, deadline):
            result = _result_error(exc)
            result["account"] = account
            return result
        return _login_required(account, str(exc))
    except Exception:
        return _login_required(account, "Authentication failed. Sign in again.")


def refresh():
    try:
        if not _token:
            _load_token()
        if not _token.get("session_id"):
            raise AuthRequired("Login required")
        return _result_ok()
    except AuthRequired as exc:
        return _login_required(str(_token.get("account") or ""), str(exc))
    except Exception as exc:
        return _result_error(exc)


def set_plug(serial, enabled, device_name=None):
    serial = str(serial)
    wanted = bool(enabled)

    try:
        current = _get_plugs_raw()
        target = next((plug for plug in current if plug.get("serial") == serial), None)
        if target is None or target.get("online") is False or type(target.get("is_on")) is not bool:
            return _result_error(
                EzvizError("Device is unavailable"),
                plugs=current,
                serial=serial,
                device_name=device_name or (target or {}).get("name"),
                error_kind="device_unavailable",
            )
        if target["is_on"] is wanted:
            return _result_ok(current)

        _set_switch_request(serial, wanted)

        delays = (0.25, 0.50, 0.75, 1.00, 1.50, 2.00)
        latest = None
        for delay in delays:
            time.sleep(delay)
            latest = _get_plugs_raw()
            for plug in latest:
                if plug.get("serial") == serial:
                    if plug.get("online") is False:
                        return _result_error(
                            EzvizError("Device is unavailable"),
                            plugs=latest,
                            serial=serial,
                            device_name=device_name or plug.get("name"),
                            error_kind="device_unavailable",
                        )
                    if plug.get("is_on") is wanted:
                        return {
                            "status": "ok",
                            "plugs": latest,
                            "account": str(_token.get("account") or ""),
                        }
                    break

        return _result_error(
            EzvizError("EZVIZ cloud did not confirm the new state"),
            plugs=latest,
            serial=serial,
            device_name=device_name,
        )

    except AuthRequired as exc:
        return _login_required(str(_token.get("account") or ""), str(exc))
    except Exception as exc:
        try:
            plugs = _get_plugs_raw()
        except Exception:
            plugs = None

        code = getattr(exc, "code", None)
        unavailable = code in (2003, 2009)
        if unavailable and plugs is not None:
            for plug in plugs:
                if plug.get("serial") == serial:
                    plug["online"] = False
                    break

        return _result_error(
            exc,
            plugs=plugs,
            serial=serial,
            device_name=device_name,
            error_kind="device_unavailable" if unavailable else None,
        )


def logout():
    global _token
    _clear_pending()
    account = str(_token.get("account") or "")
    remote_ok = False
    if _token.get("session_id"):
        try:
            remote_ok = _is_ok(_http_json("DELETE", LOGOUT_PATH, retry_401=False))
        except Exception:
            pass

    candidate = {"account": account, "api_url": DEFAULT_API}
    try:
        clean = _save_token(candidate)
    except Exception:
        # Do not silently report logout if its durable state cannot be committed.
        return _result_error("Local logout could not be saved. Retry logout.")
    _token = candidate
    if not clean:
        message = ("Signed out locally. Secure storage cleanup is pending." if remote_ok else
                   "Signed out locally. Server logout unconfirmed; secure storage cleanup pending.")
    else:
        message = None if remote_ok else "Signed out locally. EZVIZ server logout could not be confirmed."
    return _login_required(account, message)
