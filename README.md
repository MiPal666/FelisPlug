# Felis Plug for EZVIZ

Unofficial Sailfish OS client for EZVIZ smart plugs.

## Features

- Automatic smart plug detection
- ON/OFF control
- Online/offline status
- Manual refresh
- Persistent session without storing the password
- MFA support
- Czech and English localization
- Easy support for additional translations
- Sailfish cover with plug statistics

## Requirements

- Sailfish OS (aarch64 RPM for the Jolla Phone 2026)
- EZVIZ account

## Install via Harpoon

Open [Harpoon](https://github.com/JuhaniLehtimaeki/Harpoon), choose **Scan QR code** and scan the code below to add the application and receive future updates from GitHub Releases. Alternatively, add the [repository URL](https://github.com/MiPal666/FelisPlug) manually.

<img src="docs/harpoon-qr.svg" alt="Harpoon QR code for FelisPlug" width="222">

## Installation and build

Download the current RPM from the [GitHub releases](https://github.com/MiPal666/FelisPlug/releases).
To build with the Sailfish SDK from the project root (aarch64 target):

```sh
sfdk -c target=SailfishOS-5.1.0.11-aarch64.default -c no-fix-version build
```

The package includes a native launcher and compiles the Czech translation from
source. The displayed version is taken from the RPM version and release.

## Privacy and security

- Your EZVIZ password is never stored.
- Session and refresh tokens are stored in owner-only device-lock Sailfish Secrets. The configuration contains opaque secret identifiers and optional sign-in account metadata, not tokens.
- Existing plaintext sessions are migrated only after successful secure storage and readback. Local logout is recorded before secret cleanup; server logout may remain unconfirmed when offline.
- HTTPS requests validate the server certificate and the EZVIZ regional API hostname; HTTP redirects are refused.
- Rolling back to 1.0.0 after migration requires signing in again; do not recreate a plaintext token file.

## Disclaimer

Felis Plug is an unofficial client and is not affiliated with, endorsed by,
or supported by EZVIZ or Hikvision.

The application uses an unofficial/reverse-engineered EZVIZ consumer API.
Changes to the EZVIZ service may therefore cause the application to stop
working.

## License

Felis Plug is licensed under the GNU General Public License v3.0 or later
(GPL-3.0-or-later).

Parts of the EZVIZ cloud backend are based on pyEzvizApi by RenierM26,
which is licensed under the Apache License 2.0. See [LICENSE](LICENSE),
[THIRD_PARTY.md](THIRD_PARTY.md) and [Apache-2.0](docs/Apache-2.0.txt).

Created by Michal with the assistance of Klára (AI).

More Felis applications: https://apps.feliscatus.cz
