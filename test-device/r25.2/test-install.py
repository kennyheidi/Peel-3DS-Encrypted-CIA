#!/usr/bin/env python3
"""Run synthetic installer and library checks on ARM64 or under qemu-user."""
import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent / "cia/test"))
import cia_gen as g

app = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location("manage", app / "manage.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
data = g.files()
bad = bytearray(data["dlc-full"][0])
at = g.align(0x2020) + g.align(0xa00)
bad[at:at+4] = bytes(4)
data["invalid-ticket"] = bad, {}
with tempfile.TemporaryDirectory() as tmp:
    m.ROOT = root = Path(tmp).resolve()
    m.LEGACY = root / "absent"
    (root / "save").mkdir()
    os.environ["PEEL_SAVE"] = str(root / "save")
    os.environ["PEEL_CORE"] = str(app / "runtime/azahar_libretro.so")
    m.INSTALLER = app / "runtime/peel-cia"
    if os.environ.get("QEMU"):
        runner = root / "runner"
        runner.write_text("#!/bin/sh\nexec qemu-aarch64 -L /usr/aarch64-linux-gnu " +
                          shlex.quote(str(m.INSTALLER)) + ' "$@"\n')
        runner.chmod(0o700)
        m.INSTALLER = runner

    def check(code, *args):
        p = subprocess.run([m.INSTALLER, *args], capture_output=True, timeout=45)
        assert p.returncode == code, (args, p.returncode, p.stdout[-240:], p.stderr[-240:])

    records = []
    m.emit = lambda *row: records.append(row)
    for name, code in [("encrypted-title-key", 5), ("encrypted-ncch", 6),
                       ("encrypted-ncch-second", 6), ("invalid-ticket", 7),
                       ("system", 7), ("app-v16", 0), ("bad-hash", 11),
                       ("update", 0), ("dlc-full", 0),
                       ("encrypted-title-only", 5), ("encrypted-ncch-v0", 6),
                       ("encrypted-ncch-v1", 6), ("encrypted-ncch-v2", 6),
                       ("encrypted-combined", 5), ("encrypted-dlc", 5),
                       ("encrypted-seed-absent", 6), ("encrypted-unknown-slot", 7),
                       ("encrypted-bad-version", 7), ("encrypted-wild-exefs", 7),
                       ("encrypted-bad-hash", 6), ("encrypted-title-bad-ticket", 5),
                       ("encrypted-title-wrong-key", 5)]:
        path = root / (name + ".cia")
        path.write_bytes(data[name][0])
        if code:
            check(code, "install", path)
        if name == "system":
            try:
                m.package(path)
            except ValueError as e:
                assert str(e) == "unsupported"
            else:
                raise AssertionError(name)
        else:
            m.describe(path)
            row = records[-1]
            assert row[6] == {5:"encrypted_tmd", 6:"encrypted_ncch", 7:"unsupported"}.get(code, "ready"), row
            if code in (5, 6):
                try:
                    m.describe(path, True, f"{row[1]}-{row[2]}-{row[4]}")
                except ValueError as e:
                    assert str(e) == row[6], (name, e)
                else:
                    raise AssertionError(name)
            if code in (0, 11):
                try:
                    m.describe(path, True, f"{row[1]}-{row[2]}-{row[4]}")
                    assert code == 0 and records[-1] == ("installed",), records[-1]
                except ValueError as e:
                    assert code == 11 and str(e) == "hash", e
                assert m.installed(row[1])[0] == "16"
        print("PASS", name, code, flush=True)
    fixed = root / "encrypted-ncch-fixed.cia"
    fixed.write_bytes(data["encrypted-ncch-fixed"][0])
    check(0, "inspect", fixed)
    m.describe(fixed)
    fixed_row = records[-1]
    assert fixed_row[6] == "ready", fixed_row
    base_tid = m.package(root/"app-v16.cia")[0]
    check(64, "install", "--no-verify", root/"bad-hash.cia")
    check(0, "recover")
    assert m.installed(base_tid) == ["16", "1040", "0"]
    print("PASS hash override refused, rollback, recovery, installed versions")
    records.clear()
    m.main(["contents","","","0","",""])
    assert records[0] == ("contents",3,0), records
    entries = records[1:]
    assert [e[1] for e in entries] == ["game","update","dlc"]
    tid = entries[0][0]
    saved = m.titles()/tid[:8]/tid[8:]/"data"/"save.bin"
    state = root/"states/r24u"/"slot1"
    for file in (saved, state):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"keep")
    for ident, token in ((tid,"bad"), ("../",entries[0][4]), (tid,entries[1][4])):
        try:
            m.main(["uninstall",ident,"","0","",token])
        except ValueError as exc:
            assert str(exc)=="changed"
        else:
            raise AssertionError(ident)
    versions = ["16","1040","0"]
    for i, entry in enumerate(entries):
        assert m.installed(tid)==versions
        current = m.content_rows()[0]
        assert current[0] == entry[0]
        m.main(["uninstall",current[0],"","0","",current[4]])
        versions[i] = "-"
        assert m.installed(tid)==versions
        assert saved.read_bytes()==state.read_bytes()==b"keep"
        for name in ("app-v16","update","dlc-full"):
            assert (root/(name+".cia")).read_bytes()==data[name][0]
    assert not m.content_rows()
    print("PASS separate removal, stale/wrong selection refused, saves/states/CIAs preserved")

    # Runtime-only keys, never part of the app or repository. All values are synthetic.
    sysdata = root / "save/Azahar/sysdata"
    def use_keys(omit=(), seed=True):
        sysdata.mkdir(parents=True, exist_ok=True)
        (sysdata / "keys.txt").write_text(g.keys_txt(omit=omit))
        seeddb = sysdata / "seeddb.bin"
        if seed:
            seeddb.write_bytes(g.seeddb([(g.SEED_TITLE, g.SEED)]))
        elif seeddb.exists():
            seeddb.unlink()
    def write_cia(name):
        path = root / (name + ".cia")
        path.write_bytes(data[name][0])
        return path
    def content_for(name):
        tid = m.package(root / (name + ".cia"))[0] if (root / (name + ".cia")).exists() else None
        if tid is None:
            write_cia(name)
            tid = m.package(root / (name + ".cia"))[0]
        return tid, m.titles() / tid[:8] / tid[8:] / "content"
    def rejected(code, name, label):
        path = write_cia(name)
        before = path.read_bytes()
        check(code, "inspect", path)
        check(code, "install", path)
        assert path.read_bytes() == before, (name, label)
        tid, folder = content_for(name)
        assert not folder.exists(), (name, label, folder)
        start = len(records)
        m.describe(path)
        row = records[-1]
        reason = {5: "encrypted_tmd", 6: "encrypted_ncch", 7: "unsupported"}[code]
        assert row[6] == reason, (name, label, row)
        if code in (5, 6):
            try:
                m.describe(path, True, f"{row[1]}-{row[2]}-{row[4]}")
            except ValueError as exc:
                assert str(exc) == reason, (name, label, exc)
            else:
                raise AssertionError((name, label, "installed without keys"))

    # Missing individual keys still reject before writing anything, with the right status.
    for name, omit, code in [
        ("encrypted-title-only", ("common0",), 5),
        ("encrypted-title-only", ("slot0x3DKeyX",), 5),
        ("encrypted-title-only", ("generatorConstant",), 5),
        ("encrypted-combined", ("common1",), 5),
        ("encrypted-ncch-v0", ("slot0x2CKeyX",), 6),
        ("encrypted-ncch-v0", ("generatorConstant",), 6),
        ("encrypted-ncch-v1", ("slot0x25KeyX",), 6),
        ("encrypted-ncch-v2", ("slot0x18KeyX",), 6),
    ]:
        use_keys(omit=omit)
        rejected(code, name, omit)
    use_keys(seed=False)
    rejected(6, "encrypted-ncch-v2", "seeddb.bin missing")
    check(0, "inspect", write_cia("encrypted-ncch-v0"))
    print("PASS missing title/NCCH keys and seed reject with 5/6 before writes")

    use_keys()
    for name, code in [("encrypted-title-bad-ticket", 5), ("encrypted-title-wrong-key", 5),
                       ("encrypted-seed-absent", 6), ("encrypted-unknown-slot", 7),
                       ("encrypted-bad-version", 7), ("encrypted-wild-exefs", 7)]:
        rejected(code, name, "with keys")
    print("PASS encrypted ticket/content/slot/version/bounds validation")

    # Keyed installs decode to the same NCCH output as unencrypted packages.
    for name in ["encrypted-title-only", "encrypted-ncch-v0", "encrypted-ncch-v1",
                 "encrypted-ncch-v2", "encrypted-combined", "encrypted-dlc"]:
        path = write_cia(name)
        before = path.read_bytes()
        m.describe(path)
        row = records[-1]
        assert row[6] == "ready", (name, row)
        m.describe(path, True, f"{row[1]}-{row[2]}-{row[4]}")
        assert records[-1] == ("installed",), (name, records[-1])
        tid, folder = content_for(name)
        for rel, expected in g.OUTPUTS[name].items():
            assert (folder / rel).read_bytes() == expected, (name, rel)
        assert path.read_bytes() == before, name
        slot = {"game": 0, "update": 1, "dlc": 2}[row[3]]
        assert m.installed(row[1])[slot] == str(row[2]), (name, m.installed(row[1]))
        print("PASS keyed install", name, flush=True)

    # No key material or key files are copied into installed titles or other card files.
    secrets = [g.TICKET_X, g.GENERATOR, g.SEED, *g.COMMONS, *g.SECURE_X.values()]
    for file in (root / "save").rglob("*"):
        if not file.is_file() or file.is_relative_to(sysdata):
            continue
        assert file.name not in ("keys.txt", "seeddb.bin"), file
        blob = file.read_bytes()
        assert b"generatorConstant" not in blob, file
        for secret in secrets:
            assert secret not in blob, file
            assert secret.hex().encode() not in blob, file

    # TMD hashes still cover the decrypted (pre-NCCH) bytes.
    path = write_cia("encrypted-bad-hash")
    m.describe(path)
    row = records[-1]
    assert row[6] == "ready", row
    try:
        m.describe(path, True, f"{row[1]}-{row[2]}-{row[4]}")
    except ValueError as exc:
        assert str(exc) == "hash", (exc, row)
    else:
        raise AssertionError("encrypted-bad-hash installed")
    check(11, "install", path)
    assert not content_for("encrypted-bad-hash")[1].exists()
    print("PASS keyed hash mismatch stops with 11 and leaves no content")

    # Fixed-key NCCH needs no user keys.
    sysdata.rename(root / "save/Azahar/sysdata-offline")
    path = write_cia("encrypted-ncch-fixed")
    m.describe(path)
    row = records[-1]
    assert row[6] == "ready", row
    m.describe(path, True, f"{row[1]}-{row[2]}-{row[4]}")
    assert records[-1] == ("installed",), records[-1]
    tid, folder = content_for("encrypted-ncch-fixed")
    for rel, expected in g.OUTPUTS["encrypted-ncch-fixed"].items():
        assert (folder / rel).read_bytes() == expected, rel
    print("PASS fixed-key NCCH installs without keys")
