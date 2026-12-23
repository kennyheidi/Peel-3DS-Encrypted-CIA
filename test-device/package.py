#!/usr/bin/env python3
"""Package an ARM64 build with the pinned r35net cores, Mesa and assets."""
import argparse
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import zipfile

# SHA-256 of all entries in assets/assets.lock.
ASSETS_SHA256 = "6a2c4f69effaefe9f087481840296a85f426be10b7dd9a1c42fe0fac3a98f1cc"
RELEASE = "v0.3.1"
APP = "store/apps/peel3ds/"
RUNTIME = APP + "runtime/"
HERE = Path(__file__).resolve().parent
# Arm's GPU driver for the Vulkan core. Its kernel module only fits this BananaOS kernel.
DRIVER_KERNEL = "7.2.7-banana"
DRIVER = "vulkan/g29p1-" + DRIVER_KERNEL + "/"
CHEAT_DB_SHA256 = "c166cc96d91b8c0027d55a748a26eadb24dbbfadd88565fe37ec66818ef7700a"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def cheat_db(here=HERE):
    """Pin the built-in cheat DB and refuse to ship it without its source and generator (GPLv3 section 6)."""
    data = (here / "vendor/cheats.db").read_bytes()
    if sha(data) != CHEAT_DB_SHA256:
        raise SystemExit("Wrong cheat DB")
    # The repository root, or the source tarball root around standalone/.
    root = here.parent
    tool = root / "cheats/tools/cheatdb.py"
    if not tool.is_file() or not (root / "cheats/upstream/SHA256SUMS").is_file():
        raise SystemExit("The source tree must include cheats/ with the cheat DB generator")
    check = subprocess.run([sys.executable, "-B", str(tool), "check", "-q",
                            "--device-db", str(here / "vendor/cheats.db"),
                            "--shipped-license", str(here / "vendor/Sharkive-GPL-3.0.txt"),
                            "--notices", str(here / "vendor/THIRD-PARTY-NOTICES.txt")] +
                           (["--notices", str(root / "THIRD_PARTY.md")] if (root / "THIRD_PARTY.md").is_file() else []),
                           cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if check.returncode:
        raise SystemExit("Cheat DB check failed:\n" + check.stdout[-4000:])
    magic, schema, _, titles, cheats, version = struct.unpack_from("<8sHHII16s", data)
    return {"schema": schema, "version": version.rstrip(b"\0").decode("ascii"),
            "sha256": sha(data), "titles": titles, "cheats": cheats}


def release_keys(updater):
    """Read the trusted public keys from the updater being shipped, without running it."""
    for node in ast.parse(updater).body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", "") for t in node.targets] == ["KEYS"]:
            keys = ast.literal_eval(node.value)
            if (isinstance(keys, tuple) and len(keys) >= 2 and len(set(keys)) == len(keys)
                    and all(isinstance(k, str) and re.fullmatch(r"[0-9a-f]{64}", k) for k in keys)):
                return keys
    raise SystemExit("A release needs the current and the spare public key in update.py (docs/release-signing.md)")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def app_assets():
    """Return the font, artwork, input test and notices, checked against assets.lock."""
    try:
        return load_module("peel_asset_bundle", HERE / "assets/bundle.py").load(ASSETS_SHA256)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Wrong assets: {exc}")


def check_names(names, driver=True):
    """The package has exactly the files in package-files.txt, without the GPU driver if it has none."""
    expected = set((HERE / "package-files.txt").read_text(encoding="utf-8").splitlines())
    if not driver:
        expected = {name for name in expected if not name.startswith(RUNTIME + "vulkan/")}
    if set(names) != expected:
        raise SystemExit(f"The package differs from package-files.txt: missing {sorted(expected - set(names))}, "
                         f"unexpected {sorted(set(names) - expected)}")


def mesa_driver(folder, rebuilt):
    """Check a driver built by mesa/build.sh. Return its files and its build record."""
    driver = load_module("peel_mesa_driver", HERE / "mesa/driver.py")
    try:
        info = driver.verify(folder)
        files = driver.read(folder)
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"Wrong Mesa driver: {exc}. Build it with mesa/build.sh")
    if not rebuilt:
        # A release ships exactly the reviewed files. Local toolchains can change the bytes.
        pins = {n: h for h, n in (line.split() for line in (HERE / "mesa/SHA256SUMS").read_text().splitlines())}
        if {name: sha(data) for name, data in files.items()} != pins:
            raise SystemExit("The Mesa driver differs from mesa/SHA256SUMS")
    return files, info


def gpu_driver(src, here=HERE):
    """The pinned driver: binaries from the build folder, licences and source notes from this tree."""
    pins = {name: digest for digest, name in (line.split() for line in (here / "vulkan/driver/SHA256SUMS").read_text().splitlines())}
    if set(pins) != {"mali_kbase.ko", "lib/libmali.so.1", "lib/libvulkan.so.1", "lib/mali.json", "licenses/Mali-EULA.txt",
                     "licenses/GPL-2.0.txt", "licenses/Vulkan-Loader-LICENSE.txt", "licenses/SOURCES.txt"}:
        raise SystemExit("Incomplete GPU driver manifest")
    files = {}
    for name, digest in pins.items():
        binary = name.endswith((".ko", ".so.1"))
        data = ((src / "build/vulkan-driver") if binary else (here / "vulkan/driver")).joinpath(name).read_bytes()
        if sha(data) != digest:
            raise SystemExit("Wrong GPU driver input: " + name)
        files[name] = data
    if b"vermagic=" + DRIVER_KERNEL.encode() + b" " not in files["mali_kbase.ko"] or b"license=GPL\0" not in files["mali_kbase.ko"]:
        raise SystemExit("The GPU kernel module is for another kernel")
    return files


def present(entries, src):
    """Entries of a manifest list, without the files of this checkout that are no longer there.

    The base manifest names every patch since the first release. Older entries describe how the
    archive's own sources came about and stay. A standalone/ entry names a file of this checkout,
    so it is kept only while that file exists."""
    return [entry for entry in entries
            if not entry.startswith("standalone/") or (src / entry.split()[0]).exists()]


def set_core_layout(manifest, files):
    # v0.2.10 and v0.2.11 validate this path and digest before installing the new updater.
    marker = b"retired\n"
    files[RUNTIME + "azahar_dynamic_libretro.so"] = marker
    manifest["dynamic_core"] = {"retired": True, "sha256": sha(marker)}
    manifest["core_layout"] = "per-renderer"
    manifest["launcher_environment"].pop("PEEL_DYNAMIC_CORE", None)


def package(src, dest, rebuilt=False):
    files = {APP + name: data for name, data in app_assets().items()}
    manifest = json.loads((src / "peel-runtime.json").read_text(encoding="utf-8"))
    legacy = (manifest["version"] in ("r24u", "r25.2", "r25.3") and
              manifest["release"] in ("v0.1.4", "v0.1.5-dev", "v0.1.5", "v0.1.6", "v0.1.7"))
    recent = (manifest["version"], manifest["release"]) in {
        ("r27", "v0.1.8"), ("r28", "v0.1.9"), ("r28", "v0.1.10"), ("r29", "v0.2.0"), ("r29", "v0.2.1"), ("r29", "v0.2.2"),
        ("r29", "v0.2.3"), ("r30", "v0.2.4-dev"), ("r30", "v0.2.4"),
        ("r31", "v0.2.4-dev"), ("r31", "v0.2.4"), ("r31", "v0.2.5"), ("r31", "v0.2.6"), ("r34", "v0.2.7"),
        ("r35net.1-43.1", "v0.2.8"), ("r35net.1-49", "v0.2.9"),
        ("r35net.1-0210", "v0.2.10"),
        ("r35net.1-0211", "v0.2.11"),
        ("r35net.1-0300", "v0.3.0"),
        ("r35net.1-0301", "v0.3.1-dev"), ("r35net.1-0301", "v0.3.1"),
    }
    if manifest["builtin_keyblob"] is not False or not (legacy or recent):
        raise SystemExit("Invalid base manifest or key blob configuration")
    if dest.name.startswith("Peel-3DS-v") and dest.name != f"Peel-3DS-{RELEASE}-BananaOS-aarch64.zip":
        raise SystemExit("Output name must match the package release")
    if rebuilt and dest.name.startswith("Peel-3DS-v"):
        # A "+local" manifest under a release name is rejected by the updater.
        raise SystemExit("Locally rebuilt packages must not use a release file name")
    manifest.update(version="r35net.1-0301", release=RELEASE, core_build_date="2026-12-23",
                    core_note="r35net.1 OpenGL ES and Vulkan cores with JIT memory reclamation, stale texture binding cleanup, Download Play child lookup and buffer reuse, the 0.2.10 stability fixes (bounded waits, stall log, safer save writes and input checks), serial GPU geometry shader programs kept on the CPU, the console MAC in rooms with an optional local wireless log, background compilation of GPU geometry shader programs, selective texture copies and a conservative fallback for compressed textures, room state-load protection, local wireless, image camera, amiibo, GPU geometry shaders, shared fonts, 3GX, the disabled shadow texture fix, video clock control during fast-forward and optional normal-speed audio.")
    manifest["core_patches"] = present(manifest["core_patches"], src)
    manifest["frontend_patches"] = present(manifest["frontend_patches"], src)
    manifest["frontend_source"] = "standalone/front"
    series = (HERE / "patches/core/series").read_text(encoding="utf-8").split()
    gl_series = (HERE / "patches/core/opengl/series").read_text(encoding="utf-8").split()
    for name in [*series, "dynamic/dynamic-scaling.patch", *("opengl/" + name for name in gl_series)]:
        patch = "standalone/patches/core/" + name
        if patch not in manifest["core_patches"]:
            manifest["core_patches"].append(patch)
    manifest["core_note"] += " Both cores include fixed and automatic scaling, the per-game shared font patch and LCD filters."
    manifest["core_note"] += " OpenGL includes save and RomFS fixes, shader scheduling, optional shader lookahead in skip mode, bounded presentation waits and optional 4:3 Vert+."
    manifest["shared_font"] = {"per_game": True, "default": "system", "bundled_user_font": False}
    manifest["vulkan_core"] = {"default": False, "base": "r35net.1-0211", "patches": ["standalone/vulkan/core-0300-vulkan.patch",
                                           "standalone/vulkan/auto-scale.patch"],
                               "auto_scale": ["bottom", "dual"],
                               "driver": "Included for one BananaOS kernel. The driver of an installed EasyPSP is used when only that one matches.",
                               "fallback": "opengl"}
    manifest["bundled_http_credentials"] = False
    manifest["distribution_changes"] = "No ClCertA fallback. Mandatory CIA content hashes. DLC requires a matching ticket. No bundled keys; encrypted CIA needs the user's runtime keys."
    set_core_layout(manifest, files)
    manifest["auto_scale"] = {"maximum": "peel_resolution", "minimum": 0.75, "step": 0.25,
                              "top_minimum_default": 1.0, "opengl_bottom_minimum_default": 0.75}
    manifest["library_ui"] = {"install_tab": True, "management_cards": True,
                              "live_stick_preview": True, "gateway_entry": True,
                              "shared_menu_icons": True, "guided_performance_advice": True, "title_shader_cache": True, "launch_recovery": True}
    manifest["software_keyboard"] = {"applet":"SWKBD", "touch":True, "dpad":True, "layouts":["latin","hangul","symbols","accents","numeric","pinyin-hans","pinyin-hant","kana"], "pinyin":"PY01", "language_picker":True, "remember_language":True}
    manifest["gpu_geometry_shaders"] = {"default":True, "global":True, "per_game":True, "restart_required":True}
    manifest["r2_tilt"] = {"default":False, "per_game":True, "max_degrees":90, "live_toggle":True}
    manifest["button_mapping"] = {"global":True, "per_game":True, "swap_stick_dpad":True,
                                  "copy_from_game":True, "fixed_menu_shortcuts":True}
    manifest["library_ui"].update(rename_games=True, quick_guide_pages=3, menu_transitions=True)
    manifest["library_ui"].update(slot_gallery=True, override_summary=True, mapping_conflict_preview=True)
    manifest["library_ui"].update(backup_history=True, card_transfer=True, last_working_settings=True,
                                  game_stats=True, automatic_backups={"default": False, "keep": 3})
    manifest["plugins_3gx"] = {"default": False, "per_game": True, "automatic_search": False, "status_api": 1}
    manifest["performance_learning"] = {"record_bytes":128,"max_combinations_per_game":32,
                                        "max_bytes":9998336,"min_seconds":60,"auto_apply":False}
    manifest["opendsp"] = {"version":"1.3.1", "install":"optional"}
    manifest["cia"] = {"helper":"peel-cia", "encrypted":True, "verify_content_hashes":True, "dlc_requires_matching_ticket":True}
    manifest["save_states"]["undo_before_manual_load"] = True
    manifest["local_wireless"] = {"automatic_join": False, "disable_on_restart": True,
                                  "frontend_load_guard": True, "port": 24872}
    manifest["save_states"]["slots_per_rom"] = 5
    manifest["save_states"]["emergency_checkpoint"] = "best effort, per game and scale mode, manual restore"
    manifest["save_states"]["restore_scale_mode"] = "library loads, one session when recorded"
    manifest["save_states"]["quick_resume"] = "per game, opt-in, separate by scale mode"
    manifest["frontend_pause_menu"]["options"] = (
        "L/R for settings, X for advanced renderer settings. Save and load use Left/Right "
        "for slots and two A presses. F + R1 overwrites, F + L1 loads. START previews saved states."
    )
    manifest["menu_settings"].update({
        "peel_gpu_gs": ["on","off"],
        "peel_renderer": ["opengl","vulkan"],
        "peel_screen_filter": ["off","soft","classic","rgb"],
        "peel_filter_strength": ["25","50","75","100"],
        "peel_filter_screen": ["both","top","bottom"],
        "peel_color_correction": ["off","on"],
        "peel_shader_lookahead": ["off","on"],
        "peel_vert_plus": ["off","auto","on"],
        "peel_right_stick": ["c_stick_and_touchscreen","touchscreen_pointer","c_stick","off"],
        "peel_deadzone": [str(n) for n in range(0,36,5)],
        "peel_menu_volume": [str(n) for n in range(0,101,5)],
        "peel_menu_animations": ["on","off"],
        "peel_library_order": ["name","recent","time"],
        "peel_fps": ["off", "on", "temp", "detail"],
        "peel_screen_fit": ["aspect", "stretch", "crop", "half", "16:10"],
        "peel_quick_resume": ["off", "on", "auto"],
        "peel_ff_audio": ["game", "normal"],
        "peel_ff_limit": ["1.5", "2", "3", "4", "unlimited"],
    })
    manifest["launcher_environment"].update({
        "PEEL_TEXTURE_COPY_NARROW": "Enabled by default. 0 restores the previous texture copy behavior at the next launch.",
        "PEEL_GL_GPU_GS": "Unset enables GPU geometry shaders. 0 uses the CPU. 2 compares paths for development.",
        "PEEL_RIGHT_STICK_OFF": "1 suppresses the right stick and R3 without disabling direct touch",
        "PEEL_3GX": "Absolute path of one selected per-game plugin, otherwise unset",
        "AZAHAR_GL_HALF_SCALE_TARGETS": "0 by default, 1 for half-scale targets in Graphics & mods",
        "PEEL_FPS": "1 for FPS and speed, 2 adds CPU and GPU temperatures when available, 3 adds RSS and retro_run timing",
        "PEEL_FF_AUDIO": "Unset follows fast-forward speed. normal enables experimental normal-speed audio at next launch.",
        "PEEL_VERT_PLUS": "OpenGL top screen vertical expansion (off, auto, on)",
        "PEEL_BOTTOM_MIN": "OpenGL per-game minimum in Auto (0.75, 1, 1.25 or 1.5, default 0.75)",
        "PEEL_TOP_MIN": "Per-game top minimum in dual mode (0.75, 1, 1.25 or 1.5, default 1)",
        "PEEL_DYNAMIC_SCALE": "0 fixed, 1 automatic bottom, 2 automatic on both screens",
        "PEEL_SCREEN_FILTER": "off (default), soft, classic or rgb",
        "PEEL_FILTER_STRENGTH": "25, 50 (default), 75 or 100 percent",
        "PEEL_FILTER_SCREEN": "both (default), top or bottom game screen",
        "PEEL_COLOR_CORRECTION": "off (default) or on, independent of LCD pattern",
        "PEEL_FF_LIMIT": "Maximum emulation multiplier during fast-forward (default 2)",
    })
    pins = {n:h for h,n in (line.split() for line in (HERE / "r35net/SHA256SUMS").read_text().splitlines())}
    # The historical r35net manifest also pins a retired OpenGL variant.
    pins.pop("runtime/azahar_dynamic_libretro.so", None)
    # The runtime manifest also names libgallium. mesa_driver checks the complete driver set.
    driver_name = "runtime/mesa/libgallium-26.3.1.so"
    if pins.pop(driver_name, None) is None or set(pins) != {
            "runtime/azahar_libretro.so", "runtime/azahar_vulkan_libretro.so"}:
        raise SystemExit("Incomplete r35net runtime manifest")
    for line in (src / "r24u/SHA256SUMS").read_text().splitlines():
        expected, name = line.split("  ", 1)
        if name.startswith("source/") and sha((src / "r24u" / Path(name).name).read_bytes()) != expected:
            raise SystemExit("Wrong source input: " + name)
    driver_files, driver = mesa_driver(src / "build/runtime/mesa", rebuilt)
    for name, data in driver_files.items():
        files[RUNTIME + "mesa/" + name] = data
    manifest["mesa"].update(libgallium_sha256=sha(files[APP + driver_name]), build_id=driver["build_id"],
                            source_commit=driver["source"]["commit"], source_sha256=driver["source"]["patched"])
    for patch in ("standalone/r26/mesa-pool-r26.patch", "standalone/r28/mesa-draw-link-r28.patch", "standalone/r29/mesa-cache-r29.patch"):
        if patch not in manifest["mesa"]["patches"]:
            manifest["mesa"]["patches"].append(patch)
    # The BananaOS tile was also the high-resolution logo through v0.2.8.
    # Keep both inside APP so older updaters transfer them on the first upgrade.
    tiles = ["store/tiles/media/" + kind + "/Peel 3DS.png" for kind in ("box", "label")]
    files[APP + "tile.png"] = (HERE / "tile.png").read_bytes()
    for tile in tiles:
        files[tile] = files[APP + "tile.png"]
    inputs = {
        "library": src / "build/library",
        "vendor/qrcodegen.py": src / "standalone/vendor/qrcodegen.py",
        "manage.py": src / "standalone/manage.py",
        "update.py": src / "standalone/update.py",
        "play.sh": src / "standalone/play.sh",
        "run-peel": src / "standalone/run-peel",
        "runtime/core-options.cfg": src / "standalone/runtime/core-options.cfg",
        "runtime/peel": src / "build/peel",
        "runtime/whats-new.tsv": HERE / "whats-new.tsv",
        "runtime/pinyin.bin": HERE / "vendor/pinyin.bin",
        "runtime/licenses/Unicode-License.txt": HERE / "vendor/Unicode-License.txt",
        "runtime/opendsp.cdc": HERE / "vendor/opendsp.cdc",
        "runtime/licenses/OpenDSP-LICENSE.txt": HERE / "vendor/OpenDSP-LICENSE.txt",
        "runtime/cheats.db": HERE / "vendor/cheats.db",
        "runtime/licenses/Sharkive-GPL-3.0.txt": HERE / "vendor/Sharkive-GPL-3.0.txt",
        "runtime/peel-cia": src / "build/peel-cia",
        "runtime/menutrim": src / "build/menutrim",
        "runtime/azahar_libretro.so": src / "build/bin/Release/azahar_libretro.so",
        "runtime/azahar_vulkan_libretro.so": src / "build/azahar_vulkan_libretro.so",
        "runtime/vulkan.sh": HERE / "vulkan/vulkan.sh",
        "runtime/licenses/THIRD-PARTY-NOTICES.txt": HERE / "vendor/THIRD-PARTY-NOTICES.txt",
        "runtime/licenses/Dynarmic-LICENSE.txt": src / "licenses/Dynarmic-LICENSE.txt",
        # The archive copy of this file holds the GPLv3 text. Ship the GPLv2 text its name promises.
        "runtime/licenses/Azahar-GPL-2.0.txt": HERE / "vulkan/driver/licenses/GPL-2.0.txt",
    }
    for name, path in inputs.items():
        files[APP + name] = path.read_bytes()
    if not rebuilt and not RELEASE.endswith("-dev"):
        release_keys(files[APP + "update.py"])
    files["store/tiles/Peel 3DS.sh"] = (HERE / "Peel 3DS.sh").read_bytes().replace(b"\r\n", b"\n")
    if files[RUNTIME + "whats-new.tsv"].decode("utf-8").splitlines()[:1] != [manifest["release"].removesuffix("-dev")]:
        raise SystemExit("Release notes must match this build")
    opengl = files[RUNTIME + "azahar_libretro.so"]
    vulkan = files[RUNTIME + "azahar_vulkan_libretro.so"]
    if not all(name + b"\0" in blob for blob in (vulkan, files[RUNTIME + "peel"])
               for name in (b"peel_vk_scanout_acquire_v2", b"peel_vk_scanout_submit_v2", b"peel_vk_overlay_v1",
                            b"peel_vk_failed_v1", b"peel_state_v1", b"peel_plugin_status_v1")):
        raise SystemExit("The Vulkan core and the frontend do not match")
    # A local build can leave the GPU driver out. Vulkan then needs the driver of another app.
    gpu = {} if rebuilt and not (src / "build/vulkan-driver").exists() else gpu_driver(src)
    files.update({RUNTIME + DRIVER + name: data for name, data in gpu.items()})
    if gpu:
        manifest["vulkan_driver"] = {"path": DRIVER, "kernel": DRIVER_KERNEL, "sources": "vulkan-driver/ in the source archive",
                                     "sha256": {name: sha(data) for name, data in sorted(gpu.items())}}
    if not all(b"peel_state_v1\0" in blob for blob in (opengl, vulkan, files[RUNTIME + "peel"])):
        raise SystemExit("Missing save state support")
    if not all(b"PEEL_GL_GPU_GS\0" in blob for blob in (opengl, vulkan)) or b"peel_gpu_gs" not in files[APP+"run-peel"]:
        raise SystemExit("Expected GPU geometry shader support in both cores and the launcher")
    if not all(b"PEEL_SCREEN_FILTER\0" in blob for blob in (opengl, vulkan)):
        raise SystemExit("Expected LCD filter support in both cores")
    if not all(b"PEEL_SHARED_FONT\0" in blob for blob in (opengl, vulkan)):
        raise SystemExit("Expected per-game font support in both cores")
    for blob in (opengl, vulkan):
        if b"PEEL_JIT_RECLAIM_MB\0" not in blob or b"DLP child is cut off" not in blob:
            raise SystemExit("Expected both 0.2.11 core patches in each core")
    if rebuilt:
        # Local toolchains change binary hashes. Reject cores without the cache writer and r29 shader reuse.
        if not all(b"PEEL_GL_VERTEX_CACHE_LOG\0" in blob and b"GL cache write\0" in blob and b"PEEL_GL_KEEP_VS\0" in blob
                   for blob in (opengl, vulkan)):
            raise SystemExit("Expected both rebuilt r35net cores")
    else:
        for name,digest in pins.items():
            if sha(files[APP+name]) != digest:
                raise SystemExit("Wrong r35net input: " + name)
    if not all(b"peel_plugin_status_v1\0" in blob and b"PEEL_3GX\0" in blob for blob in (opengl, vulkan, files[RUNTIME+"peel"])):
        raise SystemExit("Missing 3GX API in core or frontend")
    for symbol in (b"PEEL_TEXTURE_COPY_NARROW\0", b"PEEL_FF_GOVERN\0", b"PEEL_FF_AUDIO\0", b"peel_cia_install_v1\0", b"peel_cia_inspect_v1\0", b"peel_exit_reason_v1\0", b"peel_render_metrics_v1\0", b"peel_mod_status_v1\0"):
        if not all(symbol in blob for blob in (opengl, vulkan)):
            raise SystemExit("Missing r35net API")
    for symbol in ("peel_net_available", "peel_net_host", "peel_net_join", "peel_net_leave",
                   "peel_net_status", "peel_net_scan", "peel_camera_image", "peel_amiibo_load",
                   "peel_amiibo_remove", "peel_amiibo_waiting"):
        if not all(symbol.encode() + b"\0" in blob for blob in (opengl, vulkan, files[RUNTIME+"peel"])):
            raise SystemExit("Missing device or wireless API: " + symbol)
    if sha(files[RUNTIME+"opendsp.cdc"]) != "0039935e1f4dc4962d7331f557a88c110beea3144276de1a477d4dec71c7e500":
        raise SystemExit("Expected OpenDSP v1.3.1")
    if b"--no-verify" in files[RUNTIME+"peel-cia"]:
        raise SystemExit("Unexpected CLI verification override")
    manifest["cheat_db"] = cheat_db()
    if sha(files[RUNTIME+"cheats.db"]) != manifest["cheat_db"]["sha256"]:
        raise SystemExit("Cheat DB changed while packaging")
    manifest.setdefault("standalone_defaults", {})["menu_trim"] = "on for RG DS Plus on BananaOS 0.7.0, 0.8.0 or 0.8.1"
    manifest["core_sha256"] = sha(opengl)
    manifest["vulkan_core"]["sha256"] = sha(vulkan)
    if not all(b"peel_dynamic_status\0" in blob for blob in (opengl, vulkan, files[RUNTIME + "peel"])) or b"peel-scale renderer=vulkan" not in vulkan:
        raise SystemExit("Dynamic scale support missing")
    if not all(b"peel_vert_status\0" in blob for blob in (opengl, files[RUNTIME + "peel"])):
        raise SystemExit("OpenGL Vert+ support missing")
    manifest["core_source_path"] = f"Peel-3DS-{RELEASE}-source.tar.gz"
    manifest["prerelease"] = rebuilt or RELEASE.endswith("-dev")
    if rebuilt:
        manifest["release"] += "+local"
    manifest["frontend_sha256"] = {"light": sha(files[RUNTIME + "peel"])}
    manifest["standalone_sha256"] = {
        "../library": sha(files[APP + "library"]),
        "../logo.png": sha(files[APP + "logo.png"]),
        "../tile.png": sha(files[APP + "tile.png"]),
        "../vendor/qrcodegen.py": sha(files[APP + "vendor/qrcodegen.py"]),
        "../manage.py": sha(files[APP + "manage.py"]),
        "../update.py": sha(files[APP + "update.py"]),
        "../play.sh": sha(files[APP + "play.sh"]),
        "../run-peel": sha(files[APP + "run-peel"]),
        "whats-new.tsv": sha(files[RUNTIME + "whats-new.tsv"]),
        "pinyin.bin": sha(files[RUNTIME+"pinyin.bin"]),
        "licenses/Unicode-License.txt": sha(files[RUNTIME+"licenses/Unicode-License.txt"]),
        "opendsp.cdc": sha(files[RUNTIME + "opendsp.cdc"]),
        "licenses/OpenDSP-LICENSE.txt": sha(files[RUNTIME + "licenses/OpenDSP-LICENSE.txt"]),
        "cheats.db": sha(files[RUNTIME + "cheats.db"]),
        "licenses/Sharkive-GPL-3.0.txt": sha(files[RUNTIME + "licenses/Sharkive-GPL-3.0.txt"]),
        "peel-cia": sha(files[RUNTIME + "peel-cia"]),
        "menutrim": sha(files[RUNTIME + "menutrim"]),
        "vulkan.sh": sha(files[RUNTIME + "vulkan.sh"]),
        "core-options.cfg": sha(files[RUNTIME + "core-options.cfg"]),
    }
    files[APP + "VERSION"] = (manifest["release"][1:] + "\n").encode()
    files[RUNTIME + "peel-runtime.json"] = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    executable = {APP + "library", APP + "run-peel", APP + "play.sh", RUNTIME + "peel", RUNTIME + "menutrim", RUNTIME + "peel-cia", RUNTIME + "vulkan.sh", "store/tiles/Peel 3DS.sh"}
    check_names(files, bool(gpu))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2026, 12, 23, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100755 if name in executable else 0o100644) << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(dest) as z:
        if z.testzip() or set(z.namelist()) != set(files):
            raise SystemExit("ZIP verification failed")
    print(sha(dest.read_bytes()), dest.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("output_zip", type=Path)
    parser.add_argument("--rebuilt", action="store_true", help="Mark locally rebuilt core binaries")
    args = parser.parse_args()
    package(args.source_dir, args.output_zip, args.rebuilt)
