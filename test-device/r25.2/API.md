# Peel core interface: titles, metrics, exit reason (r25)

Header [peel_api.h](../include/peel_api.h) (C, also in the core at `src/citra_libretro/`). All functions are exported by `azahar_libretro.so`; find them with `dlsym`. They never throw. `peel-cia` is the command line over the title functions; deliver it as `runtime/peel-cia`, beside the core.

**Struct rule.** Set `size = sizeof(struct)` first. The core fills at most that much and writes the filled size back into `size`. New fields are only ever added at the end.

## 1. Command line: `peel-cia`

| Command | stdout | Notes |
|---|---|---|
| `install <path>` | `progress N` per changed percent, flushed | 100 only after the commit; rc 0 only after the commit |
| `inspect <path> [lang]` | one JSON line | rc = the status `install` would fail with before copying |
| `list [lang]` | one JSON line per title, ordered by title ID | |
| `path <title id>` | the file to launch | applications and demos only |
| `remove <title id>` | nothing | |
| `recover` | nothing | finish or undo interrupted work |

- `<title id>` = 16 hex digits. `lang` = SMDH slot, default 1: 0 Japanese, 1 English, 2 French, 3 German, 4 Italian, 5 Spanish, 6 zh-Hans, 7 Korean, 8 Dutch, 9 Portuguese, 10 Russian, 11 zh-Hant. Falls back to English, Japanese, then any.
- Exit code = status number below; 64 wrong usage, 65 core missing or too old. The last stderr line is always `reason <word>` (other stderr lines may come before it; with SIGKILL there is none).
- SIGINT and SIGTERM cancel an install (rc 10). Before the commit nothing has changed; from the commit on they are ignored and the install ends with 0.
- Environment: `PEEL_SAVE` = save directory (default: `/data/3ds-dev/save` if it exists, else `/data/peel/save`, the rule of manage.py). `PEEL_CORE` = other core file. Runtime decryption keys are read from `<PEEL_SAVE>/Azahar/sysdata/keys.txt`, with optional `<PEEL_SAVE>/Azahar/sysdata/seeddb.bin`; no keys are bundled.

`manage.py` works unchanged: it reads `progress N` and needs rc 0.

`inspect` line (fields after `reason` only if the TMD could be read):

```json
{"status":0,"reason":"ok","title_id":"000400000abcde00","kind":"game","version":16,"contents":2,"present":2,"bytes":1589248,"needed":35184640,"free":1000,"ticket":true,"region":2147483647,"installed":null,"product":"CTR-P-TEST","name":"..."}
```

`kind`: `game demo update dlc unsupported`. `installed`: version number or null. `needed`: what must be free, per-file clusters and a 32 MiB reserve included (use this, not the content size: each small DLC file takes a whole cluster, 128 KiB on the card). `ticket:false` means no usable ticket. The installer rejects DLC without a parseable ticket matching the title ID. It does not authenticate signatures or verify ownership. While another process holds the lock, `inspect` still answers, with `installed:null`, `needed:0`, `free:0`.

`list` line: `title_id kind version bytes complete contents present region product name`, and
- game: `save` (save data exists), `update` (version or null), `dlc` (DLC contents on the card, index 0 not counted)
- demo: `save`
- update, dlc: `base` (the game is installed as a title; false = maybe only a .3ds dump has it), `name` is the game's if it is installed

Titles with `complete:false` (from another installer, or damaged) cannot be launched by `path` (15); install them again.

## 2. Status codes

| # | word | meaning |
|---|---|---|
| 0 | ok | |
| 1 | not_found | no such file, or no save directory |
| 2 | io | reading failed |
| 3 | not_cia | not a CIA, or header/TMD inconsistent |
| 4 | truncated | shorter than the header says |
| 5 | encrypted | title-key encryption (TMD flag) without a usable title key |
| 6 | encrypted_ncch | NCCH encryption without the required key(s) or seed |
| 7 | unsupported | system, TWL, download play, NAND title, contents that are no NCCH, unknown NCCH version/key slot, malformed bounds, DLC with gaps in its index |
| 8 | no_space | |
| 9 | busy | a game runs, or another `peel-cia` |
| 10 | cancelled | |
| 11 | hash_mismatch | see below |
| 12 | write | write, sync or rename failed |
| 13 | not_installed | |
| 14 | internal | |
| 15 | incomplete | required contents are neither in the file nor installed |
| 16 | bad_argument | also: no session open |

**5 and 6** are decided before anything is written. Encrypted content is decoded only with keys the user supplies at runtime; Peel bundles no keys and copies none. `<save>/Azahar/sysdata/keys.txt` uses Azahar's `keys.txt` format with an `:AES` section. Title-key encryption needs `slot0x3DKeyX`, the ticket's `commonN`, and `generatorConstant`. NCCH encryption needs `generatorConstant`, `slot0x2CKeyX` for the primary key and the secondary slot's key (`slot0x2CKeyX`, `slot0x25KeyX`, `slot0x18KeyX` or `slot0x1BKeyX`); seed-encrypted NCCH also needs `seeddb.bin` in the same `Azahar/sysdata` directory. Fixed-key NCCH needs no user keys. If a required key is absent or unusable, title-key/TMD encryption returns 5 and NCCH encryption returns 6 before anything is written. With the right keys, install decrypts contents in memory while staging, verifies the TMD SHA-256 over the title-key-decrypted bytes, and writes decrypted NCCH files (`no_crypto` set) like an unencrypted install. The original CIA and user keys stay untouched; a wrong TMD hash still returns 11.

**11** Content does not match the SHA-256 recorded in the TMD. Installation stops. The ABI requires flags = 0. Inspection alone cannot detect this error.

## 3. C functions for titles

Use them in a process of their own, never in the one that runs a game. One session per process; calls are serialized; a callback must not call back into these functions.

- `int peel_titles_open_v1(const char* save_dir)` `save_dir` = PEEL_SAVE, must exist. Creates `Azahar/sdmc/`, takes `Azahar/peel-titles.lock` (flock), recovers. 0, 1, 9, 12.
- `void peel_titles_close_v1(void)`
- `int peel_cia_inspect_v1(const char* path, struct peel_cia_info* out)` set `size` and `language`. Writes nothing on the card. Works without a session (no free space or installed version then).
- `int peel_cia_install_v1(const char* path, int flags, int (*progress)(void*, uint64_t done, uint64_t total), void* ctx)` non-zero from `progress` cancels; it is called every 256 KiB; `done == total` comes once, after the commit.
- `int peel_titles_list_v1(int (*item)(void*, const struct peel_title*), void* ctx, int smdh_language)`
- `int peel_title_path_v1(uint64_t title_id, char* out, size_t size)`
- `int peel_title_remove_v1(uint64_t title_id)`

Sizes (aarch64): `peel_cia_info` 352, `peel_title` 344, `peel_metrics` 168, `peel_exit` 504.

### What happens on the card

1. Everything is copied to `sdmc/peel-stage/<tid>/content`, hashed on the way, each file synced, TMD last, directories synced. For encrypted packages, contents are decoded in memory while staging and the staged files are the decrypted NCCH contents; no key files are copied.
2. `content` is renamed to `content.peel-old`, the stage to `content`, the directory synced. This is the commit.
3. Contents the file lacks but the TMD lists (partial DLC, a missing manual) are moved over from the old version if their hash fits the new TMD. The ticket is put into `nand/dbs/ticket.db`. The old version is deleted.

The old version stays until 2, so both need room for a moment. `recover` (and every other command, each opens a session) deletes a stage, rolls a half-done 2 back, and finishes 3. No symlinks or hard links. All names are lower-case hex, so a case-insensitive card is fine.

Removing renames to `content.peel-del` first; then the ticket and the files go. `data/` (saves) is never touched by anything here.

## 4. Hazards for the app

- **Run `peel-cia recover` before launching** if an install or removal may have been interrupted (or simply before each launch): between the two renames the title has no `content/`.
- **Old save states.** The state key does not know the installed update or DLC. After an update or DLC is installed, replaced or removed, states made before are unsafe: warn, or keep the states apart. An application version with other content IDs also changes the launch path and with it the state slot.
- **Shared saves.** An installed title and a .3ds/.cci dump with the same title ID use the same `data/` directory. Removing the title leaves the saves.
- **Updates and DLC apply to dumps too** (`base:false` does not mean useless). Removing a game leaves its update and DLC: they are titles of their own, remove them one by one.
- **Use `path` unchanged.** The core recognises a title by the exact prefix it builds from `PEEL_SAVE`. Give the game process the same `PEEL_SAVE` string as `peel-cia`; a resolved or differently spelled path makes it a game card.
- **Busy.** The core holds the lock shared from `retro_load_game` until its process ends. If an install runs at that moment the game still starts (with a warning in the log): do not launch while installing.
- **A wrong result after the commit.** If the card fails exactly during step 3, install can return 12 although the new version is in place; `recover` then finishes or restores. If a ticket cannot be written the install counts as done and the ticket is tried again at the next open. Likewise a removal whose ticket cannot be deleted counts as done (0), and `content.peel-del` stays until a later open has deleted it.
- **Downgrades** are not refused; compare `installed` with `version`.
- Stray `*.tmd` names that are not hex (for example `._00000000.tmd` from a Mac) are ignored here, but the core's own scan throws on them.
- Power loss: exFAT has no journal. Every step is synced in order, but a card may still lie about a flush.

## 5. Limits

Memory: 31 MB resident during an install, 3.4 MB of it anonymous (aarch64 VM; the rest is mapped core code). On the RG DS Plus a 3.7 GB game took 214 s (about 17 MB/s) with 21 MB resident. CIA certificate and ticket up to 1 MiB each, TMD 4 MiB, meta 16 MiB; 1-65535 contents; every content at least 0x200 bytes. `.zcia` and bundles are not supported (3). New 3DS titles are not told apart. `path` checks that the content says it is executable, not that the game works.

## 6. `int peel_metrics_v1(struct peel_metrics* out)`

Call between `retro_run` calls, about once a second (it reads `/proc/meminfo` and `/proc/self/statm`; the counters themselves cost nothing extra). All are totals since the core was loaded and only grow, also over a save state load or a new renderer; take differences. `programs_live`, `async_mode` and the memory fields are current values. No environment variable is needed; `PEEL_GL_METRICS` only adds the old text lines.

- Speed = Δ`system_frames` / (Δ`host_us` / 1e6 × 59.83). Game fps = Δ`game_frames` / Δseconds.
- `shader_*` and `programs_made` count with `AZAHAR_GL_ASYNC_SHADERS` 2 or 3 only. `shader_worst_us` is the longest since start, it does not reset.
- `bottom_reused / bottom_checks` = share of presentations that kept the lower screen.

| offset | type | field |
|---|---|---|
| 0, 4 | u32 | size, version (1) |
| 8-136 | u64 ×17 | host_us, system_frames, game_frames, shader_waits, shader_blocked_us, shader_worst_us, shader_waits_over_16ms, shader_skipped_draws, shader_general_draws, shader_general_waits, shader_shared_draws, shader_ahead_queued, programs_made, programs_evicted, bottom_checks, bottom_reused, renderers |
| 144-164 | u32 ×6 | programs_live, async_mode, mem_available_kb, swap_free_kb, rss_kb, reserved |

## 7. `int peel_exit_reason_v1(struct peel_exit* out)` and the record file

Set `PEEL_EXIT_RECORD=<file>` (a tmpfs such as `/run/peel-exit` is best) for the game process. `retro_init` writes 4096 zero bytes and maps them; from then on only stores are made, so the record is there however the process ends (not after a power cut). Unset = no file, the function still works. No signal handler is installed. Read the file before the next start: `retro_init` clears it.

| offset | type | field |
|---|---|---|
| 0, 4, 8, 12 | u32 | size (504), version (1), magic `PELX` (0x584c4550), pid |
| 16 | u32 | phase: 1 init, 2 loading, 3 running, 4 unloaded, 5 deinit = orderly end |
| 20 | u32 | category, the gravest seen: 0 none, 1 warning, 2 load failed, 3 game asked for power-off, 4 guest CPU exception, 5 core fatal, 6 ASSERT |
| 24 | i32 | core_status (`Core::System::ResultStatus`, 0-18; 5 encrypted, 14 guest exception, 16 power-off, 17 shader cache, 18 unknown/ErrF) |
| 28 | u32 | event_count: failed RunLoop calls |
| 32, 40, 48 | u64 | title_id, start_time, event_time (Unix seconds) |
| 56, 60 | u32 | line (ASSERT), reserved |
| 64, 160, 256 | char[96], [96], [248] | file, function (empty for ASSERT: use file and line), detail |

Python: `struct.unpack_from("<6IiI3QII96s96s248s", data)`.

Put it together with the exit code of the process:

| rc | record | reason |
|---|---|---|
| 0 | phase 5 | user quit, or the memory guard's SIGTERM (only guard.log tells; not recorded here) |
| 133 | category 6 | ASSERT, file:line in the record |
| 139, 134 | phase < 5 | crash, uncaught exception |
| 137 | phase < 5 | SIGKILL, most likely out of memory |
| 142 | phase 4 or less | the cleanup hung |
| other | category 2 | the game could not be loaded, see core_status |

Categories 1, 3, 4 and 5 do not end the process today: `retro_run` behaves as before and goes on. They say what had happened by the time it ended.

## 8. Source

The functions are part of `peel-core-r25.patch` and `distribution.patch`, and of the dynamic core as well. `peel-cia` uses `azahar_libretro.so`. The CMake file changes by one word (`cryptopp` for the include path; the library was linked already).
