# Peel 3DS — Encrypted CIA Fork

This repository is a fork of [ievy3/Peel-3DS](https://github.com/ievy3/Peel-3DS), based on Peel 3DS v0.3.1. It adds support for installing encrypted `.cia` packages using keys supplied at runtime.

## What changed in this fork

- **Encrypted CIA installation** — decodes title-key-encrypted and NCCH-encrypted `.cia` content during installation.
- **No bundled keys** — `ENABLE_BUILTIN_KEYBLOB=OFF`. The repository and package contain no keys, key blobs, `keys.txt`, or `seeddb.bin`.
- **Runtime-only keys** — Peel reads your own Azahar-format keys from `<save>/Azahar/sysdata/keys.txt` (for example `/data/peel/save/Azahar/sysdata/keys.txt`) and an optional `seeddb.bin` from the same folder.
- **Clear install gating** — missing required keys reject before anything is written:
  - Status `5` (`PEEL_ENCRYPTED_TITLE_KEY` / `encrypted_tmd`): title-key-encrypted content.
  - Status `6` (`PEEL_ENCRYPTED_NCCH` / `encrypted_ncch`): NCCH-encrypted content.
- **Both renderers updated** — the OpenGL and Vulkan core trees include the decryption changes.
- **Installer safety preserved** — TMD/content hash checks, the matching DLC-ticket requirement, interrupted-install recovery, rollback and free-space checks remain in place.
- **UI and documentation updated** — library review shows missing-key guidance and allows encrypted packages once usable keys are supplied.
- **Tests updated** — fixtures use deterministic synthetic keys generated only in temporary test directories.

### Required runtime keys

Use Azahar's `keys.txt` format with an `:AES` section (`slot0xXXKeyX/Y/N`, `common0`–`common5`, `generatorConstant`).

- **Title-key encrypted content (status 5):** `slot0x3DKeyX`, the ticket's `common0`–`common5` entry, and `generatorConstant`.
- **NCCH-encrypted content (status 6):** `generatorConstant`, `slot0x2CKeyX` for the primary key, and the secondary slot key: `slot0x2CKeyX` (slot 0), `slot0x25KeyX` (slot 1), `slot0x18KeyX` (slot 10), or `slot0x1BKeyX` (slot 11).
- **Seed-encrypted NCCH:** the matching seed in `<save>/Azahar/sysdata/seeddb.bin`.
- **Fixed-key NCCH:** no user keys required.

Keys are read only when inspecting or installing. Peel never writes key files and never copies keys into installed titles. Personalized (console-specific) tickets are not supported.

## Installation

1. Download `Peel-3DS-v0.3.1-encrypted-cia-local.zip` from this repository's Releases page. This is a local build (`v0.3.1+local`), not an official upstream release.
2. Power off the handheld, remove the first SD card and back up any `peel/` and `3ds-dev/` folders.
3. Extract the ZIP to the root of the first card's data partition, merging `store/` with the existing folder. Check for `store/tiles/Peel 3DS.sh`.
4. Put your own decrypted games, homebrew, or `.cia` packages in `roms/3ds/` on either card.
5. Reinsert the card, power on, and open **Apps → Peel**. After the first launch and a launcher refresh, **Apps → Peel 3DS** becomes **Apps → Peel**; custom names are preserved.

**ZIP SHA-256:** `0826dba2b1c229a7e60ff4e55e25689d23e88c456ecea10818ff8f0225f7f413`

The ZIP contains no games or keys. Encrypted `.cia` packages need your own keys as described above; without them, review and installation stay blocked.

## Quick controls

| Where | Buttons | Action |
| --- | --- | --- |
| Library | **SELECT** / **X** | Search / Open settings |
| Library | **F → SELECT** / **START** | Auto scale / Preview available manual states |
| In game | **F** | Pause and open the menu |
| In game | **F + R1** / **F + L1** | Overwrite the selected save slot / Load it |
| In game | **F + L3** / **F + Y** | Cycle screen fit / Toggle FPS |
| In game | **F + START** | Quit to the library |

## Credits and licenses

Peel was created by Noctil Patchworks (@ievy3) as a standalone, dual-screen Nintendo 3DS emulator with a core and graphics driver tuned for the RG DS Plus. Peel is independent of Nintendo. Nintendo 3DS is a trademark of Nintendo.

Peel's own code is licensed under the GNU GPL version 3 or later; see `LICENSE`. Third-party components keep their own terms; see `THIRD_PARTY.md` and `test-device/vendor/THIRD-PARTY-NOTICES.txt`.
