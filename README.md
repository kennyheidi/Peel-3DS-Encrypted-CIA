<p align="center"><strong>English</strong> · <a href="README.ko.md">한국어</a> · <a href="README.zh-CN.md">简体中文</a></p>

<p align="center"><a href="assets/logo.png"><img src="assets/logo.png" width="180" height="180" alt="Peel lettering inside a peeled orange"></a></p>

<h1 align="center">Peel</h1>

<p align="center">
  <a href="https://github.com/ievy3/Peel-3DS/releases"><img src="assets/current-release.svg" alt="Current release"></a>
  <a href="https://github.com/ievy3/Peel-3DS/releases"><img src="https://img.shields.io/github/downloads/ievy3/Peel-3DS/total?label=GitHub%20Downloads&amp;color=176da3&amp;cacheSeconds=3600" alt="Total GitHub release asset downloads"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0--or--later-167645" alt="Peel license GPL-3.0-or-later"></a>
</p>

<p align="center">A standalone, dual-screen Nintendo 3DS emulator with a core and graphics driver tuned for the RG DS Plus.</p>
<p align="center"><sub>Peel is independent of Nintendo. Nintendo 3DS is a trademark of Nintendo.</sub></p>


<p align="center"><a href="https://github.com/ievy3/Peel-3DS/releases/tag/v0.3.1"><strong>v0.3.1 · Stable</strong></a> · BananaOS 0.7.0, 0.8.0 and 0.8.1</p>

<p align="center"><a href="https://github.com/ievy3/Peel-3DS/releases/download/v0.3.1/Peel-3DS-v0.3.1-BananaOS-aarch64.zip"><strong>Download ZIP · AArch64</strong></a> · <a href="#install-on-bananaos">Install</a> · <a href="docs/guide.md">User guide</a></p>

<p align="center">
  <a href="assets/screenshots/v0.1.8/library-top-en.png"><img src="assets/screenshots/v0.1.8/library-top-en.png" width="48%" alt="Eight fictional games in the Peel library with Skybound selected"></a>
  <a href="assets/screenshots/v0.1.8/fit-top-en.png"><img src="assets/screenshots/v0.1.8/fit-top-en.png" width="48%" alt="Top screen fit preview with the original aspect ratio and bars above and below"></a>
  <br>
  <a href="assets/screenshots/v0.1.8/library-bottom-en.png"><img src="assets/screenshots/v0.1.8/library-bottom-en.png" width="48%" alt="Touch controls for Skybound with Play, resolution and screen fit options"></a>
  <a href="assets/screenshots/v0.1.8/fit-bottom-en.png"><img src="assets/screenshots/v0.1.8/fit-bottom-en.png" width="48%" alt="Quick settings with Top screen fit set to Keep aspect"></a>
</p>

<p align="center"><sub>Peel v0.1.8 · Game library (left) and Quick settings (right). The eight fictional games use AI-generated icons. No games are included.</sub></p>

<details><summary>View the Manage menu</summary>

<p align="center">
  <a href="assets/screenshots/v0.1.8/manage-top-en.png"><img src="assets/screenshots/v0.1.8/manage-top-en.png" width="48%" alt="Manage explains what the CIA installer can install"></a>
  <a href="assets/screenshots/v0.1.8/manage-bottom-en.png"><img src="assets/screenshots/v0.1.8/manage-bottom-en.png" width="48%" alt="Manage menu with shortcuts for game mods and installed content"></a>
</p>
</details>

## New in v0.3.1

- **Quick resume** can now load automatically per game. Restart from the pause menu after saving your progress.
- **OpenGL ES** can prepare shaders early in Skip draws mode. Both renderers avoid some unnecessary texture work.
- **Emergency recovery** filters short memory dips and spaces out saves. Diagnostics include graphics and recovery details.
- **Vulkan** remains experimental. Its FPS counter moves above the picture when space and hardware allow.

[Full 0.3.1 notes and credits](docs/releases/v0.3.1.md) · [Previous preview · v0.3.0](https://github.com/ievy3/Peel-3DS/releases/tag/v0.3.0)

## Features

- Browse games on the top screen and use the touchscreen to launch them, mark favorites or adjust the picture.
- Set resolution, screen fit and mods per game. Use the on-screen keyboard for text and **L2** or **R2** with the left stick for optional tilt controls.
- Each game has five save slots. Enable Quick Resume to save separately when you quit. Save in-game regularly, especially before quitting.
- Turn on cheats from the built-in list or add your own Gateway codes per game. Built-in cheats are off by default and not guaranteed to work. Back up your save first.

## Community settings

<p align="center"><a href="https://ievy3.github.io/Peel-3DS-Settings/?lang=en"><img src="assets/screenshots/settings/site-en.png" width="720" alt="Peel Settings with a game and title ID search box, a device filter and a measured results filter"></a></p>

Search by game name or title ID, filter by device and compare performance reports. Enter the values you want to try in the game’s settings. In-app downloads and sharing are [planned for a later release](https://github.com/ievy3/Peel-3DS/milestone/14).

[Peel Settings](https://ievy3.github.io/Peel-3DS-Settings/?lang=en) · [Share your settings](https://github.com/ievy3/Peel-3DS-Settings/issues/new?template=share-settings.yml)

<a id="install-on-bananaos-070"></a>

## Install on BananaOS

Peel has been tested on **RG DS Plus**. **RG DS** support is experimental. Only the 640×480 layout has been checked in software.

**Updating from v0.1.4 or later?** Connect to Wi-Fi, open **X → System → START** and [check for updates](docs/guide.md#in-app-updates). To include pre-releases, choose **Update channel → Beta** or enable **Include pre-releases** in older versions.

1. Download the BananaOS AArch64 ZIP from [Releases](https://github.com/ievy3/Peel-3DS/releases/tag/v0.3.1). Power off the handheld, remove the first SD card and back up any `peel/` and `3ds-dev/` folders.
2. Extract the ZIP to the **root of the first card’s data partition**. Merge `store/` with the existing folder, replacing only Peel files. Check for `store/tiles/Peel 3DS.sh`.
3. Put your own decrypted games or homebrew in `roms/3ds/` on either card. The ZIP includes no games or console keys. Encrypted `.cia` packages can be installed when you supply your own keys at runtime (see [CIA installation](docs/guide.md#cia)).
4. Reinsert the card, power on and open [**Apps → Peel**](assets/screenshots/bananaos-apps.png). Press **A** to play or choose **Homebrew → Display & input test** if the library is empty.

In 0.3.1, **Apps → Peel 3DS** becomes **Apps → Peel** after the first launch and a launcher refresh. Custom names are preserved.

<details><summary>Verify the installation ZIP · SHA-256</summary><code>d0a2a8aeb5392bee83d35950750ac6df9e4e7ca2312047ad4e3738ec8423d389</code></details>

## Quick controls

| Where | Buttons | Action |
| --- | --- | --- |
| Library | **SELECT** / **X** | Search / Open settings |
| Library | **F → SELECT** / **START** | Auto scale / Preview available manual states |
| In game | **F** | Pause and open the menu |
| In game | **F + R1** / **F + L1** | Overwrite the selected save slot / Load it |
| In game | **F + L3** / **F + Y** | Cycle screen fit / Toggle FPS |
| In game | **F + START** | Quit to the library |

[User guide](docs/guide.md) · [CIA installation](docs/guide.md#cia) · [Graphics and mods](docs/guide.md#graphics-and-mod-profiles) · [Saves and troubleshooting](docs/guide.md#saves-troubleshooting-and-removal)

## Credits and licenses

[Noctil Patchworks (@ievy3)](https://github.com/ievy3) adapted Azahar RF and Mesa for the RG DS Plus and built Peel’s dual-screen frontend and standalone app.

Peel’s own code is licensed under the [GNU GPL version 3 or later](LICENSE). Third-party components keep their own terms. See [Credits and licenses](THIRD_PARTY.md).

[Build](docs/build.md) · [Test](test-device/README.md) · [Runtime source](https://github.com/ievy3/Peel-3DS/releases/download/v0.3.1/Peel-3DS-v0.3.1-source.tar.gz) · [Credits and licenses](THIRD_PARTY.md) · [Supplemental notices](test-device/vendor/THIRD-PARTY-NOTICES.txt) · [Cheat database](cheats/README.md)
