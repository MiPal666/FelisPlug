# Changelog

## 1.0.1

- Protect session and refresh tokens with owner-only Sailfish Secrets.
- Migrate existing sessions after verified secure storage; recover interrupted transactions.
- Validate regional EZVIZ HTTPS endpoints and refuse HTTP redirects.
- Limit JSON response sizes, nesting and pagination budgets.
- Expire and clear pending MFA credentials; preserve leading zeroes in verification codes.
- Distinguish local logout from confirmed server logout.
- Avoid retrying relay commands after ambiguous errors and retain confirmed device state.
- Sanitize backend errors and clear login fields; update Czech translations.
- Add offline and loopback TLS regression tests.
- Read the installed RPM version at startup to avoid stale About version after incremental builds.

## 1.0.0

- Add a native application launcher and build-time RPM version.
- Standardize About, credits, project links and license information.
- Move cover statistics higher to clear the refresh action.
- Update translations, licensing notices and package metadata.
- No changes to EZVIZ authentication or plug control logic.

## 0.2.0

- Refresh the plug list from the cover and when returning to the app.
- Improve unavailable-device feedback and cover statistics.

## 0.1.0

- Initial public release
- EZVIZ account login with MFA support
- Automatic smart plug discovery
- Plug on/off control
- Online/offline detection
- Persistent session
- Czech and English localization
- Sailfish cover statistics
