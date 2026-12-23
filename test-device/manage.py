#!/usr/bin/env python3
"""Local, offline file operations for the Peel library. Never launch a game here."""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import select
import time
import zlib

ROOT = Path("/data/peel")
LEGACY = Path("/data/3ds-dev/save")
INSTALLER = Path("runtime/peel-cia")
ZERO = "0" * 32
INSTALL_STALL = 300  # seconds without any installer output
TITLE_LIMIT = 600    # seconds for one removal


def require(condition, reason="invalid"):
    if not condition:
        raise ValueError(reason)


def emit(*fields):
    print(*fields, flush=True)


def checked(p):
    require(p.resolve() == p.absolute())
    return p


DSP_SHA256 = "0039935e1f4dc4962d7331f557a88c110beea3144276de1a477d4dec71c7e500"


def rename_new(source, path):
    """Rename without replacing an existing file."""
    code = errno.ENOSYS
    try:
        import ctypes
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        if not rename(-100, os.fsencode(source), -100, os.fsencode(path), 1):
            return
        code = ctypes.get_errno()
    except (ImportError, AttributeError, OSError):
        pass
    if code not in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP, errno.EPERM):
        raise OSError(code, os.strerror(code), path)
    # The primitive does not exist on this card or runtime. Accept a brief
    # window after the check.
    if os.path.lexists(path):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), path)
    os.rename(source, path)


def publish_dsp(staged, path):
    # A user may supply a file while the temporary copy is being written.
    # Use RENAME_NOREPLACE on cards that cannot create hard links (exFAT).
    try:
        os.link(staged, path)
    except OSError as exc:
        if exc.errno not in (errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS):
            raise
        rename_new(staged, path)


def install_dsp():
    data = checked(Path("runtime/opendsp.cdc")).read_bytes()
    require(hashlib.sha256(data).hexdigest() == DSP_SHA256, "hash")
    base = LEGACY if LEGACY.is_dir() else ROOT / "save"
    folder = checked(base / "Azahar/sdmc/3ds")
    folder.mkdir(parents=True, exist_ok=True)
    targets = [checked(folder / name) for name in ("dspfirm.cdc", "opendsp.cdc")]
    require(all(not p.exists() or p.is_file() for p in targets))
    added = kept = 0
    for path in targets:
        # Older versions wrote the final name directly, so a power cut could
        # leave a truncated or empty copy of our file. Only a strict prefix of
        # our data is ours to repair; any other file belongs to the user.
        partial = path.is_file() and path.stat().st_size < len(data) \
            and data.startswith(path.read_bytes())
        if partial or not path.exists():
            with tempfile.TemporaryDirectory(prefix=".opendsp-", dir=folder) as tmp:
                staged = Path(tmp)/path.name
                with staged.open("xb") as out:
                    out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                require(staged.read_bytes() == data, "hash")
                if partial:
                    # Hold the old file outside the temporary folder so no
                    # error path can delete a file the user swapped in.
                    hold = Path(tempfile.mkdtemp(prefix=".opendsp-kept-", dir=folder))
                    old = hold/path.name
                    os.rename(path, old)
                    current = old.read_bytes()
                    if len(current) >= len(data) or not data.startswith(current):
                        # Replaced by the user meanwhile: put it back untouched,
                        # or leave it in the kept folder if that fails.
                        try:
                            publish_dsp(old, path)
                            if old.exists() and os.path.samefile(old, path):
                                old.unlink()
                            hold.rmdir()
                        except OSError:
                            pass
                        kept += 1
                        continue
                    # Still our truncated copy: nothing worth keeping.
                    old.unlink()
                    hold.rmdir()
                try:
                    publish_dsp(staged, path)
                except FileExistsError:
                    pass
                else:
                    os.sync()
                    added += 1
                    continue
        require(checked(path).is_file())
        if path.stat().st_size != len(data) or path.read_bytes() != data:
            kept += 1
    emit("dsp", "kept" if kept else "new" if added else "ready")


def titles():
    base = LEGACY if LEGACY.is_dir() else ROOT / "save"
    return checked(base / "Azahar/sdmc/Nintendo 3DS" / ZERO / ZERO / "title")


def record(tmd):
    require(len(tmd) >= 4)
    sig = int.from_bytes(tmd[:4], "big")
    require(0x10000 <= sig <= 0x10005)
    body = tmd[(0x240, 0x140, 0x80)[(sig - 0x10000) % 3]:]
    require(len(body) >= 0x9c4)
    title = body[0x4c:0x54].hex()
    version, count = struct.unpack_from(">HH", body, 0x9c)
    require(count and 0x9c4 + count * 48 <= len(body))
    return title, version, body[0x9c4:0x9c4+count*48]


def package(path):
    require(path.suffix.lower() == ".cia" and path.is_file() and not path.is_symlink())
    size = path.stat().st_size
    with path.open("rb") as f:
        header = f.read(0x2020)
        require(len(header) == 0x2020)
        head, _, _, cert, ticket, tmd, meta, content = struct.unpack_from("<IHHIIIIQ", header)
        align = lambda n: (n + 63) & ~63
        start = align(head) + align(cert) + align(ticket)
        end = start + align(tmd) + content
        require(head == len(header) and cert and ticket and 0 < tmd <= 4*1024*1024 and content)
        require((align(end)+meta if meta else end) <= size)
        f.seek(start)
        title, version, chunks = record(f.read(tmd))
        kind = {"00040000": "game", "0004000e": "update", "0004008c": "dlc"}.get(title[:8])
        require(kind, "unsupported")
        encrypted = False
        total = 0
        seen = set()
        for off in range(0, len(chunks), 48):
            index, flags, length = struct.unpack_from(">HHQ", chunks, off+4)
            require(index not in seen)
            seen.add(index)
            if header[32+index//8] & (128 >> (index % 8)):
                total += length
                encrypted |= bool(flags & 1)
        require(total == content)
        return title, version, kind, content, encrypted


def installed(title):
    result = []
    for group in ("00040000", "0004000e", "0004008c"):
        folder = checked(titles()/group/title[8:]/"content")
        versions = []
        for f in folder.glob("*.tmd"):
            try:
                if checked(f).is_file() and f.stat().st_size <= 4194304:
                    tid, version, _ = record(f.read_bytes())
                    if tid == group+title[8:]:
                        versions.append(version)
            except (ValueError, OSError):
                continue
        result.append(str(max(versions)) if versions else "-")
    return result


# Keep the helper's two encryption checks distinct all the way to the review screen.
CIA_ERRORS = {5: "encrypted_tmd", 6: "encrypted_ncch", 7: "unsupported",
              8: "space", 9: "busy"}
REASONS = {*CIA_ERRORS.values(), "invalid", "empty", "install", "missing", "changed", "hash", "duplicate",
           "limit", "managed", "db", "inmine", "exists", "readonly"}


def describe(path, install=False, expected=""):
    tid, version, kind, needed, encrypted = package(path)
    free = shutil.disk_usage(ROOT).free
    # An encrypted package may still be installable with the user's keys. Without a
    # helper to ask, keep the old refusal; with one, inspect decides (5, 6 or ready).
    helper = INSTALLER.is_file() and os.access(INSTALLER, os.X_OK)
    if encrypted and not helper:
        status = "encrypted_tmd"
    elif not encrypted and free < needed+32*1024**2:
        status = "space"
    elif not helper:
        status = "missing"
    else:
        status = "ready"
    if status == "ready":
        # Let the matching core check every NCCH, ticket and filesystem allocation.
        try:
            child = subprocess.run([str(INSTALLER), "inspect", str(path)],
                                   stdout=subprocess.PIPE, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise ValueError("busy")
        info = json.loads(child.stdout)
        status = CIA_ERRORS.get(child.returncode, "invalid" if child.returncode else "ready")
        if status == "ready":
            require(info.get("status")==0 and info.get("title_id")==tid and
                    info.get("version")==version and info.get("kind")==kind and
                    info.get("bytes")==needed, "changed")
            if kind == "dlc" and not info.get("ticket"):
                status = "unsupported"
            needed, free = int(info["needed"]), int(info["free"])
            if not needed:
                status = "busy"
            elif free < needed:
                status = "space"
    if not install:
        emit("cia", tid, version, kind, needed, free, status, *installed(tid))
        return
    require(status == "ready", status)
    require(expected == f"{tid}-{version}-{needed}")
    # The core must validate all content, perform a transactional install and return
    # zero only after committing. No shell or command from a package is executed.
    with subprocess.Popen([str(INSTALLER), "install", str(path)], stdout=subprocess.PIPE) as child:
        # The picker accepts no input while this runs. End an installer that
        # reports nothing for a long time. Its transaction is recovered on the
        # next start.
        pending = b""
        deadline = time.monotonic() + INSTALL_STALL
        try:
            while True:
                remaining = max(0, deadline - time.monotonic())
                if not select.select([child.stdout], [], [], remaining)[0]:
                    raise subprocess.TimeoutExpired(child.args, INSTALL_STALL)
                chunk = os.read(child.stdout.fileno(), 4096)
                if not chunk:
                    # EOF does not mean the child has exited.
                    child.wait(timeout=max(0, deadline - time.monotonic()))
                    break
                deadline = time.monotonic() + INSTALL_STALL
                *lines, pending = (pending + chunk).split(b"\n")
                pending = pending[-256:]
                for line in lines:
                    if re.fullmatch(rb"progress \d{1,3}\s*", line):
                        emit("progress", min(100, int(line.split()[1])))
        except subprocess.TimeoutExpired:
            child.kill()
            raise ValueError("busy") from None
    require(child.returncode == 0, CIA_ERRORS.get(child.returncode, "hash" if child.returncode == 11 else "install"))
    if kind == "game":
        # An optional display name. An installation remains usable if this write fails.
        try:
            label = checked(ROOT/"installed"/(tid[8:]+".name"))
            label.parent.mkdir(exist_ok=True)
            label.write_text(" ".join(path.stem.split())[:100], encoding="utf8")
        except OSError:
            pass
    emit("installed")


CONTENT_GROUPS = {"00040000":"game", "0004000e":"update", "0004008c":"dlc"}


def title_command(*args):
    save = checked(LEGACY if LEGACY.is_dir() else ROOT/"save")
    if args == ("list",) and not save.exists():
        return ""
    require(INSTALLER.is_file(), "missing")
    try:
        child = subprocess.run([str(INSTALLER), *args], stdout=subprocess.PIPE,
                               encoding="utf8", errors="replace", env=dict(os.environ, PEEL_SAVE=str(save)),
                               timeout=30 if args == ("list",) else TITLE_LIMIT)
    except subprocess.TimeoutExpired:
        raise ValueError("busy")
    require(child.returncode == 0, "busy" if child.returncode == 9 else "storage")
    return child.stdout


def content_rows():
    rows = []
    for line in title_command("list").splitlines():
        item = json.loads(line)
        tid = item["title_id"].lower()
        group, low = tid[:8], tid[8:]
        if group not in CONTENT_GROUPS:
            continue
        require(re.fullmatch("[0-9a-f]{16}", tid) and CONTENT_GROUPS[group] == item["kind"])
        folder = checked(titles()/group/low/"content")
        # Invalidate a stale selection even on a same-version reinstall.
        stamp = folder.stat()
        token = hashlib.sha256(f"{line}:{stamp.st_ino}:{stamp.st_mtime_ns}".encode()).hexdigest()
        name = item.get("name") or ""
        if not name:
            label = checked(ROOT/"installed"/(low+".name"))
            if label.is_file() and label.stat().st_size <= 1024:
                name = label.read_text(encoding="utf8", errors="replace")
        rows.append((tid, item["kind"], int(item["version"]), int(item["bytes"]), token,
                     " ".join(name.split())[:100] or tid))
    return sorted(rows, key=lambda r: (r[0][8:], r[0][:8]))


def manage_content(op, tid, offset, expected):
    rows = content_rows()
    if op == "contents":
        require(offset >= 0 and offset % 4 == 0)
        offset = min(offset, max(0, (len(rows)-1)//4*4))
        emit("contents", len(rows), offset)
        for row in rows[offset:offset+4]:
            emit(*row)
        return
    require(any(row[0] == tid and row[4] == expected for row in rows), "changed")
    title_command("remove", tid)
    emit("installed")  # Rescan, including after the last base game disappears.


def file_hash(f):
    h = hashlib.sha256()
    with f.open("rb") as inp:
        for chunk in iter(lambda: inp.read(262144), b""):
            h.update(chunk)
    return h.hexdigest()


def flush(path):
    with path.open("rb") as stream:
        os.fsync(stream.fileno())


def digest(folder, sync=False):
    hashes = {}
    for f in sorted(folder.rglob("*")):
        require(not f.is_symlink())
        if f.is_dir():
            continue
        require(f.is_file())
        if sync:
            flush(f)
        hashes[f.relative_to(folder).as_posix()] = file_hash(f)
    require(hashes, "empty")
    return hashes


def save_target(tid, key, slot):
    if slot == 0:
        require(re.fullmatch(r"00040000[0-9a-f]{8}", tid), "unsupported")
        return checked(titles()/tid[:8]/tid[8:]/"data"), ROOT/"vault"/tid, True
    require(1 <= slot <= 5 and re.fullmatch(r"[0-9a-f]{16}", key))
    base = ROOT/"states/r24u"
    if slot > 1:
        base /= "slot"+str(slot)
    return checked(base/(key+".ps1")), ROOT/"vault"/key/str(slot), False


SD2_INDEX = Path("/run/banana/sd2/roms")
ARCHIVE = re.compile(r"\d{8}-\d{6}-[a-z0-9_]+")


def card_root():
    path = Path(SD2_INDEX.read_text().strip())
    require(path.is_absolute() and path.is_dir(), "missing")
    primary = ROOT.parent/"roms"
    require(not primary.exists() or not path.samefile(primary), "missing")
    return path.resolve(strict=True)


# ROM trash (#60). A game moves to a hidden folder on its own card, so neither this
# library nor a rescan lists it. Saves, states, settings, cheats and installed titles are
# keyed by the original path or the title and are never touched here.
TRASH = ".peel-trash"
TRASH_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{12}")
TRASH_NOTE = "origin.json"
TRASH_PAGE = 4
ROM_TYPES = {".3ds", ".cci", ".cxi", ".3dsx", ".zcci"}


def rom_base(card):
    """The library folder as the picker spells it. Only the card mount may be a link."""
    require(card in (1, 2))
    if card == 2:
        card_root()
        base = Path(SD2_INDEX.read_text().strip())
    else:
        base = ROOT.parent/"roms"
    require((base/"3ds").is_dir(), "missing")
    return base/"3ds"


def rom_relative(rel):
    """Accept only names that the library scan itself would list."""
    parts = rel.parts
    require(parts and not rel.is_absolute() and len(parts) <= 8 and rel.suffix.lower() in ROM_TYPES)
    require(not any(p.startswith(".") for p in parts))
    name = rel.as_posix().encode("utf8")  # refuses names that cannot be recorded
    require(all(c >= 32 and c != 127 for c in name))
    return rel


def plain_size(path):
    info = checked(path).lstat()
    require(stat.S_ISREG(info.st_mode))
    return info.st_size


def trash_move(path, expected):
    for card in (1, 2):
        try:
            base = rom_base(card)
            rel = rom_relative(path.relative_to(base))
            break
        except (ValueError, OSError):
            continue
    else:
        # Say "missing" when the card went away, "invalid" for a path outside the library.
        require(os.path.lexists(path), "missing")
        raise ValueError("invalid")
    base = base.resolve(strict=True)
    rom = base/rel
    require(str(plain_size(rom)) == expected, "changed")
    folder = checked(base/TRASH)
    folder.mkdir(exist_ok=True)
    entry = folder/(time.strftime("%Y%m%d-%H%M%S-")+os.urandom(6).hex())
    entry.mkdir()
    try:
        # The record reaches the card before the game leaves its place.
        with (entry/TRASH_NOTE).open("x", encoding="utf8") as out:
            json.dump({"path": rel.as_posix()}, out)
            out.flush()
            os.fsync(out.fileno())
        sync_dir(entry)
        rename_new(rom, entry/rel.name)
    except BaseException:
        trash_drop(entry)
        raise
    sync_dir(entry)
    sync_dir(rom.parent)
    emit("trashed")


def trash_drop(entry):
    """Remove an entry that holds no game. Anything unexpected inside keeps it."""
    try:
        if {p.name for p in entry.iterdir()} <= {TRASH_NOTE}:
            (entry/TRASH_NOTE).unlink(missing_ok=True)
            entry.rmdir()
    except OSError:
        pass


def trash_entry(base, name):
    require(TRASH_ID.fullmatch(name))
    entry = checked(base/TRASH/name)
    note = entry/TRASH_NOTE
    require(0 < plain_size(note) <= 16384)
    try:
        rel = rom_relative(Path(json.loads(note.read_text(encoding="utf8"))["path"]))
    except (KeyError, TypeError):
        raise ValueError("invalid")
    return entry, rel, plain_size(entry/rel.name)


def trash_list(offset):
    rows = []
    for card in (1, 2):
        try:
            base = rom_base(card).resolve(strict=True)
            folder = checked(base/TRASH)
            names = [p.name for p in folder.iterdir()] if folder.is_dir() else []
        except (ValueError, OSError):
            continue  # one missing or unreadable card must not hide the other
        for name in names:
            try:
                _, rel, size = trash_entry(base, name)
                rows.append((name, card, size, rel.as_posix()))
            except (ValueError, OSError):
                # Left by a power cut between the rename and the cleanup.
                if TRASH_ID.fullmatch(name) and not (folder/name).is_symlink():
                    trash_drop(folder/name)
    rows.sort(reverse=True)
    require(offset >= 0 and offset % TRASH_PAGE == 0)
    offset = min(offset, max(0, (len(rows)-1)//TRASH_PAGE*TRASH_PAGE))
    emit("trash", len(rows), offset)
    for name, card, size, rel in rows[offset:offset+TRASH_PAGE]:
        emit(card, name, size, rel)


def trash_action(op, card, name, offset, path, expected):
    try:
        if op == "trash-move":
            trash_move(Path(path), expected)
            return
        if op == "trash-list":
            trash_list(offset)
            return
        base = rom_base(int(card)).resolve(strict=True)
        entry, rel, _ = trash_entry(base, name)
        if op == "trash-restore":
            folder = base
            for part in rel.parts[:-1]:
                folder = checked(folder/part)
                folder.mkdir(exist_ok=True)
            rename_new(entry/rel.name, checked(folder/rel.name))
            sync_dir(folder)
        else:
            require(op == "trash-erase")
            (entry/rel.name).unlink()
        sync_dir(entry)
        trash_drop(entry)
        sync_dir(base/TRASH)
        emit("restored" if op == "trash-restore" else "erased")
    except FileExistsError:
        raise ValueError("exists")
    except (FileNotFoundError, NotADirectoryError):
        raise ValueError("missing")
    except OSError as e:
        if e.errno == errno.EROFS:
            raise ValueError("readonly")
        raise


def card_vault(vault):
    return checked(card_root()/"peel-backups"/vault.relative_to(ROOT/"vault"))


def archives(vault, external=False):
    base = card_vault(vault) if external else vault
    items = []
    for sub in ([""] if external else ["", "auto"]):
        folder = checked(base/sub)
        if not folder.is_dir():
            continue
        for f in folder.iterdir():
            if (ARCHIVE.fullmatch(f.name) and not f.is_symlink() and f.is_dir()
                    and (f/"sha256.json").is_file() and (f/"files").is_dir()):
                items.append(f)
    return sorted(items, key=lambda p: (p.name[:15], p.stat().st_mtime_ns, p.name), reverse=True)


def verified_archive(folder, vault, live, regular, external=False):
    checked(folder)
    data = checked(folder/"files")
    require(data.is_dir())
    if external:
        require(checked(folder/"owner").read_text() == vault.relative_to(ROOT/"vault").as_posix())
    manifest = checked(folder/"sha256.json")
    require(manifest.stat().st_size < 8*1024*1024)
    checks = json.loads(manifest.read_text())
    require(digest(data) == checks, "hash")
    if regular:
        require((data/"00000001").is_dir())
    else:
        require(live.name in checks and set(checks) <= {live.name, live.name+".thumb"})
    return checks


def transfer(folder, dest, vault, live, regular, importing):
    hashes = verified_archive(folder, vault, live, regular, importing)
    if importing:
        dest.mkdir(parents=True, exist_ok=True)
    else:
        # Never recreate BananaOS's ROM root if the card disappears mid-copy.
        root = folder_path = card_root()
        for part in dest.relative_to(root).parts:
            folder_path = checked(folder_path/part)
            folder_path.mkdir(exist_ok=True)
    require(shutil.disk_usage(dest).free > sum((folder/"files"/n).stat().st_size for n in hashes), "space")
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        staged = Path(tmp)/"copy"
        shutil.copytree(folder/"files", staged/"files", symlinks=True)
        (staged/"sha256.json").write_text(json.dumps(hashes))
        (staged/"owner").write_text(vault.relative_to(ROOT/"vault").as_posix())
        for f in ("sha256.json", "owner"):
            flush(staged/f)
        require(digest(staged/"files", sync=True) == hashes, "hash")
        require(card_vault(vault) == (folder.parent if importing else dest), "changed")
        target = checked(dest/(folder.name[:16]+os.urandom(6).hex()))
        require(not target.exists())
        staged.rename(target)


def prune_previous(vault, live):
    # Only discard copies that also exist in a verified manual archive.
    leftovers = [p for p in vault.glob("previous-*") if re.fullmatch(r"previous-[0-9]+", p.name)
                 and not p.is_symlink() and p.is_dir()]
    if not leftovers:
        return
    backups = [p for p in archives(vault) if p.parent == vault]
    for old in leftovers:
        try:
            checks = digest(old)
            for folder in backups:
                if checks == verified_archive(folder, vault, live, True):
                    shutil.rmtree(old)
                    break
        except (ValueError, OSError):
            continue  # Never discard a possibly unique save after a read failure.


def save_action(action, tid, key, slot, selection="", source=""):
    live, vault, regular = save_target(tid.lower(), key, slot)
    checked(vault)
    pointer = checked(vault/"latest")
    thumb = checked(Path(str(live)+".thumb"))
    active = live.is_dir() if regular else live.is_file()
    if action == "status":
        stamp = pointer.read_text().strip() if pointer.is_file() else ""
        emit("save", int(active), stamp[:15] if re.fullmatch(r"\d{8}-\d{6}-[a-z0-9_]+", stamp) else "-")
        return
    auto = checked(vault/"auto")
    flag = checked(vault/"auto.enabled")
    if action == "auto-toggle":
        require(regular)
        vault.mkdir(exist_ok=True, parents=True)
        if flag.is_file():
            flag.unlink()
        else:
            flag.touch(exist_ok=False)
        emit("ok")
        return
    if action == "auto-save" and not (regular and active and flag.is_file()):
        return
    chosen = None
    if action in ("history", "copy-backup", "restore-selected"):
        require(source in ("1", "2"))
        external = source == "2"
        items = archives(vault, external)
        if action == "history":
            index = int(selection) % len(items) if items else 0
            stamp, size, kind = "-", 0, "-"
            if items:
                f = items[index]
                stamp = f.name
                kind = "auto" if f.parent == auto else "manual"
                size = sum(p.stat().st_size for p in checked(f/"files").rglob("*")
                           if not p.is_symlink() and p.is_file())
            emit("history", len(items), index, stamp, size, kind, int(regular and flag.is_file()))
            return
        matches = [f for f in items if f.name == selection]
        require(len(matches) == 1, "changed")
        chosen = matches[0]
        if action == "copy-backup":
            transfer(chosen, vault if external else card_vault(vault), vault, live, regular, external)
            emit("ok")
            return
        require(not external)
        action = "restore"
    require(action in ("backup", "restore", "remove", "auto-save"))
    vault.mkdir(exist_ok=True, parents=True)
    def snapshot(target=vault):
        require(active, "empty")
        folder = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=target))
        try:
            data = folder/"files"
            if regular:
                require((live/"00000001").is_dir())
                expected = digest(live)
                shutil.copytree(live, data, symlinks=True)
            else:
                expected = {}
                data.mkdir()
                for src in (live, thumb):
                    if src.is_file():
                        expected[src.name] = file_hash(src)
                        shutil.copy2(src, data/src.name)
                        require((data/src.name).stat().st_size == src.stat().st_size)
            checks = digest(data, sync=True)
            require(checks == expected)
            (folder/"sha256.json").write_text(json.dumps(checks))
            flush(folder/"sha256.json")
            return folder
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
    if action == "auto-save":
        auto.mkdir(exist_ok=True)
        previous = [f for f in archives(vault) if f.parent == auto]
        if previous:
            try:
                if verified_archive(previous[0], vault, live, regular) == digest(live):
                    return
            except (OSError, ValueError):
                pass
        current = snapshot(auto)
        verified_archive(current, vault, live, regular)
        for old in previous[2:]:
            shutil.rmtree(checked(old))
        return
    if action in ("backup", "remove"):
        folder = snapshot()
        temp = checked(vault/"latest.tmp")
        temp.write_text(folder.name)
        flush(temp)
        temp.replace(pointer)
        if action == "remove":
            # Move aside before removing, after the recovery copy has been verified.
            if regular:
                live.rename(folder/"original")
                shutil.rmtree(folder/"original", ignore_errors=True)
            else:
                live.unlink()
                thumb.unlink(missing_ok=True)
        emit("ok")
        return
    if chosen is None:
        require(pointer.is_file(), "empty")
        stamp = pointer.read_text().strip()
        require(ARCHIVE.fullmatch(stamp))
        chosen = vault/stamp
    checks = verified_archive(chosen, vault, live, regular)
    data = chosen/"files"
    if active:
        snapshot()  # Preserve the pre-restore version without changing the selected backup.
    live.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=live.parent) as tmp:
        staged = Path(tmp)/"files"
        shutil.copytree(data, staged, symlinks=True)
        require(digest(staged, sync=True) == checks)
        if regular:
            require((staged/"00000001").is_dir())
            # The snapshot and staged tree must be durable before moving live.
            os.sync()
            old = vault/("previous-"+str(time.time_ns()))
            if active:
                live.rename(old)
                os.sync()
            try:
                staged.rename(live)
            except Exception:
                if active:
                    old.rename(live)
                    os.sync()
                raise
            os.sync()
            prune_previous(vault, live)
        else:
            require(live.name in checks)
            (staged/live.name).replace(live)
            thumb.unlink(missing_ok=True)
            if thumb.name in checks:
                (staged/thumb.name).replace(thumb)
            os.sync()
    emit("ok")


EXIT_REASONS = {
    79: "input_missing", 80: "input_too_short", 132: "illegal_instruction",
    134: "abort", 135: "bus_error", 137: "killed", 139: "segfault", 143: "terminated",
}
EXIT_FINDINGS = (*EXIT_REASONS.values(), "oom_killed")


def issue_summary(runtime):
    """Keep the QR small and never copy an entire report or arbitrary log fields."""
    finding = last_run_finding(runtime)
    if finding not in (*EXIT_FINDINGS, "unknown", "memory", "crypto", "load", "incomplete", "state", "error",
                       "both", "audio", "gaps", "slow", "partial", "limited", "clean"):
        finding = "unknown"
    summary = {"finding": finding}
    diagnosis = runtime.get("diagnosis", {})
    totals = runtime.get("playback_totals", {})
    # Old logs have only a refresh-based hitch count. Never substitute it or
    # invent zeros for unavailable measurements.
    for key in ("holds_100ms", "audio_recoveries", "audio_dropped_ms", "audio_stretched_ms"):
        value = (diagnosis if key == "holds_100ms" else totals).get(key)
        if type(value) is int and 0 <= value < 10**10:
            summary[key] = value
    return summary


def issue_link(version, report):
    # Only values with a fixed format may enter the URL. Never forward raw lines.
    from urllib.parse import urlencode
    runtime = report.get("runtime", {})
    def platform(name, pattern):
        try:
            value = (Path("/etc/banana")/name).read_text().strip()
        except OSError:
            return "?"
        return value if re.fullmatch(pattern, value) else "?"
    board = platform("board", "rgds(?:-plus)?")
    os_version = platform("version", r"\d+(?:\.\d+){1,4}")
    exit_state = ("clean" if runtime.get("clean_exit") else "incomplete") if runtime else "unknown"
    exit_state = runtime.get("termination",exit_state)
    peak = runtime.get("rss_mb")
    facts = [f"Peel {version}", f"{board} / BananaOS {os_version}", f"Last run: {exit_state}"]
    # Keep the actual exit code visible even when the frontend also logged FATAL.
    detail = runtime.get("core_exit", {})
    category, status = detail.get("category"), detail.get("status")
    if category in (2, 4, 5, 6) and type(status) is int:
        facts.append(f"Core category={int(category)} status={status}")
        diag = detail.get("load_diag")
        if category == 2 and type(diag) is int and 0 < diag <= 0xffffffff:
            facts.append(f"Load check 0x{diag:x}")
    if runtime.get("exit_code"):
        facts.append(f"Exit {runtime['exit_code']}")
    if detail.get("reason"):
        facts.append(detail["reason"])
    if runtime.get("native_fault"):
        fault=runtime["native_fault"]
        facts.append(f"SIGSEGV {fault['module']}+{fault['offset']}")
    if runtime.get("health") and exit_state!="clean":
        last=runtime["health"][-1]
        facts.append(f"Last RSS {last['rss_mb']} MB")
    if runtime.get("ff_comparison"):
        pair=runtime["ff_comparison"][-1]
        if pair["before_pct"] is not None and pair["during_pct"] is not None:
            facts.append(f"Speed {pair['before_pct']}% to {pair['during_pct']}%")
    if peak is not None:
        facts.append(f"Peak RSS: {peak} MB")
    if runtime.get("states"):
        event = runtime["states"][-1]
        facts.append(f"State {event['op']} ({event['result']}): {event['before']} to {event['after']} KiB")
    if runtime.get("ff_sessions"):
        ff = runtime["ff_sessions"][-1]
        limit = "Unlimited" if ff["cap"]=="unlimited" else ff["cap"]+"x"
        facts.append(f"Fast-forward {limit} ({ff['end']})")
        if "elapsed" in ff:
            facts.append(f"Last reading {ff['elapsed']:.1f}s")
        if "peak_ms" in ff:
            facts.append(f"Longest core frame {ff['peak_ms']:.1f} ms")
    body = "Game:\nWhat happened:\nSteps:\n\n" + "\n".join(facts)
    summary = json.dumps(issue_summary(runtime), separators=(",", ":"))
    body += "\n\n```json\n" + summary + "\n```"
    return "https://github.com/ievy3/Peel-3DS/issues/new?" + urlencode({
        "title":"[Peel "+version+"] ", "body":body
    })


def qr_bits(link):
    # The picker runs Python in isolated mode. Load only the packaged MIT module.
    import importlib.util
    spec = importlib.util.spec_from_file_location("qrcodegen", Path(__file__).with_name("vendor")/"qrcodegen.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    qr = mod.QrCode.encode_text(link, mod.QrCode.Ecc.MEDIUM)
    n = qr.get_size()
    return str(n)+" "+"".join("1" if qr.get_module(x,y) else "0" for y in range(n) for x in range(n))


NATIVE_MODULES = ("frontend", "core", "dynamic", "vulkan", "mali", "gallium", "libc", "egl", "gles")


def oom_victim(lines, pid, started, ended):
    """Only a timestamped kill of this Peel process is evidence. Never retain dmesg."""
    if pid <= 0 or not 0 < started <= ended:
        return False
    for line in lines:
        match = re.match(r"^(?:<\d+>)?\[\s*(\d{1,12}\.\d{1,9})\]\s+"
                         r"(?:Memory cgroup )?out of memory: Killed process (\d+) \(peel\)(?:\s|$)",
                         line, re.I)
        if match and int(match[2]) == pid and started <= float(match[1]) <= ended:
            return True
    return False


def native_fault(ranges, pid):
    """Match only this run's stderr and executable segments. Never export a PC."""
    with Path(ranges).open("r", encoding="ascii") as source:
        rows = source.read(4096).splitlines()
    if not rows or rows[0] != str(pid) or pid <= 0:
        return
    for path in (ROOT/"standalone.log", ROOT/"save/peel-gles.log", LEGACY/"peel-gles.log"):
        if not path.is_file() or path.is_symlink():
            continue
        with checked(path).open("rb") as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size-256*1024))
            segment = stream.read(256*1024).decode("utf8","replace").replace("\r\n","\n").rsplit("[peel-run] pid=",1)
        if len(segment)!=2 or not segment[1].startswith(f"{pid}\n"):
            continue
        hits = re.findall(r"^Unhandled SIGSEGV at pc 0x([0-9a-fA-F]{1,16})\b",segment[1],re.M)
        if not hits:
            continue
        pc = int(hits[-1],16)
        for row in rows[1:]:
            match = re.fullmatch(r"([a-z]+) ([0-9a-f]{1,16}) ([0-9a-f]{1,16}) ([0-9a-f]{1,16})",row)
            if not match or match[1] not in NATIVE_MODULES:
                continue
            start,stop,base = [int(x,16) for x in match.groups()[1:]]
            if base <= start <= pc < stop and pc-base < 2**32:
                emit(f"[fault] module={match[1]} offset=0x{pc-base:x}")
                return


# The frontend logs one row per completed segment, plus totals at shutdown.
# Only under and adrop in a segment carry over from earlier segments.
_PLAYBACK_SEGMENT = re.compile(
    r"seg +(?P<end_frame>[0-9]{1,10}) +emu +(?P<fps>[0-9]{1,5}\.[0-9]) fps"
    r" +shown +(?P<shown>[0-9]{1,10}) drop +(?P<dropped>[0-9]{1,10})"
    r" dupe +(?P<dupes>[0-9]{1,10}) missvbl +[0-9]{1,10} flips +[0-9]{1,10}"
    r" +run avg +[0-9]{1,8}\.[0-9]{2} max +(?P<max_run_ms>[0-9]{1,8}\.[0-9]) ms"
    r" +over +[0-9]{1,10}/(?P<frames>[0-9]{1,10}) +maincpu +[0-9]{1,6}\.[0-9]%"
    r" +commit [0-9]{1,8}\.[0-9]{3} ms +rss [0-9]{1,6} MB"
    r" +under (?P<audio_recoveries_total>[0-9]{1,10}) adrop (?P<audio_dropped_ms_total>[0-9]{1,10})"
    r" resync [0-9]{1,10} +lat -?[0-9]{1,9}\.[0-9] +botphase -?[0-9]{1,9}\.[0-9]"
    r" +over33 (?P<slow_frames>[0-9]{1,10}) hitch (?P<hitches>[0-9]{1,10})"
    r" maxgap [0-9]{1,10} +stretch (?P<audio_stretched_ms>[0-9]{1,10}) ms"
)
_PLAYBACK_TOTALS = re.compile(
    r"종료 요청\. 프레임 (?P<frames>[0-9]{1,10}), 보여 준 것 (?P<shown>[0-9]{1,10}), "
    r"버린 것 (?P<dropped>[0-9]{1,10}), 코어가 안 낸 것 (?P<dupes>[0-9]{1,10}), "
    r"놓친 주사 [0-9]{1,10}, 50ms 넘게 멈춘 화면 (?P<hitches>[0-9]{1,10}), "
    r"33ms 넘긴 프레임 (?P<slow_frames>[0-9]{1,10}), 소리 끊김 (?P<audio_recoveries>[0-9]{1,10}), "
    r"늘여 붙인 소리 (?P<audio_stretched_ms>[0-9]{1,10}) ms, 버린 소리 (?P<audio_dropped_ms>[0-9]{1,10}) ms"
)


# Export only bounded, known launch settings. Never echo raw option strings.
_SCALE_VALUES = "0.75 1 1.25 1.5 1.75 2"
_GRAPHICS_VALUES = {
    "renderer":"opengl vulkan", "internal":_SCALE_VALUES, "bottom":"0 "+_SCALE_VALUES,
    "auto":"0 1 2", "top_min":_SCALE_VALUES, "bottom_min":_SCALE_VALUES,
    "fit":"aspect stretch crop half 16:10", "vert":"off on auto", "fps":"0 1 2 3",
    "filter":"off soft classic rgb", "strength":"25 50 75 100", "screen":"both top bottom",
    "color":"off on", "output":"default 1 2", "upscaling":"off sgsr1 sgsr1_edge",
    "sampling":"GameControlled NearestNeighbor Linear", "accurate":"disabled enabled",
    "model":"old new", "clock":"50 75 100 125 150", "pace":"off auto 2",
    "compile":"2 3", "cache":"default 512M 1G 2G", "geometry":"0 1 2",
    **dict.fromkeys(("skip","half","reuse","dedup","depth","ahead"),"0 1")
}

def runtime_samples(text):
    graphics={}
    checkpoints=[]
    health=[]
    segments=[]
    totals=None
    diagnosis=None
    sticks={}
    inputs=None
    priority_used=False
    policy=None
    # Collapse repeated directions, discarding ordering and timestamps of inputs.
    fast_compare=[]
    normal=None
    for line in text.splitlines():
        line=re.sub(r"^\[peel +[\d.]+\] ","",line)
        if line.startswith("Graphics v1 "):
            for field in line[12:].split():
                key,_,value=field.partition("=")
                if value in _GRAPHICS_VALUES.get(key,"").split():
                    graphics[key]=value
            continue
        if line.startswith("Emergency save begin "):
            event=re.fullmatch(r"Emergency save begin frame=([0-9]{1,10}) available_kib=([0-9]{1,9}) mode=([012])",line)
            if event:
                frame,kb,mode=map(int,event.groups())
                checkpoints.append(dict(frame=frame,available_kib=kb,mode=mode,
                                        reason="urgent" if kb<=112*1024 else "sustained"))
                checkpoints=checkpoints[-8:]
            continue
        if checkpoints and line.startswith("Emergency save result="):
            end=re.fullmatch(r"Emergency save result=(-?[0-9]{1,4}) ([0-9]{1,5}\.[0-9]{2})s available_kib=([0-9]{1,9})",line)
            if end and "result" not in checkpoints[-1]:
                checkpoints[-1].update(result=int(end[1]),seconds=float(end[2]),end_available_kib=int(end[3]))
            continue
        if checkpoints and line.startswith("After checkpoint "):
            post=re.fullmatch(r"After checkpoint fps=([0-9]{1,4}\.[0-9]) under=([0-9]{1,7}) dropped_ms=([0-9]{1,8}) stretched_ms=([0-9]{1,8}) available_kib=([0-9]{1,9})",line)
            if post and checkpoints[-1].get("result")==0:
                checkpoints[-1]["after_5s"]=dict(fps=float(post[1]),underruns=int(post[2]),
                    dropped_ms=int(post[3]),stretched_ms=int(post[4]),available_kib=int(post[5]))
            continue
        if line.startswith("seg "):
            seg=_PLAYBACK_SEGMENT.fullmatch(line)
            if seg:
                segments.append({k:float(v) if "." in v else int(v) for k,v in seg.groupdict().items()})
                if len(segments)>10: segments.pop(0)
            continue
        if line.startswith("Diagnosis v1 "):
            reading=re.fullmatch(r"Diagnosis v1 result=(both|audio|gaps|slow|partial|limited|clean) holds_100ms=([0-9]{1,10})",line)
            if reading:
                diagnosis={"finding":reading[1],"holds_100ms":int(reading[2])}
            continue
        if line.startswith("종료 요청. "):
            summary=_PLAYBACK_TOTALS.fullmatch(line)
            if summary:
                totals={k:int(v) for k,v in summary.groupdict().items()}
            continue
        h=re.fullmatch(r"Health fast=([01]) fps=(\d{1,4}\.\d) speed=(\d{1,5}\.\d) cpu=(-?\d{1,3}) gpu=(-?\d{1,3}) rss=(\d{1,5}) free=(-?\d{1,5})",line)
        if h:
            fast=h[1]=="1"
            item=dict(fast=fast,fps=float(h[2]),speed_pct=float(h[3]))
            for name,value in zip(("cpu_c","gpu_c","rss_mb","available_mb"),h.groups()[3:]):
                item[name]=int(value) if int(value)>=0 else None
            health.append(item)
            if not fast:
                normal=item["speed_pct"]
            elif fast_compare:
                fast_compare[-1]["during_pct"]=item["speed_pct"]
            continue
        if line.startswith("FF start "):
            fast_compare.append({"before_pct":normal,"during_pct":None})
            normal=None
        if line.startswith("Stick policy "):
            match=re.fullmatch(r"Stick policy zone=(\d{1,2}) right=(off|unavailable|pointer|c_stick|both)",line)
            if match and int(match[1]) in range(0,36,5):
                policy={"deadzone_pct":int(match[1]),"right_mode":match[2]}
        if line=="Stick priority builtin_left": priority_used=True
        if line.startswith("Stick inputs "):
            match=re.fullmatch(r"Stick inputs left=([0-4]) calibrated=([01])",line)
            if match:
                inputs={"left_sources":int(match[1]),"builtin_calibrated":match[2]=="1"}
        if line.startswith("Axes "):
            parts=line.split()
            if len(parts)!=10 or not all(re.fullmatch(r"-?\d{1,5}",x) for x in parts[1:]):
                continue
            side,direction,route,*v=map(int,parts[1:])
            if side not in (0,1) or direction not in range(8) or route not in range(16,20) or max(map(abs,v))>32767:
                continue
            directions=("left","right","up","down","up_left","up_right","down_left","down_right")
            key=("left","right")[side]+"."+directions[direction]
            sticks[key]={"target":("circle_pad","dpad","off","c_stick")[route-16],
                         "uncalibrated":v[:2],"calibrated":v[2:4],"mapped":v[4:]}
    info={}
    if graphics: info["launch_graphics"]=graphics
    if checkpoints: info["emergency_saves"]=checkpoints
    if segments: info["playback_segments"]=segments
    if totals: info["playback_totals"]=totals
    if diagnosis: info["diagnosis"]=diagnosis
    if health: info["health"]=health[-10:]
    trim=re.findall(r"^\[menu-trim\] status=(off|unsupported_board|unsupported_os|missing_helper|no_menu|requested)$",text,re.M)
    if trim: info["menu_trim"]=trim[-1]
    renderer=re.findall(r"^\[renderer\] requested=vulkan used=(vulkan|opengl) reason=(ok|auto_scale|no_core|no_driver|other_kernel|unexpected_gpu|failed_before|gpu_busy|driver_error|no_picture)$",text,re.M)
    if renderer: info["renderer"]=dict(zip(("used","reason"),renderer[-1]))
    guard=re.findall(r"^\[memory-guard\] available_kib=(\d{1,9}) swap_free_kib=(\d{1,9})$",text,re.M)
    if guard and re.search(r"^\[launcher\] exit=\d{1,3} memory_guard=1$",text,re.M):
        info["memory_at_guard"]=dict(zip(("available_kib","swap_free_kib"),map(int,guard[-1])))
    if policy:
        info["stick_policy"]=policy
        for key,sample in sticks.items():
            if key.startswith("right.") and sample["target"]=="c_stick":
                sample["target"]=policy["right_mode"]
    if sticks and inputs:
        if inputs["left_sources"] > 1 and priority_used:
            inputs["builtin_priority_used"] = True
        info["stick_inputs"]=inputs
    if sticks: info["stick_axes"]=dict(sorted(sticks.items()))
    if fast_compare and health: info["ff_comparison"]=fast_compare[-12:]
    return info


def session_summary(text):
    """Use only bounded counters. Missing end markers alone cannot establish a freeze."""
    clean = bool(re.search(r"^(?:\[peel +[\d.]+\] )?clean exit\s*$", text, re.M))
    exits = re.findall(r"^\[launcher\] exit=(\d{1,3}) memory_guard=([01])$", text, re.M)
    status, guard = (int(exits[-1][0]), exits[-1][1] == "1") if exits else (None, False)
    if guard:
        end = "memory_guard"
    elif status == 75 and "Quick save result=" in text:
        end = "quick_save_failed"
    elif "State restore interrupted, stopping core" in text or "Quick restore rejected" in text or "Emergency restore rejected" in text:
        end = "restore_failed"
    elif re.search(r"^\[peel\] FATAL:", text, re.M):
        end = "frontend_fatal"
    elif status:
        end = EXIT_REASONS.get(status, "nonzero_exit")
        if status == 137 and re.search(r"^\[kernel\] oom_victim=1\n\[launcher\] exit=137 memory_guard=0\s*$", text, re.M):
            end = "oom_killed"
    else:
        end = "clean" if clean else "missing_end"
    records = re.findall(r"^\[core-exit\] phase=(\d+) category=(\d+) status=(-?\d+) events=(\d+)$",text,re.M)
    detail = dict(zip(("phase","category","status","events"),map(int,records[-1]))) if records else {}
    if detail.get("category")==2:
        checks=re.findall(r"^\[load-check\] stage=([1-8]) plain=([01]) errno=(\d{1,3})$",text,re.M)
        if checks:
            stage,plain,err=map(int,checks[-1])
            detail["load_diag"]=stage | (plain<<8) | (err<<16)
            detail["load_stage"]=("none","open","short","unknown_format","partition","crypto_flag",
                                  "header_ok","compressed","read")[stage]
            if stage==5:
                detail["plain_content_hint"]=bool(plain)
            if stage in (1,8) and 0<err<=255:
                detail["errno"]=err
            if not guard and end=="frontend_fatal":
                end="load_failed"
    if detail and not guard and end not in ("restore_failed", "frontend_fatal"):
        end = {2:"load_failed",4:"guest_exception",5:"core_fatal",6:"core_assert"}.get(detail["category"],end)
    extra=runtime_samples(text)
    if not guard and status==139:
        faults=re.findall(r"^\[fault\] module=([a-z]+) offset=(0x[0-9a-f]{1,8})$",text,re.M)
        if faults and faults[-1][0] in NATIVE_MODULES:
            extra["native_fault"]=dict(zip(("module","offset"),faults[-1]))
    if detail.get("category")==2 and detail.get("status")==5:
        detail["reason"]="encryption_flag_mismatch" if detail.get("plain_content_hint") else "encryption_reported"
        if not guard and end=="frontend_fatal":
            end="load_failed"
    sessions = []
    for line in text.splitlines():
        m = re.match(r"^(?:\[peel +[\d.]+\] )?FF (start|sample|stop|exit) cap=(1\.5|2|3|4|unlimited) ", line)
        if not m:
            continue
        action, cap = m.groups()
        if action == "start" or not sessions or sessions[-1]["end"] != "missing_stop":
            sessions.append({"cap": cap, "end": "missing_stop", "start_seen": action == "start"})
        current = sessions[-1]
        current["cap"] = cap
        for key, value in re.findall(r" (frames|elapsed|peak_ms)=(\d{1,10}(?:\.\d{1,3})?)(?=\s|$)", line):
            current[key] = int(value) if key == "frames" and value.isdecimal() else float(value)
        if action in ("stop", "exit"):
            current["end"] = "stopped" if action == "stop" else "active_at_exit"
    loads = re.findall(r"Load source=(manual|continue|undo|rescue) result=(\d{1,2})\b", text)
    probe = re.findall(r"^\[input\] (sd[12] (?:readable|missing|unreadable|short))$", text, re.M)
    sizes = re.findall(r"^\[input-size\] (\d{1,16})$", text, re.M)
    return {**extra,"input_header":probe[-1] if probe else None, "input_bytes":int(sizes[-1]) if sizes and probe else None,
            "termination": end, "core_exit": detail, "exit_code": status, "clean_exit": clean,
            "memory_guard": guard if exits else None,
            "ff_sessions": sessions[-12:],
            "loads": [{"source": mode, "result": int(rc)} for mode, rc in loads[-12:]]}


def capture_metrics(text):
    rss = re.findall(r"maxrss (\d{1,6}) MB", text)
    states = re.findall(r"State (load|save) result=(-?\d{1,4}) [\d.]+s RSS=(\d{1,9}) -> (\d{1,9}) KiB",text)
    fast = re.findall(r"FF sample cap=(1\.5|2|3|4|unlimited) frames=(\d{1,10}) dupes=(\d{1,10}) audio=(\d{1,14})",text)
    screens = re.findall(r"Panels top=(\d{1,10}) bottom=(\d{1,10}) inputs=(\d{1,10}) poll_us=(-?\d{1,8}) cpu=(-?\d{1,3}) gpu=(-?\d{1,3})\b",text)
    metrics = dict(zip(("top_intervals","bottom_intervals","input_samples","poll_to_flip_us","cpu_peak_c","gpu_peak_c"),
                       (int(value) if int(value)>=0 else None for value in screens[-1]))) if screens else None
    return {**session_summary(text), "panels":metrics, "rss_mb":int(rss[-1]) if rss else None,
            "fast_forward":[dict(cap=c, frames=int(f), dupes=int(d), audio=int(a)) for c,f,d,a in fast[-12:]],
            "states":[dict(op=op, result=int(rc), before=int(a), after=int(b)) for op,rc,a,b in states[-32:]]}


def retain_interrupted():
    # Keep one private tail through subsequent launches. Export only parsed metrics.
    path = checked(ROOT/"last.log")
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 256*1024))
        data = stream.read(256*1024)
    if not data.strip() or b"[launcher] exit=" in data:
        return
    target = checked(ROOT/"last.interrupted.log")
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.utime(tmp.name, (time.time(), path.stat().st_mtime))
        os.replace(tmp.name, target)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def last_run_finding(run):
    """Local UI only. Exit evidence takes precedence over playback symptoms."""
    end=run.get("termination")
    if not end: return "unknown"
    if end in EXIT_FINDINGS: return end
    if end=="memory_guard": return "memory"
    if end=="load_failed":
        detail=run.get("core_exit",{})
        if detail.get("reason") in ("encryption_flag_mismatch","encryption_reported"):
            return "crypto"
        return "load"
    if end=="missing_end": return "incomplete"
    if end in ("restore_failed","quick_save_failed"): return "state"
    if end!="clean": return "error"
    # The legacy hitch counter uses display refreshes (~50 ms). Only the
    # frontend knows the actual 100 ms holds, audio and sample eligibility.
    return run.get("diagnosis",{}).get("finding","limited")


def diagnostics():
    # Only export counters and categories. Avoid paths, titles, usernames and game data.
    report = {}
    for key, name in (("runtime", "last.log"), ("previous", "last.1.log"),
                      ("interrupted", "last.interrupted.log"),
                      ("launcher", "standalone.log"), ("memory", "guard.log")):
        path = checked(ROOT/name)
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            offset=max(0,path.stat().st_size-256*1024)
            # Launch settings precede noisy runtime logs. Keep only complete,
            # typed records from the head so partial lines cannot join the tail.
            head=stream.read(min(offset,32*1024)).decode("utf8","replace")
            stream.seek(offset)
            text=stream.read().decode("utf8","replace")
            if offset:
                prefix=[line for line in head.split("\n")[:-1]
                        if re.match(r"^\[peel +[\d.]+\] Graphics v1 ",line)]
                text="\n".join(prefix+[text])
        report[key] = {**capture_metrics(text), "modified": int(path.stat().st_mtime),
                       "events": {s:text.lower().count(s) for s in
                                  ["low memory", "error", "failed", "fatal", "out of memory", "signal"]},
                       "metrics": re.findall(r"(?:emu +[\d.]+ fps|rss +\d+ MB|under +\d+|hitch +\d+)",text)[-80:]}
    out = checked(ROOT/"diagnostics")
    out.mkdir(exist_ok=True)
    version = Path("VERSION").read_text().strip()
    require(re.fullmatch(r"[\w.+-]{1,32}", version))
    with tempfile.NamedTemporaryFile(mode="w", prefix=time.strftime("%Y%m%d-%H%M%S-"),
                                     suffix=".json", dir=out, delete=False) as f:
        json.dump({"version":version, "logs":report}, f, indent=2)
    bits = ""
    try:
        url = issue_link(version,report)
        Path(f.name).with_suffix(".txt").write_text(url+"\n")
        bits = qr_bits(url)
    except (OSError,ImportError,ValueError):
        pass  # The local export still succeeded.
    emit("exported", Path(f.name).name, bits or "0 -", last_run_finding(report.get("runtime",{})))


CHEAT_PAGE = 4
CHEAT_LIMIT = 1024 * 1024


def cheat_file(title):
    # Match the core's use_libretro_save_path and CheatEngine::LoadCheatFile.
    require(re.fullmatch(r"[0-9a-fA-F]{16}", title) and int(title, 16))
    base = LEGACY if LEGACY.is_dir() else ROOT / "save"
    return checked(base / "Azahar" / "cheats" / (title.upper() + ".txt"))


def cheat_sections(data):
    """Index named Gateway sections without reformatting codes or comments."""
    require(b"\0" not in data and not data.startswith(b"\xef\xbb\xbf"))
    lines = data.splitlines(keepends=True)
    sections = []
    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        if line.startswith(b"[") and line.endswith(b"]"):
            name = " ".join(line[1:-1].decode("utf-8").split())
            require(name and len(sections) < 4096)
            sections.append([i, name[:120], [], 0])
        elif line == b"*citra_enabled":
            require(sections)
            sections[-1][2].append(i)
        elif not line.startswith(b"*"):
            require(sections and re.fullmatch(rb"[0-9a-fA-F]{8} [0-9a-fA-F]{8}", line))
            sections[-1][3] += 1
    # The native loader ignores empty groups. A marker in one can spill
    # into the next group, so reject that file instead of guessing.
    require(all(count or not marks for _, _, marks, count in sections))
    return lines, [section for section in sections if section[3]]


def read_limited(path, limit):
    require(path.is_file() and not path.is_symlink())
    with path.open("rb") as fp:
        data = fp.read(limit+1)
    require(len(data) <= limit)
    return data


def read_cheats(path):
    return read_limited(path, CHEAT_LIMIT)


def sync_dir(folder):
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno != errno.EINVAL:  # some file systems refuse directory fsync
            raise
    finally:
        os.close(fd)


def pending(path):
    return path.with_name(path.name + ".peel-new")


def save_file(path, original, updated, limit):
    # A deterministic sibling, so a kill or power loss leaves at most one
    # recoverable copy instead of an anonymous temporary file.
    require(len(updated) <= limit)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = checked(pending(path))
    require(not os.path.lexists(tmp), "managed")
    created = False
    try:
        with tmp.open("xb") as f:
            created = True
            f.write(updated)
            f.flush()
            os.fsync(f.fileno())
        if original is None:
            require(not os.path.lexists(path), "changed")
        else:
            require(read_limited(path, limit) == original, "changed")
        os.replace(tmp, path)
    except BaseException:
        if created:
            tmp.unlink(missing_ok=True)
        raise
    sync_dir(path.parent)


def save_codes(path, original, updated):
    save_file(path, original, updated, CHEAT_LIMIT)


def recover(path, limit, valid):
    """Put back a complete .peel-new left by an interrupted write. Never delete either copy."""
    new = pending(path)
    if not os.path.lexists(new):
        return
    require(not os.path.lexists(path) and new.is_file() and not new.is_symlink(), "managed")
    try:
        valid(read_limited(new, limit))
    except ValueError:
        raise ValueError("managed") from None
    os.replace(new, path)
    sync_dir(path.parent)


# Built-in cheats: runtime/cheats.db, one managed block per cheat file and
# /data/peel/cheats/<TID>.state. See cheats/README.md for the formats.
CHEAT_DB = Path("runtime/cheats.db")
DB_HEAD = struct.Struct("<8sHHII16s40s32sI")
DB_CATS = ("all", "money", "health", "items", "stats", "unlock", "time", "move", "keys", "other")
DB_ON_LIMIT = 64
DB_COST_LIMIT = 0x20000
STATE_LIMIT = 4096
CODE_LINE = re.compile(rb"[0-9a-fA-F]{8} [0-9a-fA-F]{8}")
ID_LINE = re.compile(rb"\*peel-db id=([0-9a-f]{8})")


def cheat_aux(title, suffix):
    cheat_file(title)
    return checked(ROOT / "cheats" / (title.upper() + suffix))


def split_block(lines):
    """(begin, end) line indexes of the managed block, None without markers."""
    begins, ends = [], []
    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line.startswith(b"*peel-db"):
            continue
        if line.startswith(b"*peel-db begin "):
            begins.append(i)
        elif line == b"*peel-db end":
            ends.append(i)
        else:
            require(ID_LINE.fullmatch(line), "managed")
    if not begins and not ends:
        return None
    require(len(begins) == 1 == len(ends) and begins[0] < ends[0], "managed")
    return begins[0], ends[0]


def outside(rng, i):
    return rng is None or not rng[0] <= i <= rng[1]


def sections(lines, lo, hi):
    """Sections of lines[lo:hi] (header to next header). The first may have no header."""
    out = []
    cur = None
    for i in range(lo, hi):
        line = lines[i].strip()
        if line.startswith(b"[") and line.endswith(b"]"):
            cur = {"start": i, "name": " ".join(line[1:-1].decode("utf-8", "replace").split()),
                   "lines": [i], "id": None, "on": False, "code": [], "extra": False}
            out.append(cur)
            continue
        if cur is None:
            cur = {"start": None, "name": None, "lines": [], "id": None, "on": False, "code": [], "extra": False}
            out.append(cur)
        cur["lines"].append(i)
        found = ID_LINE.fullmatch(line)
        if line == b"*citra_enabled":
            cur["on"] = True
        elif found and not cur["id"]:
            cur["id"] = found[1].decode()
        elif CODE_LINE.fullmatch(line):
            cur["code"].append(line.decode().upper())
        elif line:
            cur["extra"] = True
    return out


def user_bodies(lines, rng):
    """Code of the user's sections, and of the enabled ones."""
    parts = [(0, len(lines))] if rng is None else [(0, rng[0]), (rng[1]+1, len(lines))]
    every, enabled = set(), set()
    for lo, hi in parts:
        for s in sections(lines, lo, hi):
            if s["code"]:
                body = "\n".join(s["code"])
                every.add(body)
                if s["on"]:
                    enabled.add(body)
    return every, enabled


def search_key(text):
    # Same as TitleSearch::normalize in search.h.
    out = []
    for ch in text:
        o = ord(ch)
        if 0xD800 <= o <= 0xDFFF:
            continue
        if "a" <= ch <= "z":
            ch = ch.upper()
        if "A" <= ch <= "Z" or "0" <= ch <= "9" or (o >= 128 and o != 0x3000):
            out.append(ch)
    return "".join(out)


def db_title(title):
    """(db version, tmdmap, entries) of one title. Reads the header, the index and one block."""
    try:
        with checked(CHEAT_DB).open("rb") as f:
            magic, schema, _, count, _, ver, _, _, start = DB_HEAD.unpack(f.read(DB_HEAD.size))
            ver = ver.rstrip(b"\0").decode("ascii")
            require(magic == b"PEELCHT1" and schema == 1 and start == DB_HEAD.size and
                    count * 20 <= 65536 and re.fullmatch(r"\d{8}\.\d{1,7}", ver))
            index = f.read(count * 20)
            require(len(index) == count * 20)
            key, lo, hi = int(title, 16), 0, count
            found = None
            while lo < hi:
                mid = (lo + hi) // 2
                row = struct.unpack_from("<QIII", index, mid * 20)
                if row[0] == key:
                    found = row
                    break
                if row[0] < key:
                    lo = mid + 1
                else:
                    hi = mid
            if not found:
                return ver, {}, []
            _, offset, size, length = found
            require(size <= 65536 and length <= 262144)
            f.seek(offset)
            packed = f.read(size)
            require(len(packed) == size)
        inflate = zlib.decompressobj()
        block = inflate.decompress(packed, 262144)
        require(inflate.eof and not inflate.unconsumed_tail and len(block) == length)
        tmdmap, entries = {}, []
        for line in block.decode("utf-8").split("\n"):
            if not line:
                continue
            if line.startswith("#tmdmap ") and not entries:
                for pair in line[8:].split(","):
                    tmd, sep, mapped = pair.partition("=")
                    require(sep and re.fullmatch(r"\d{1,5}", tmd) and re.fullmatch(r"\d{1,2}\.\d{1,2}", mapped))
                    tmdmap[tmd] = mapped
            elif line.startswith("@"):
                cid, status, version, cat, flags, cost, name = line[1:].split("\t", 6)
                require(re.fullmatch("[0-9a-f]{8}", cid) and status in ("U", "V", "R") and
                        re.fullmatch(r"-|\d{1,2}\.\d{1,2}", version) and cat in DB_CATS[1:] and cat != "keys" and
                        re.fullmatch(r"-|[bud]{1,3}", flags) and re.fullmatch(r"\d{1,9}", cost) and name)
                entries.append({"id": cid, "S": status, "ver": version, "cat": cat,
                                "flags": flags.strip("-"), "cost": int(cost), "name": name, "code": []})
            else:
                require(entries and CODE_LINE.fullmatch(line.encode()))
                entries[-1]["code"].append(line.upper())
        for e in entries:
            require(e["code"])
            e["body"] = "\n".join(e["code"])
            e["h8"] = hashlib.sha256(e["body"].encode()).hexdigest()[:8]
        require(len({e["id"] for e in entries}) == len(entries))
        return ver, tmdmap, entries
    except (OSError, ValueError, struct.error, zlib.error):
        raise ValueError("db") from None


def parse_state(data):
    """(db, block sha256 or "-", {id: [body hash, gone]})."""
    on = {}
    if data is None:
        return "-", "-", on
    lines = data.decode("ascii", "replace").split("\n")
    require(len(data) <= STATE_LIMIT and lines[0] == "peel-cheat-state 1" and lines[-1] == "", "managed")
    db = block = "-"
    for line in lines[1:-1]:
        p = line.split(" ")
        if p[0] == "db" and len(p) == 2 and re.fullmatch(r"-|\d{8}\.\d{1,7}", p[1]):
            db = p[1]
        elif p[0] == "block" and len(p) == 2 and re.fullmatch(r"-|[0-9a-f]{64}", p[1]):
            block = p[1]
        elif (p[0] == "on" and len(p) in (3, 4) and re.fullmatch("[0-9a-f]{8}", p[1]) and
              re.fullmatch("[0-9a-f]{8}", p[2]) and p[3:] in ([], ["g"]) and p[1] not in on):
            on[p[1]] = [p[2], len(p) == 4]
        else:
            raise ValueError("managed")
    require(len(on) <= DB_ON_LIMIT, "managed")
    return db, block, on


def state_bytes(db, block, on):
    require(len(on) <= DB_ON_LIMIT, "limit")
    rows = ["peel-cheat-state 1", "db " + db, "block " + block]
    # "g": the ID was missing from the DB at the last sync (2.3).
    rows += ["on %s %s%s" % (cid, h8, " g" if gone else "") for cid, (h8, gone) in sorted(on.items())]
    return ("\n".join(rows) + "\n").encode()


def valid_cheats(data):
    lines = data.splitlines(keepends=True)
    split_block(lines)
    cheat_sections(data)


def cheat_load(title, db=None):
    """Read the cheat file, the state and the DB, and adopt a block changed outside Peel (in memory)."""
    path, spath = cheat_file(title), cheat_aux(title, ".state")
    recover(path, CHEAT_LIMIT, valid_cheats)
    recover(spath, STATE_LIMIT, parse_state)
    data = read_cheats(path) if os.path.lexists(path) else None
    sdata = read_limited(spath, STATE_LIMIT) if os.path.lexists(spath) else None
    lines = (data or b"").splitlines(keepends=True)
    rng = split_block(lines)
    ver, tmdmap, entries = db or db_title(title)
    _, sblock, on = parse_state(sdata)
    c = {"title": title, "path": path, "spath": spath, "data": data, "sdata": sdata, "lines": lines,
         "rng": rng, "dbver": ver, "tmdmap": tmdmap, "entries": entries,
         "byid": {e["id"]: e for e in entries}, "on": on, "moved": b"", "adopted": None}
    if rng and (sdata is None or sblock == "-" or
                hashlib.sha256(b"".join(lines[rng[0]:rng[1]+1])).hexdigest() != sblock):
        adopt(c)
    elif rng is None and sblock != "-":
        adopt(c)  # the block Peel wrote last is gone: removed by hand, or a toggle-off crashed before the state write
    return c


def adopt(c):
    """Take over changes made to the block outside Peel (6.4 step 2). No user byte is dropped."""
    lines, on, byid = c["lines"], c["on"], c["byid"]
    begin, end = c["rng"] or (len(lines), len(lines)-1)
    turned_on = turned_off = 0
    moved, kept = [], set()
    for s in sections(lines, begin+1, end) if c["rng"] else []:
        cid, entry = s["id"], byid.get(s["id"])
        same = (entry is not None and s["start"] is not None and s["name"] == entry["name"] and
                s["code"] == entry["code"] and not s["extra"])
        if cid and not s["on"] and cid in on:
            del on[cid]
            turned_off += 1
        elif same and s["on"]:
            kept.add(cid)
            if cid not in on:
                on[cid] = [entry["h8"], False]
                turned_on += 1
        if not same and any(lines[i].strip() for i in s["lines"]):
            # Edited or unknown code becomes the user's own cheat.
            if cid in on:
                del on[cid]
            moved.append(b"".join(lines[i] for i in s["lines"] if not ID_LINE.fullmatch(lines[i].strip())))
    c["moved"] = b"".join(moved)
    user = lines[:begin] + lines[end+1:] + c["moved"].splitlines(keepends=True)
    _, mine = user_bodies(user, None)
    # An ID that would have been written but is missing from the block was
    # removed there (or its toggle-off was interrupted before the state write).
    for cid in list(on):
        entry = byid.get(cid)
        if (entry and cid not in kept and not (on[cid][1] and on[cid][0] != entry["h8"])
                and entry["body"] not in mine):
            del on[cid]
            turned_off += 1
    c["adopted"] = (turned_on, turned_off, len(moved))


def mark_error(title, reason):
    try:
        err = cheat_aux(title, ".err")
        err.parent.mkdir(parents=True, exist_ok=True)
        err.write_text("sync-error %s %s\n" % (reason, time.strftime("%Y-%m-%d")))
    except (OSError, ValueError):
        pass


def error_reason(e):
    reason = str(e)
    return reason if reason in REASONS else "space" if getattr(e, "errno", 0) == 28 else "storage"


def commit(c, feature_on, create=False):
    """compose(): rewrite the block from the state, file first and state second (6.4)."""
    try:
        return compose(c, feature_on, create)
    except (ValueError, OSError) as e:
        mark_error(c["title"], error_reason(e))
        raise


def compose(c, feature_on, create):
    lines, rng, on, data = c["lines"], c["rng"], c["on"], c["data"]
    eol = b"\r\n" if data and b"\r\n" in data else b"\n"
    user = b"".join(lines) if rng is None else b"".join(lines[:rng[0]] + lines[rng[1]+1:])
    if user and not user.endswith(b"\n"):
        user += eol
    user += c["moved"]
    _, mine_bodies = user_bodies(user.splitlines(keepends=True), None)
    entries, gone, changed, mine = [], 0, 0, 0
    for cid, st in on.items():
        if cid not in c["byid"]:
            gone += 1
            st[1] = True
    for e in c["entries"]:
        st = on.get(e["id"])
        if not st:
            continue
        if st[0] != e["h8"]:
            changed += 1
            if st[1]:
                continue  # back from "gone" with other code: never turned on silently
        st[1] = False
        if e["body"] in mine_bodies:
            mine += 1
        elif feature_on:
            entries.append(e)
    block = b""
    if entries:
        rows = ["*peel-db begin %s %d" % (c["dbver"], len(entries))]
        for e in entries:
            rows += ["[" + e["name"] + "]", "*peel-db id=" + e["id"], "*citra_enabled", *e["code"]]
        rows.append("*peel-db end")
        block = b"".join(row.encode() + eol for row in rows)
    new = user + block
    require(len(new) <= CHEAT_LIMIT, "limit")
    try:
        if data is not None:
            cheat_sections(data)
        strict = True
    except ValueError:
        strict = False  # a lenient user file stays as lenient as it was
    if strict:
        try:
            cheat_sections(new)
        except ValueError:
            raise ValueError("limit") from None
    state = state_bytes(c["dbver"], hashlib.sha256(block).hexdigest() if block else "-", on)
    keep = (c["sdata"] is not None or create or c["adopted"]) and state != c["sdata"]
    if keep and not feature_on:
        # Switch off: drop the block hash first. A crash before the file write then
        # keeps the choices (the block is adopted as it is) instead of reading the
        # missing block as "all turned off" at the next run.
        save_file(c["spath"], c["sdata"], state, STATE_LIMIT)
        c["sdata"], keep = state, False
    wrote = int(new != (data or b""))
    if wrote and not new:
        # The file held only our block.
        require(read_cheats(c["path"]) == data, "changed")
        c["path"].unlink()
        sync_dir(c["path"].parent)
    elif wrote:
        save_codes(c["path"], data, new)
    if keep:
        save_file(c["spath"], c["sdata"], state, STATE_LIMIT)
    cheat_aux(c["title"], ".err").unlink(missing_ok=True)
    return len(entries), wrote, gone, changed, mine


def strip_builtin(title):
    """Switch off with a broken file: disable only sections carrying a *peel-db id line."""
    try:
        path = cheat_file(title)
        data = read_cheats(path)
        lines = data.splitlines(keepends=True)
        # Only inside the block. A section moved out by hand is the user's, id line or not.
        try:
            rng = split_block(lines)
            lo, hi = (rng[0]+1, rng[1]) if rng else (0, 0)
        except ValueError:
            marks = [i for i, l in enumerate(lines) if l.strip().startswith(b"*peel-db begin ")]
            ends = [i for i, l in enumerate(lines) if l.strip() == b"*peel-db end"]
            lo, hi = (marks[0]+1 if marks else 0), (ends[-1] if ends and (not marks or ends[-1] > marks[0]) else len(lines))
        drop = {i for s in sections(lines, lo, hi) if s["id"]
                for i in s["lines"] if lines[i].strip() == b"*citra_enabled"}
        if drop:
            save_codes(path, data, b"".join(l for i, l in enumerate(lines) if i not in drop))
    except (ValueError, OSError):
        pass


def view_hash(c):
    return hashlib.sha256((c["data"] or b"") + b"\0" + (c["sdata"] or b"")).hexdigest()


def title_version(title, tmdmap):
    """(raw update TMD version or "-", mapped game version or "-") (3.4)."""
    try:
        update = installed(title.lower())[1]
    except Exception:
        update = "-"
    return update, tmdmap.get("0" if update == "-" else update, "-")


def warn_code(e, update, version):
    if "u" in e["flags"] and update == "-":
        return "2"
    if e["ver"] == "-":
        return "0"
    if version != "-":
        return "1" if e["ver"] != version else "0"
    return "1h" if update != "-" else "3"


def db_filter(spec):
    if spec in ("-", ""):
        return "all", ""
    found = re.fullmatch(r"c=([a-z]*);q=([^;]{0,32})", spec)
    require(found and (found[1] or "all") in DB_CATS)
    return found[1] or "all", search_key(found[2])


def db_rows(c, spec):
    cat, query = db_filter(spec)
    return cat, [e for e in c["entries"]
                 if (cat == "all" or e["cat"] == cat or (cat == "keys" and "b" in e["flags"]))
                 and (not query or query in search_key(e["name"]))]


def active(c, e):
    st = c["on"].get(e["id"])
    return bool(st) and not (st[1] and st[0] != e["h8"])


def db_list(c, spec, offset):
    cat, rows = db_rows(c, spec)
    require(offset >= 0)
    offset = min(offset // CHEAT_PAGE * CHEAT_PAGE, max(0, (len(rows)-1) // CHEAT_PAGE * CHEAT_PAGE))
    update, version = title_version(c["title"], c["tmdmap"])
    entries, on = c["entries"], c["on"]
    gone = sum(cid not in c["byid"] for cid in on)
    changed = sum(e["id"] in on and on[e["id"]][0] != e["h8"] for e in entries)
    emit("dbcheats", len(rows), sum(active(c, e) for e in entries), offset, view_hash(c), c["dbver"],
         len(entries), version, gone, cat, changed, update)
    counts = [len(entries)] + [sum(e["cat"] == k if k != "keys" else "b" in e["flags"] for e in entries)
                               for k in DB_CATS[1:]]
    emit("cats", *("%s:%d" % (k, n) for k, n in zip(DB_CATS, counts) if n or k == "all"))
    every, _ = user_bodies(c["lines"], c["rng"])
    for e in rows[offset:offset+CHEAT_PAGE]:
        flags = e["flags"] + ("m" if e["body"] in every else "") + \
            ("c" if e["id"] in on and on[e["id"]][0] != e["h8"] else "")
        emit(int(active(c, e)), len(e["code"]), e["S"], e["ver"], flags or "-",
             warn_code(e, update, version), e["id"], e["cat"], e["name"][:120])


def adopted_note(counts):
    # The UI shows S30 once after a change that took over outside edits.
    if counts and any(counts):
        emit("adopted", *counts)


def db_action(op, title, key, slot, spec, expected):
    if op == "dbkeys":
        from collections import Counter
        counts = Counter(ch for e in db_title(title)[2] for ch in search_key(e["name"]) if ord(ch) >= 128)
        emit("keys", "".join(sorted(counts, key=lambda ch: (-counts[ch], ord(ch)))[:256]) or "-")
        return
    if op == "cheat-sync":
        require(key in ("on", "off"))
        try:
            c = cheat_load(title)
            result = commit(c, key == "on")
        except (ValueError, OSError) as e:
            if key == "off":
                strip_builtin(title)
            mark_error(title, error_reason(e))
            raise
        emit("synced", *result, *(("adopted",) + c["adopted"] if c["adopted"] else ()))
        return
    c = cheat_load(title) if op == "dbcheats" else load_marked(title)
    if op == "dbcheats":
        db_list(c, spec, slot)
        return
    note = None
    require(view_hash(c) == expected, "changed")
    offset = slot
    if op == "dbcheat-toggle":
        _, rows = db_rows(c, spec)
        require(0 <= slot < len(rows) and rows[slot]["id"] == key, "changed")
        e = rows[slot]
        if active(c, e):
            del c["on"][key]
        else:
            _, mine = user_bodies(c["lines"], c["rng"])
            require(e["body"] not in mine, "inmine")
            others = [x for x in c["entries"] if x["id"] != key and active(c, x)]
            require(len(c["on"]) - (key in c["on"]) < DB_ON_LIMIT and
                    sum(x["cost"] for x in others) + e["cost"] <= DB_COST_LIMIT, "limit")
            c["on"][key] = [e["h8"], False]
        commit(c, True, True)
        note = c["adopted"]
    elif op == "dbcheat-ack":
        e, st = c["byid"].get(key), c["on"].get(key)
        if e and st and not st[1] and st[0] != e["h8"]:
            st[0] = e["h8"]
            if c["adopted"]:
                commit(c, True, True)
                note = c["adopted"]
            else:
                # Only the stored hash changes. The block stays as it is.
                _, sblock, _ = parse_state(c["sdata"])
                save_file(c["spath"], c["sdata"], state_bytes(c["dbver"], sblock, c["on"]), STATE_LIMIT)
    else:
        require(op == "dbcheats-off")
        c["on"].clear()
        commit(c, True, True)
        note = c["adopted"]
    db_list(cheat_load(title), spec, offset)
    adopted_note(note)


def load_marked(title):
    try:
        return cheat_load(title)
    except ValueError as e:
        if str(e) == "managed":
            mark_error(title, "managed")
        raise


def adopt_first(title, data):
    """My ops take over a block changed outside Peel before touching the file. (data, adopted counts)"""
    if split_block(data.splitlines(keepends=True)) is None:
        return data, None
    try:
        c = cheat_load(title)
    except ValueError as e:
        # The cheat file was checked above, so "managed" here is an unreadable state file.
        # My ops never touch block bytes: they keep working without the DB or the state.
        if str(e) in ("db", "managed"):
            return data, None
        raise
    require(c["data"] == data, "changed")
    if not c["adopted"]:
        return data, None
    commit(c, True, True)
    return (read_cheats(c["path"]) if os.path.lexists(c["path"]) else b""), c["adopted"]


def user_groups(data):
    rng = split_block(data.splitlines(keepends=True))
    lines, groups = cheat_sections(data)
    return lines, rng, [g for g in groups if outside(rng, g[0])]


def cheat_open(title, tab):
    require(tab in ("my", "db", "-"))
    path = cheat_file(title)
    try:
        recover(path, CHEAT_LIMIT, valid_cheats)
        mine = len(user_groups(read_cheats(path))[2]) if os.path.lexists(path) else 0
    except ValueError:
        mine = 0  # the My tab shows its error view
    try:
        db = db_title(title)
    except ValueError:
        db = None
    version = title_version(title, db[1])[1] if db else "-"
    err = "-"
    try:
        marker = cheat_aux(title, ".err")
        if marker.is_file():
            found = re.match(r"sync-error ([a-z]{1,16}) ", read_limited(marker, 256).decode("ascii", "replace"))
            err = found[1] if found else "storage"
    except (ValueError, OSError):
        pass
    count = len(db[2]) if db else 0
    if tab == "-":
        tab = "my" if mine or not count else "db"
    emit("open", mine, count, db[0] if db else "-", version, err, tab)
    try:
        if tab == "my":
            cheat_action("cheats", title, 0, "")
        else:
            db_list(cheat_load(title, db), "-", 0)
    except (ValueError, OSError, struct.error) as e:
        emit("error", error_reason(e))


def add_cheat(title, index, payload, expected):
    path = cheat_file(title)
    recover(path, CHEAT_LIMIT, valid_cheats)
    original = read_cheats(path) if os.path.lexists(path) else None
    data = original or b""
    require(expected == ("-" if original is None else hashlib.sha256(data).hexdigest()), "changed")
    note = None
    if original is not None:
        data, note = adopt_first(title, data)
        original = data if os.path.lexists(path) else None
    lines, rng, groups = user_groups(data)
    require(index == len(groups) and index < 4096, "changed")
    name, sep, code = payload.partition(":")
    require(sep and re.fullmatch(r"[A-Za-z0-9 _-]{1,32}", name) and name.strip())
    require(re.fullmatch(r"(?:[0-9A-Fa-f]{16}){1,128}", code))
    label = " ".join(name.split())
    require(all(g[1].casefold() != label.casefold() for g in groups), "duplicate")
    rows = [code[i:i+8]+" "+code[i+8:i+16] for i in range(0,len(code),16)]
    eol = "\r\n" if b"\r\n" in data else "\n"
    # New codes stay disabled until the user toggles them on.
    tail = eol.join(["["+label+"]", *rows, ""]).encode("ascii")
    if rng:
        # Keep the managed block last. The bytes before it end with a line break.
        head = b"".join(lines[:rng[0]])
        updated = head + tail + data[len(head):]
        at = len(head.splitlines())
    else:
        updated = data + (eol.encode() if data and not data.endswith(b"\n") else b"") + tail
        at = len(updated.splitlines()) - len(rows) - 1
    _, _, parsed = user_groups(updated)
    added = [g for g in parsed if g[0] == at]
    require(len(parsed)==index+1 and added and not added[0][2] and added[0][3]==len(rows))
    save_codes(path, original, updated)
    cheat_action("cheats", title, index, "")
    adopted_note(note)


def cheat_action(op, title, index, expected):
    path = cheat_file(title)
    recover(path, CHEAT_LIMIT, valid_cheats)
    if op == "cheats" and not os.path.lexists(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        emit("cheats", 0, 0, 0, "-", path)
        return
    data = read_cheats(path)
    if op != "cheats":
        require(hashlib.sha256(data).hexdigest() == expected, "changed")
        data, note = adopt_first(title, data)
    lines, rng, groups = user_groups(data)
    require(0 <= index < max(1, len(groups)))
    if op != "cheats":
        require(groups, "changed")
        disabled = set()
        for j, (start, _, marks, _) in enumerate(groups):
            if op == "cheats-off" or j == index:
                disabled.update(marks)
                if op == "cheat-toggle" and not marks:
                    eol = b"\r\n" if lines[start].endswith(b"\r\n") else b"\n"
                    lines[start] += b"*citra_enabled" + eol
        updated = b"".join(line for j, line in enumerate(lines) if j not in disabled)
        require(len(updated) <= CHEAT_LIMIT)
        if updated != data:
            save_codes(path, data, updated)
        data = updated
        _, _, groups = user_groups(data)
    offset = index // CHEAT_PAGE * CHEAT_PAGE
    emit("cheats", len(groups), sum(bool(g[2]) for g in groups), offset,
         hashlib.sha256(data).hexdigest(), path)
    for _, name, marks, count in groups[offset:offset+CHEAT_PAGE]:
        emit(int(bool(marks)), count, name)
    if op != "cheats":
        adopted_note(note)


def exit_summary(path, pid):
    # Never include the path, title ID or untrusted strings from the record.
    with Path(path).open("rb") as f:
        head = f.read(64)
    if len(head) < 32:
        return
    size, v, magic, owner, phase, category, status, count = struct.unpack_from("<6IiI", head)
    if (size >= 32 and v==1 and magic==0x584c4550 and owner==pid and
            1<=phase<=5 and category<=6):
        emit(f"[core-exit] phase={phase} category={category} status={status} events={count}")
        # r30 reuses the reserved word at byte 60. Ignore old and unknown records.
        if category==2 and size>=64 and len(head)==64:
            diag=struct.unpack_from("<I",head,60)[0]
            stage=diag&255
            if 1<=stage<=8:
                emit(f"[load-check] stage={stage} plain={(diag>>8)&1} errno={(diag>>16)&255}")


def main(args):
    if args == ["retain"]:
        retain_interrupted()
        return
    if len(args)==4 and args[0]=="oom-check":
        if oom_victim(sys.stdin, int(args[1]), float(args[2]), float(args[3])):
            print("[kernel] oom_victim=1")
        return
    if len(args)==3 and args[0]=="native-fault":
        native_fault(args[1],int(args[2]))
        return
    if len(args)==3 and args[0]=="exit-record":
        exit_summary(args[1],int(args[2]))
        return
    op, title, key, slot, path, expected = args
    if op in ("contents", "uninstall"):
        manage_content(op, title, int(slot), expected)
    elif op in ("trash-move", "trash-list", "trash-restore", "trash-erase"):
        trash_action(op, title, key, int(slot), path, expected)
    elif op == "cheat-add":
        add_cheat(title, int(slot), path, expected)
    elif op in ("cheats", "cheat-toggle", "cheats-off"):
        cheat_action(op, title, int(slot), expected)
    elif op == "cheat-open":
        cheat_open(title, key)
    elif op in ("dbcheats", "dbcheat-toggle", "dbcheat-ack", "dbcheats-off", "dbkeys", "cheat-sync"):
        db_action(op, title, key, int(slot), path, expected)
    elif op == "opendsp":
        install_dsp()
    elif op == "export":
        diagnostics()
    elif op in ("inspect", "install"):
        describe(Path(path), op=="install", expected)
    elif op == "titles":
        require(re.fullmatch(r"00040000[0-9a-f]{8}",title.lower()))
        emit("titles", *installed(title.lower()))
    else:
        save_action(op, title, key, int(slot), expected, path)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, struct.error, shutil.Error) as e:
        emit("error", error_reason(e))
        sys.exit(1)
