# Peel · v0.3.1 · BananaOS

After the first successful launch, BananaOS lists the app as **Peel** unless you set a custom name. Restart the launcher if the old name is cached. The launcher script, update filenames and save directories keep their existing paths.

The [core patches](patches/core/README.md) are sorted by feature. Both [r35net cores](r35net/BUILD.md) include the [shared font patch](https://github.com/ievy3/Peel-3DS/blob/v0.2.11/test-device/r29/shared-font.patch). The [user guide](../docs/guide.md#per-game-shared-fonts) covers selecting a font for one game.

**GPU geometry shaders** are on by default. If sprites or particles appear incorrect, open Graphics & Mods, choose the game scope, turn the option off and restart the game. Press X in the library or Y on the pause menu row to inherit the global setting again.

This build targets the RG DS Plus running stock BananaOS 0.7.0, 0.8.0 or 0.8.1. It rebuilds the library and the game frontend using the OpenGL ES and Vulkan r35net cores and the matching r29 Mesa driver. It includes a 3DSX input test and no commercial games. The public v0.1.4 release was the first with the in-app updater.

On first launch, use L/R to browse the quick guide. To reopen it, go to System, press SELECT for Credits and press X. The selected title shows play time, last session date and FPS when available. Tap the update notification to open Updates. The audio queue now targets 80 ms instead of 64 ms to cover brief stalls. This may increase latency.

**Menu animations.** In the library, open **X → System → Menu animations**. Select **Off** to switch menus and tabs instantly and stop automatic title scrolling. This also affects pause menu tabs. The default is **On**.

## Library tools

Open **X → Manage** for the six tool cards. For the selected title, use **X → Controls → START** or **F → Up** on a selected game. See [Library tools](LIBRARY-TOOLS.md) for left stick calibration, OpenDSP installation, cheat files, thermal display, fast-forward limits, save backups, game information, compatibility, GitHub reporting and CIA installation.

## Future in-app updates

[Update instructions](../docs/guide.md#in-app-updates) · [Restore a previous version and view device tests](../docs/guide.md#restore-a-previous-version)

Once a newer version is published, open **X → System (L twice) → START** in the library, or tap Updates in the System footer. Checking on startup defaults to on. The update channel is Stable (full releases only) or Beta (full releases and pre-releases). New installations start on Stable; an earlier installation keeps its pre-release choice, and one without `updates.conf` but with files from an earlier run keeps Beta. No channel ever offers a version at or below the installed one. The app reads public GitHub releases for `ievy3/Peel-3DS` over HTTPS. A check never installs anything. Choose Download and install, then press A again to confirm. B cancels the prompt. Leave the handheld powered on until the library returns.

**3DS language and region.** In System, the top panel shows the settings Peel will pass to the selected game at its next launch. In All games, press **Y** to see this game's values. Press **X** on a per-game row to inherit the global setting. Changing the menu language does not change game text. Some games remember their language separately.

**Settings previews.** Quick, Graphics and GFX + Mods show a diagram and a short explanation on the top screen. These illustrations describe the selected option. They are not live game images or performance measurements. The underline opens under the selected tab. The orange row marker moves immediately.

**Mod profiles.** Select a game, press **X**, open **Manage** and press **Y**. Alternatively, highlight **Game mods** under **GFX + Mods** and press **SELECT**. Move with Up and Down or tap a name to preview it. L/R switches pages. A applies the selection. B returns without saving. The check mark in the list identifies the saved choice. The top panel shows detected files in the highlighted folder, without verifying the patch against your game. Choosing Off leaves your files on the card. Left and Right on the original settings row still change the active profile immediately.

**Game mods.** The top panel shows the title directory. For a named profile, put the code patch and any required `exheader.bin` together in `peel/<profile>/` inside the title directory. Peel checks the profile header when starting the game. For **Legacy**, put both files directly in the title directory. Choose a patch matching the game revision and installed update. Press **X** on Game mods to switch mods off for that title. This keeps your files in place.

Starting with v0.1.7, the library shows What's new once per version. In Updates, **X** opens the installed notes offline. **Y** requests a preview for an available update. It does not download or install the ZIP. The updater in v0.1.6 cannot preview release notes.

When preparing a release, update [whats-new.tsv](whats-new.tsv) before tagging. The first line must match the numeric release tag. Each tab-separated row contains a category (`new`, `fix`, `change` or `ui`), four titles, then four descriptions. Both groups use English, Korean, Simplified Chinese and Traditional Chinese in that order. Keep the file under 16 KiB, with at most 24 entries. The app reads the preview from `test-device/whats-new.tsv` at the selected GitHub tag. The installed copy lives in `runtime/whats-new.tsv`.

Packages must use a numeric tag such as `v0.1.4` and an asset named `Peel-3DS-v0.1.4-BananaOS-aarch64.zip` with a GitHub SHA-256 digest. The release also needs the matching `.zip.sig` file. See [release signing](../docs/release-signing.md). The worker rechecks the selected release, checks its signature, validates the archive and staged app, then replaces only the app directory. Settings live at `/data/peel/updates.conf` (`check_on_start`, `prereleases` and `channel`; `prereleases` stays the deciding key so older versions read the same choice). On this manual install, the tile recovers the prior copy if the updated library fails before presenting its first frame. After a successful in-app update, **Restore previous version** uses the backup in `/data/peel/updates/previous`. Starting with v0.1.9, the incoming app removes the older backup after presenting its first frame. Restoring swaps the two versions. Installing the ZIP manually does not create this backup.

The development package includes both r35net cores and the matching CIA helper. See [CIA integration](LIBRARY-TOOLS.md#cia-integration) and the [build steps](#build-from-pinned-inputs).

## Try it on a handheld

1. Back up any existing `peel` and `3ds-dev` data on the system card. The launcher reuses existing saves and settings. The driver in the releases up to v0.2.10 keeps existing shader caches. A driver built from source with [mesa/build.sh](mesa/README.md#build-id-and-shader-cache) has its own build ID. After an update to it, the driver cache and the stored GL programs are made again, so scenes can stutter for a moment the first time you visit them, including places you have been before. Saves and settings are not affected.
2. With the device off, extract the ZIP into the root of the **data partition** on the first card. Merge the `store` folder with the existing one. Keep all other apps. The tile should be at `store/tiles/Peel 3DS.sh`.
3. Optionally place your own decrypted games, homebrew or `.cia` packages in `roms/3ds` on either card. The picker scans that folder and up to seven levels of subfolders when it opens. It ignores hidden files, symlinks and Pocket Native scripts. Encrypted `.cia` packages need your own runtime keys in `<save>/Azahar/sysdata/keys.txt` (and optional `seeddb.bin`); see [CIA integration](LIBRARY-TOOLS.md#cia-integration).
4. Open **Apps → Peel** (initially **Peel 3DS**). Use the D-pad to move through the grid, L/R to change tabs, Y to mark a favorite, X to open settings, A to launch normally, Start to choose a saved slot when available and B to exit. The **Homebrew** tab includes **Display & input test** even when no games are on the card. User-added homebrew also appears in **All**. The top screen counts A presses and the lower screen reports touch coordinates. Use **Quit game** or F + Start to return to the picker after a normal game exit. B in the unfiltered game list closes Peel.
5. Check `peel/standalone.log` for the selected path and `peel/last.log` for frontend diagnostics. A low-memory exit is recorded in `peel/guard.log`. The package leaves kernel memory settings and the system graphics stack unchanged.

To remove this build, delete only `store/tiles/Peel 3DS.sh`, `store/tiles/media/box/Peel 3DS.png`, `store/tiles/media/label/Peel 3DS.png` and `store/apps/peel3ds/`. Keep `peel/` and `3ds-dev/` for your saves.

## Save states

During play press **F**, highlight **Save state** or **Load state**, choose slot 1–5 with **Left/Right** and press **A** twice. Press B to cancel a pending confirmation. Keep regular game saves. The [state guide](state/README.md) covers compatibility, storage and testing. Both r35net variants and the frontend must be updated together.

During play, hold **F** and tap **R1** to save or **L1** to load the selected slot. **Quick save immediately replaces that slot.** A normal launch starts on slot 1. Use Left/Right on the pause menu's Save or Load row to change slots. A small notice at the top shows progress, completion or the reason an action failed.

To undo a manual load, open **F → Load state**, select slot 1, press **Left** to choose **Undo**, then press **A** twice. The next manual load replaces this recovery point. If the backup fails, Peel cancels the load. Continue from the library skips backup. Undo restores emulator memory only.

## Library

Press **F** on a game to open its [Play Card](play-card/README.md). X opens recent sessions and comparison, Y opens Advice and Select opens Auto scale. The default is Fixed. Each renderer supports automatic scaling from 0.75× up to the selected internal resolution (1× to 2×) in the same core as Fixed. In Both screens, **Top minimum** defaults to 1×. Choose 0.75×, 1×, 1.25× or 1.5× per game with **F → Select**. Bottom resolution can further limit the bottom screen. At 0.75× the bottom stays there while Both can still adjust the top 3D scene. Restart the game after changing the scale mode.

The upper screen shows eight titles per page. The bottom screen accepts taps on the tabs, star, launch and settings controls. Swipe horizontally or tap the outer arrows to move through games. Tap the left or right half of a resolution or screen fit control to change that game's profile. A star next to a setting name means the game overrides the global setting.

Long selected titles scroll on both panels after a short pause. Press **Select** or tap **Search** to filter the current tab. Enter letters with the touch keyboard or the D-pad and A. L/R pages through additional characters from the titles, including Korean initials. ASCII case, spaces and hyphens are ignored. X deletes a character, Y clears the query, Start applies, and B cancels. B in the filtered list removes the filter.

The picker releases its display and memory before the game runs. After a clean exit it rescans both cards and restores the same tab, search and title. If the file is gone it opens the **All** tab. Failed launches and external termination return control to BananaOS.

Only visible games are opened for artwork. Peel uses the embedded SMDH icon, then a same-name PNG next to the game (for example `Demo.png` for `Demo.3dsx`, up to 2048 × 2048), then a pixel landscape. Up to 24 icons are cached while browsing. Recent launches and favorites are saved in `peel/library.conf` by card and relative path. Recent entries track launch requests, including games that fail to start. No sample games from the design preview are installed.

## Settings

In **X → System**, press **Select** or tap **Credits** to see the developers, upstream projects, license information and source location. Press **B** to return.

Press **X → L → L** in the library. Select **System → Theme** and choose Light or Dark with Left/Right. Dark is the default. X on the theme row restores Dark. The library changes immediately and the pause menu follows on launch. This preference applies to all games. Game images and artwork keep their original colors.

Press **X** in the game list, then **R** twice to open **System → Interface language**. Choose System Default, English, 한국어, 简体中文 or 繁體中文. The library switches immediately. The pause menu uses the same choice the next time a game starts. Press X on the language row to follow BananaOS again. This setting is app-wide and stored only in `peel/settings.conf`. The separate **3DS language** row controls supported games.

In the game list press **X** for the defaults. Press **Y** there to edit only the highlighted game. Use L/R or tap a tab to switch between General, Graphics, Controls, System and Manage. Use Up/Down to select a row and Left/Right or A to change it. Each change is saved immediately. Press X on a row to reset it, or B to return to the list.

- **Internal resolution** changes 3D rendering from 0.75× to 2× in 0.25× steps. The bundled core starts at 1×. **Top screen fit** changes only how the image fills the panel.
- **Upscaling** applies SGSR to the rendered image. **FPS counter** offers Off, On, FPS + °C and Detailed. Vulkan uses the top margin when a display plane is available. Auto frame skip is independent.
- **Graphics** includes SGSR sharpness, texture sampling, 30 FPS pacing, shader compilation, accurate multiplication and the shared driver cache limit.
- **System** includes console language, region, model, emulated CPU clock and Reclaim menu memory. **Controls** includes right stick mode, dead zone, microphone noise and the fast-forward limit (2× by default).
- **Controls → Fast-forward audio** defaults to **Game speed**. To try normal-speed playback for one title, select **Normal speed** in that game’s settings and restart the game. Dialogue can lag or skip. To revert, choose **Game speed** and restart.
- The defaults turn accurate multiplication and mods off, set the Mesa shader cache limit to 2 GB, keep automatic frame skipping on and render pacing on Auto. Skipping can improve emulation speed at the cost of fewer distinct images. Frame generation stays off. Existing overrides take priority.
- Most game settings take effect on launch. The overlay, screen fit and fast-forward limit also work immediately from the pause menu. Press F to pause, F + L3 to cycle screen fit, F + Y to toggle the overlay or F + R2 to toggle fast-forward.

Open **Advanced** with **X → Graphics → Advanced** in the library or **F → X** during play. The first six graphics rows share `peel-gles.cfg` in the active save directory. Half-scale targets default to Off in 0.1.7. Luigi's Mansion 2, recognized by its product code, is the one game that starts with them on (PEEL_GAME_HALF). Older five-field settings keep their values and start with this option off. The bottom scale follows internal resolution or uses 0.75×, 1×, 1.25×, 1.5× or 2×. Mod choices use the title ID and the same `.active` file as the pause menu. In the library, X resets a row. During play, press Select to see the same help on the top screen. On Half-scale targets or GPU geometry shaders press Y to switch to a game override, then X to reset it. During play the row is per game and Y restores inheritance. See the [user guide](../docs/guide.md#graphics-and-mod-profiles) for the folder structure.

On RG DS Plus with BananaOS 0.7.0, 0.8.0 or 0.8.1 (0.8.0 support starts in Peel 0.2.6), the launcher requests a one-time trim of the stock home menu's unused memory. It briefly suspends that process. If the home menu stalls, disable **System → Reclaim menu memory**, set `peel_menu_trim = off` in the settings file or set `PEEL_MENU_TRIM=0` for the launcher. Memory savings depend on the menu's workload. Test home menu recovery after exiting the app.

The library and pause menu synthesize five 48 kHz cues for navigation, selection, back, save and unavailable actions. BananaOS `sounds = off` silences them. The ALSA stream closes before gameplay.

Other defaults are stored in `peel/settings.conf`, outside the app installation. Per-game overrides in `peel/games/` are keyed by SD slot and relative file path. Renaming a file or changing slots gives it a new profile. An asterisk marks an override. Resetting a game row restores inheritance from the defaults. Resetting a global row removes the override and lets the original system or runtime setting apply. The app never edits BananaOS settings.

## Build from pinned inputs

From the repository root on Ubuntu 24.04, run `bash tools/setup-ubuntu.sh` once and then

```sh
bash build.sh /path/to/new-output
```

The [build guide](../docs/build.md) lists the options and outputs. The command downloads the [v0.2.10 source archive](https://github.com/ievy3/Peel-3DS/releases/download/v0.2.10/Peel-3DS-v0.2.10-source.tar.gz), replaces its standalone and cheats directories with this checkout, and runs [test-device/build.sh](build.sh) on it. No installation ZIP is needed. The font, artwork, input test and license notices come from the [asset list](assets/README.md), which pins every SHA-256. The game frontend is in [front](front/README.md). The archive contains the patched core, vendored dependencies, Zest, standalone library, selected BananaLinux files and packaging scripts. The [source guide](../THIRD_PARTY.md) links the Mesa source chain. See the [Mesa guide](mesa/README.md) for the driver, [r35net](r35net/BUILD.md) for the core changes and pinned binaries and [r29](r29/README.md) for Mesa source patches. Both core variants are rebuilt from source.

To build from an extracted source tree by hand, put test-device there as `standalone` and cheats next to it, and run

```sh
PEEL_PGO=1 bash standalone/build.sh /path/to/extracted-source ../Peel-3DS-local.zip
```

The script builds the binaries, runs the launcher checks and writes a new ZIP. The package must have exactly the files in [package-files.txt](package-files.txt). Choose an unused output path. From the extracted tree, use `python3 r22/build.py --check-only` to verify sources. The historical renderer tests are described in `r22/README.md`. To check the menu and sound synthesis on Linux with host ALSA development headers, run

```sh
g++ -std=c++17 -Istandalone r22/menu-test.cpp -l:libasound.so.2 -pthread -o menu-test
./menu-test "$(mktemp -d)/new"
```

## Verify the handoff

An optional integration test uses a **disposable stock QEMU fixture** with files named `Image`, `card.img` and `ssh-key`. The fixture needs a configured 0.7.0 data partition with no games, root SSH access using that key and two virtual outputs. The test uses snapshot mode, installs the ZIP inside the VM, runs the stock Store launcher and drives the picker through virtual key presses. It writes screen captures and logs to a temporary directory.

```sh
bash standalone/smoke-vm.sh /path/to/qemu-stock ../Peel-3DS-local.zip
```

A simulated normal game exit tests return to the picker and checks the active r35net environment. The test restores the real runtime and ends at the expected graphics initialization failure on virtio-gpu. Confirm rendering, audio, controls, saves and long sessions on real RG DS Plus hardware before release.
