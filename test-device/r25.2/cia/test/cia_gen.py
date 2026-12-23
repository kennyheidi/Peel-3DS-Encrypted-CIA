#!/usr/bin/env python3
"""Synthetic CIAs without any real content or keys. python3 cia_gen.py OUT_DIR writes a set."""
from functools import lru_cache
import hashlib
import random
import struct
import sys

APP, DEMO, UPDATE, DLC = 0x00040000, 0x00040002, 0x0004000E, 0x0004008C
ENCRYPTED, OPTIONAL = 1, 0x4000
MASK128 = (1 << 128) - 1


def align(n):
    return (n + 63) & ~63


def smdh(names, region=0x7FFFFFFF):
    out = bytearray(0x36C0)
    out[:4] = b"SMDH"
    for slot, name in names.items():
        raw = name.encode("utf-16-le")[:0x80]
        out[8 + slot * 0x200:8 + slot * 0x200 + len(raw)] = raw
    struct.pack_into("<I", out, 0x2018, region)
    return bytes(out)


def ncch(tid, size=0x8000, names=None, product="CTR-P-TEST", crypto=False, executable=True, seed=0,
         magic=b"NCCH"):
    """An NCCH header, an ExeFS with an icon, and noise."""
    out = bytearray(random.Random(f"{tid:x}/{seed}/{size}").randbytes(size))
    head = bytearray(0x200)
    head[0x100:0x104] = magic
    struct.pack_into("<I", head, 0x104, size // 0x200)
    struct.pack_into("<Q", head, 0x118, tid)
    head[0x150:0x150 + len(product)] = product.encode()
    head[0x18C] = 1
    head[0x18D] = 3 if executable else 1
    head[0x18F] = 0 if crypto else 4
    if names is not None:
        icon = smdh(names)
        struct.pack_into("<II", head, 0x1A0, 2, (0x200 + len(icon)) // 0x200)
        exefs = bytearray(0x200)
        struct.pack_into("<8sII", exefs, 0, b"icon", 0, len(icon))
        out[0x400:0x600] = exefs
        out[0x600:0x600 + len(icon)] = icon
    out[:0x200] = head
    return bytes(out)


# ---- Synthetic test keys (never real console keys) ----

def _synthetic(label):
    return hashlib.sha256(b"peel synthetic test key: " + label.encode()).digest()[:16]


GENERATOR = _synthetic("generatorConstant")
TICKET_X = _synthetic("slot0x3DKeyX")
COMMONS = [_synthetic(f"common{i}") for i in range(6)]
SECURE_X = {
    0x2C: _synthetic("slot0x2CKeyX"),
    0x25: _synthetic("slot0x25KeyX"),
    0x18: _synthetic("slot0x18KeyX"),
    0x1B: _synthetic("slot0x1BKeyX"),
}
SECONDARY_SLOT = {0: 0x2C, 1: 0x25, 10: 0x18, 11: 0x1B}
SEED = _synthetic("seed")


def keys_txt(omit=()):
    """The :AES section of keys.txt, with deterministic synthetic keys only."""
    values = {
        "slot0x3DKeyX": TICKET_X,
        "generatorConstant": GENERATOR,
        "slot0x2CKeyX": SECURE_X[0x2C],
        "slot0x25KeyX": SECURE_X[0x25],
        "slot0x18KeyX": SECURE_X[0x18],
        "slot0x1BKeyX": SECURE_X[0x1B],
    }
    for i, key in enumerate(COMMONS):
        values[f"common{i}"] = key
    lines = ["# Synthetic test keys; not real console keys.", ":AES"]
    lines += [f"{name}={value.hex()}" for name, value in values.items() if name not in omit]
    return "\n".join(lines) + "\n"


def seeddb(entries):
    """entries: (title id, 16-byte seed)"""
    out = bytearray(struct.pack("<I", len(entries)) + bytes(12))
    for tid, seed in entries:
        assert len(seed) == 16
        out += struct.pack("<Q", tid) + seed + bytes(8)
    return bytes(out)


# ---- AES-128, CBC and CTR for the encrypted synthetic fixtures ----

def _gmul(a, b):
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        a = ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1
        b >>= 1
    return p


def _inverse(x):
    if x == 0:
        return 0
    result, base, exponent = 1, x, 254
    while exponent:
        if exponent & 1:
            result = _gmul(result, base)
        base = _gmul(base, base)
        exponent >>= 1
    return result


def _make_sbox():
    box = []
    for x in range(256):
        y = _inverse(x)
        s = 0x63
        for shift in range(5):
            s ^= ((y << shift) | (y >> (8 - shift))) & 0xFF
        box.append(s)
    return tuple(box)


SBOX = _make_sbox()
MUL2 = tuple(_gmul(x, 2) for x in range(256))
MUL3 = tuple(_gmul(x, 3) for x in range(256))


@lru_cache(maxsize=64)
def _expand_key(key):
    words = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        temp = words[i - 1][:]
        if i % 4 == 0:
            temp = [SBOX[temp[1]] ^ rcon, SBOX[temp[2]], SBOX[temp[3]], SBOX[temp[0]]]
            rcon = MUL2[rcon]
        words.append([words[i - 4][j] ^ temp[j] for j in range(4)])
    schedule = []
    for r in range(11):
        block = []
        for c in range(4):
            block.extend(words[r * 4 + c])
        schedule.append(tuple(block))
    return tuple(schedule)


def _encrypt_block(key, block):
    schedule = _expand_key(bytes(key))
    s = [block[i] ^ schedule[0][i] for i in range(16)]
    for rnd in range(1, 11):
        t = [SBOX[x] for x in s]
        s = [0] * 16
        for c in range(4):
            base = c * 4
            s[base + 0] = t[((c + 0) % 4) * 4 + 0]
            s[base + 1] = t[((c + 1) % 4) * 4 + 1]
            s[base + 2] = t[((c + 2) % 4) * 4 + 2]
            s[base + 3] = t[((c + 3) % 4) * 4 + 3]
        if rnd != 10:
            for c in range(4):
                i = c * 4
                a0, a1, a2, a3 = s[i:i + 4]
                s[i + 0] = MUL2[a0] ^ MUL3[a1] ^ a2 ^ a3
                s[i + 1] = a0 ^ MUL2[a1] ^ MUL3[a2] ^ a3
                s[i + 2] = a0 ^ a1 ^ MUL2[a2] ^ MUL3[a3]
                s[i + 3] = MUL3[a0] ^ a1 ^ a2 ^ MUL2[a3]
        key_bytes = schedule[rnd]
        s = [s[i] ^ key_bytes[i] for i in range(16)]
    return bytes(s)


def cbc_encrypt(key, iv, data):
    assert len(data) % 16 == 0 and len(iv) == 16
    previous = bytes(iv)
    out = bytearray()
    for pos in range(0, len(data), 16):
        block = bytes(a ^ b for a, b in zip(data[pos:pos + 16], previous))
        previous = _encrypt_block(key, block)
        out += previous
    return bytes(out)


def ctr_crypt(key, ctr, data, start=0):
    skip = start % 16
    counter = (int.from_bytes(ctr, "big") + start // 16) & MASK128
    total = skip + len(data)
    stream = bytearray()
    for _ in range((total + 15) // 16):
        stream += _encrypt_block(key, counter.to_bytes(16, "big"))
        counter = (counter + 1) & MASK128
    return bytes(a ^ b for a, b in zip(data, stream[skip:skip + len(data)]))


def _lrot(value, rotation):
    rotation %= 128
    byte_shift, bit_shift = divmod(rotation, 8)
    return bytes(
        ((value[(i + byte_shift) % 16] << bit_shift) |
         (value[(i + byte_shift + 1) % 16] >> (8 - bit_shift))) & 0xFF
        for i in range(16)
    )


def _add128(a, b):
    out = bytearray(16)
    carry = 0
    for i in range(15, -1, -1):
        total = a[i] + b[i] + carry
        out[i] = total & 0xFF
        carry = total >> 8
    return bytes(out)


def _normal_key(key_x, key_y):
    mixed = bytes(a ^ b for a, b in zip(_lrot(key_x, 2), key_y))
    return _lrot(_add128(mixed, GENERATOR), 87)


def content_ctr(index):
    return bytes((index >> 8, index & 0xFF)) + bytes(14)


# ---- Encrypted synthetic NCCH contents ----

def build_ncch(tid, size=0x8000, names=None, product="CTR-P-TEST", executable=True,
               crypto=True, fixed_key=False, seed_crypto=False, version=0, secondary_slot=0,
               extended=False, romfs=0, extra_sections=(), program_id=None, partition=None,
               romfs_block=None, noise=None):
    """A plaintext NCCH with valid ExeFS bounds, ready to be encrypted in place."""
    required = 0x200 + (0x800 if extended else 0)
    exefs_base = None
    exefs_units = 0
    sections = []
    if names is not None:
        sections.append((b"icon", smdh(names)))
    sections.extend(extra_sections)
    if sections:
        exefs_base = required
        payload = sum((len(data) + 0x1FF) & ~0x1FF for _, data in sections)
        exefs_units = (0x200 + payload) // 0x200
        required = exefs_base + exefs_units * 0x200
    romfs_units = ((romfs + 0x1FF) & ~0x1FF) // 0x200 if romfs else 0
    romfs_base = None
    if romfs_units:
        romfs_base = romfs_block * 0x200 if romfs_block is not None else required
        if romfs_base < required:
            raise ValueError("romfs overlaps the NCCH header sections")
        required = max(required, romfs_base + romfs_units * 0x200)
    if size < required:
        size = (required + 0xFFF) & ~0xFFF
    if noise is None:
        noise = f"{tid:x}/{size}/{version}/{secondary_slot}/{int(extended)}/{romfs}"
    out = bytearray(random.Random(noise).randbytes(size))
    head = bytearray(0x200)
    head[0x100:0x104] = b"NCCH"
    struct.pack_into("<I", head, 0x104, size // 0x200)
    head[0x108:0x110] = partition or bytes.fromhex("0123456789abcdef")
    struct.pack_into("<H", head, 0x112, version)
    struct.pack_into("<Q", head, 0x118, tid if program_id is None else program_id)
    head[0x150:0x150 + len(product)] = product.encode()
    if extended:
        struct.pack_into("<I", head, 0x180, 0x400)
    head[0x18B] = secondary_slot
    head[0x18C] = 1
    head[0x18D] = 3 if executable else 1
    flags = (0 if crypto else 4)
    if fixed_key:
        flags |= 1
    if seed_crypto:
        flags |= 32
    head[0x18F] = flags
    if sections:
        struct.pack_into("<II", head, 0x1A0, exefs_base // 0x200, exefs_units)
        exefs = bytearray(0x200)
        at = 0
        for slot, (name, data) in enumerate(sections):
            if len(name) > 8 or len(data) == 0:
                raise ValueError("bad ExeFS section")
            struct.pack_into("<8sII", exefs, slot * 16, name, at, len(data))
            start = exefs_base + 0x200 + at
            out[start:start + len(data)] = data
            at += (len(data) + 0x1FF) & ~0x1FF
        out[exefs_base:exefs_base + 0x200] = exefs
    if romfs_units:
        struct.pack_into("<II", head, 0x1B0, romfs_base // 0x200, romfs_units)
    out[:0x200] = head
    return bytes(out)


def encrypt_ncch(plain, seed_value=None):
    head = plain[:0x200]
    assert head[0x100:0x104] == b"NCCH"
    flags = head[0x18F]
    if flags & 4:
        return plain
    if flags & 1:
        primary = secondary = bytes(16)
    else:
        primary_y = head[:16]
        secondary_y = primary_y
        if flags & 32:
            if seed_value is None:
                raise ValueError("seed crypto needs a seed")
            secondary_y = hashlib.sha256(primary_y + seed_value).digest()[:16]
        slot_id = SECONDARY_SLOT[head[0x18B]]
        primary = _normal_key(SECURE_X[0x2C], primary_y)
        secondary = _normal_key(SECURE_X[slot_id], secondary_y)
    version = struct.unpack_from("<H", head, 0x112)[0]
    partition = head[0x108:0x110]
    exefs_offset = struct.unpack_from("<I", head, 0x1A0)[0]
    romfs_offset = struct.unpack_from("<I", head, 0x1B0)[0]
    exefs_size = struct.unpack_from("<I", head, 0x1A4)[0]
    romfs_size = struct.unpack_from("<I", head, 0x1B4)[0]
    extended = struct.unpack_from("<I", head, 0x180)[0]
    if version in (0, 2):
        base = bytes(reversed(partition)) + bytes(8)
        exheader_ctr = base[:8] + b"\x01" + bytes(7)
        exefs_ctr = base[:8] + b"\x02" + bytes(7)
        romfs_ctr = base[:8] + b"\x03" + bytes(7)
    elif version == 1:
        base = partition + bytes(8)
        exheader_ctr = base[:12] + struct.pack(">I", 0x200)
        exefs_ctr = base[:12] + struct.pack(">I", exefs_offset * 0x200)
        romfs_ctr = base[:12] + struct.pack(">I", romfs_offset * 0x200)
    else:
        raise ValueError(f"unsupported NCCH version {version}")
    out = bytearray(plain)

    def apply(offset, length, key, ctr, start):
        out[offset:offset + length] = ctr_crypt(
            key, ctr, bytes(out[offset:offset + length]), start)

    if extended:
        apply(0x200, 0x800, primary, exheader_ctr, 0)
    if exefs_size:
        base = exefs_offset * 0x200
        apply(base, 0x200, primary, exefs_ctr, 0)
        for slot in range(8):
            name, offset, length = struct.unpack_from("<8sII", plain, base + slot * 16)
            if length == 0:
                continue
            is_primary = name[:4] == b"icon" or name[:6] == b"banner"
            apply(base + 0x200 + offset, (length + 0x1FF) & ~0x1FF,
                  primary if is_primary else secondary, exefs_ctr, 0x200 + offset)
    if romfs_size:
        base = romfs_offset * 0x200
        apply(base, romfs_size * 0x200, secondary, romfs_ctr, 0)
    return bytes(out)


def expected_ncch(plain):
    out = bytearray(plain)
    out[0x18F] |= 4
    return bytes(out)


def protected(tid, index=0, title_key=None, seed_value=None, **kwargs):
    """Returns (stored blob, TMD digest, expected installed NCCH bytes)."""
    plain = build_ncch(tid, **kwargs)
    encrypted = encrypt_ncch(plain, seed_value)
    digest = hashlib.sha256(encrypted).digest()
    stored = encrypted
    if title_key is not None:
        stored = cbc_encrypt(title_key, content_ctr(index), encrypted)
    return stored, digest, expected_ncch(plain)


def ticket(tid, ticket_id=0x1234, console=0, title_key=None, common_key_index=0):
    body = bytearray(0x164)
    body[:0x1A] = b"Root-CA00000003-XS0000000c"
    body[0x7C] = 1
    if title_key is not None:
        common = _normal_key(TICKET_X, COMMONS[common_key_index])
        iv = struct.pack(">Q", tid) + bytes(8)
        body[0x7F:0x8F] = cbc_encrypt(common, iv, title_key)
    body[0xB1] = common_key_index
    struct.pack_into(">Q", body, 0x90, ticket_id)
    struct.pack_into(">I", body, 0x98, console)
    struct.pack_into(">Q", body, 0x9C, tid)
    index = bytearray(0xAC)
    struct.pack_into(">II", index, 0, 0x00010014, 0xAC)
    return struct.pack(">I", 0x10004) + bytes(0x100) + bytes(0x3C) + bytes(body) + bytes(index)


def tmd(tid, version, chunks):
    """chunks: (id, index, type, size, sha256)"""
    raw = b"".join(struct.pack(">IHHQ", i, n, t, s) + h for i, n, t, s, h in chunks)
    info = bytearray(0x24 * 64)
    struct.pack_into(">HH", info, 0, 0, len(chunks))
    info[4:0x24] = hashlib.sha256(raw).digest()
    body = bytearray(0xC4)
    body[:0x1A] = b"Root-CA00000003-CP0000000b"
    body[0x40] = 1
    struct.pack_into(">Q", body, 0x4C, tid)
    struct.pack_into(">I", body, 0x54, 0x40)
    struct.pack_into(">HHH", body, 0x9C, version, len(chunks), 0)
    body[0xA4:0xC4] = hashlib.sha256(info).digest()
    return struct.pack(">I", 0x10004) + bytes(0x100) + bytes(0x3C) + bytes(body) + bytes(info) + raw


def cia(tid, version, contents, absent=(), tik=None, meta=None, bad_hash=(), index=None,
        digests=None, **header):
    """contents: (id, type, bytes). Returns the file and {content id: sha256} of the present ones."""
    chunks, present, data, hashes = [], bytearray(0x2000), b"", {}
    for pos, (cid, kind, blob) in enumerate(contents):
        n = index[pos] if index else pos
        digest = digests[cid] if digests and cid in digests else hashlib.sha256(blob).digest()
        if pos not in absent:
            present[n >> 3] |= 0x80 >> (n & 7)
            data += blob
            hashes[cid] = digest.hex()
        chunks.append((cid, n, kind, len(blob), bytes(32) if pos in bad_hash else digest))
    raw_tmd = tmd(tid, version, chunks)
    raw_tik = ticket(tid) if tik is None else tik
    cert = bytes(0xA00)
    h = dict(head=0x2020, type=0, version=0, cert=len(cert), tik=len(raw_tik), tmd=len(raw_tmd),
             meta=len(meta or b""), content=len(data))
    h.update(header)
    out = struct.pack("<IHHIIIIQ", h["head"], h["type"], h["version"], h["cert"], h["tik"],
                      h["tmd"], h["meta"], h["content"]) + bytes(present)
    for part in (cert, raw_tik, raw_tmd, data):
        out = out.ljust(align(len(out)), b"\0") + part
    if meta:
        out = out.ljust(align(len(out)), b"\0") + meta
    return out, hashes


LOW = 0x0ABCDE00
NAMES = {0: "テスト", 1: 'Test "Game"\nOne', 7: "시험 게임"}
# Installed content files (relative to content/) expected for the new encrypted fixtures.
OUTPUTS = {}
TID_BASE = 0x0ABCE000


def encrypted_tid(n, group=APP):
    """Test title IDs end in a 0x00 variation byte so the core treats them as SD titles."""
    return group << 32 | (TID_BASE + (n << 8))


SEED_TITLE = encrypted_tid(3)


def _encrypted_files(out, app, dlc):
    def tid(n):
        return encrypted_tid(n)

    def add(name, target, contents, outputs, **kwargs):
        out[name] = cia(target, 1, contents, **kwargs)
        OUTPUTS[name] = outputs

    icon_extra = [(b".code", hashlib.sha256(b"code").digest() * 16)]
    # Title-key CBC only, inner NCCH already plain.
    inner = build_ncch(tid(0), 0x8000, names=NAMES, crypto=False)
    stored, digest = cbc_encrypt(SEED, content_ctr(0), inner), hashlib.sha256(inner).digest()
    add("encrypted-title-only", tid(0),
        [(0, ENCRYPTED, stored)], {"00000000.app": expected_ncch(inner)},
        tik=ticket(tid(0), title_key=SEED, common_key_index=0), digests={0: digest})

    # NCCH v0: ExeFS header, primary icon, secondary section, Secure1.
    blob, digest, plain = protected(
        tid(1), size=0x8000, names=NAMES, extra_sections=icon_extra, version=0,
        secondary_slot=0, product="CTR-P-ENC0", noise="enc-v0")
    add("encrypted-ncch-v0", tid(1), [(0, 0, blob)],
        {"00000000.app": plain}, digests={0: digest})

    # NCCH v1: extended header, icon, RomFS, Secure2.
    blob, digest, plain = protected(
        tid(2), size=0x8000, names=NAMES, extra_sections=icon_extra, version=1,
        secondary_slot=1, extended=True, romfs=0x1000, product="CTR-P-ENC1",
        noise="enc-v1")
    add("encrypted-ncch-v1", tid(2), [(0, 0, blob)],
        {"00000000.app": plain}, digests={0: digest})

    # NCCH v2 with seed crypto and Secure3.
    blob, digest, plain = protected(
        tid(3), size=0x8000, names=NAMES, extra_sections=icon_extra, version=2,
        secondary_slot=10, seed_crypto=True, seed_value=SEED, extended=True,
        romfs=0x800, product="CTR-P-ENC2", noise="enc-v2")
    add("encrypted-ncch-v2", tid(3), [(0, 0, blob)],
        {"00000000.app": plain}, digests={0: digest})

    # Fixed-key NCCH: no user keys are needed.
    blob, digest, plain = protected(
        tid(4), size=0x8000, names=NAMES, extra_sections=icon_extra, version=0,
        fixed_key=True, product="CTR-P-ENCF", noise="enc-fixed")
    add("encrypted-ncch-fixed", tid(4), [(0, 0, blob)],
        {"00000000.app": plain}, digests={0: digest})

    # Combined title-key + NCCH encryption, multi-content, common key slot 1, and a
    # RomFS region that crosses the installer's 256 KiB streaming buffer.
    main_blob, main_digest, main_plain = protected(
        tid(5), index=0, title_key=SEED, seed_value=SEED, size=0x42000, names=NAMES,
        extra_sections=icon_extra, version=0, secondary_slot=0, extended=True,
        romfs=0x2800, romfs_block=0x1FC, product="CTR-P-ENCC", noise="enc-combined-main")
    manual_blob, manual_digest, manual_plain = protected(
        tid(5), index=1, title_key=SEED, size=0x4000,
        extra_sections=[(b".code", b"manual code".ljust(0x800, b"\x5a"))],
        executable=False, version=0, secondary_slot=0, product="CTR-P-ENCC",
        noise="enc-combined-manual")
    add("encrypted-combined", tid(5),
        [(0, ENCRYPTED, main_blob), (1, ENCRYPTED, manual_blob)],
        {"00000000.app": main_plain, "00000001.app": manual_plain},
        tik=ticket(tid(5), title_key=SEED, common_key_index=1),
        digests={0: main_digest, 1: manual_digest})

    # Encrypted DLC: two optional contents, title-key CBC for both contents.
    dlc_tid = encrypted_tid(0x10, DLC)
    d0, d0_hash, d0_plain = protected(
        dlc_tid, index=0, title_key=SEED, size=0x3000,
        extra_sections=[(b".code", b"dlc zero".ljust(0x400, b"\x11"))],
        executable=False, product="CTR-P-ENCD", noise="enc-dlc-0")
    d1, d1_hash, d1_plain = protected(
        dlc_tid, index=1, title_key=SEED, size=0x3000, version=1,
        extra_sections=[(b".code", b"dlc one".ljust(0x400, b"\x22"))],
        executable=False, product="CTR-P-ENCD", noise="enc-dlc-1")
    add("encrypted-dlc", dlc_tid,
        [(0, ENCRYPTED, d0), (1, OPTIONAL | ENCRYPTED, d1)],
        {"00000000/00000000.app": d0_plain, "00000000/00000001.app": d1_plain},
        tik=ticket(dlc_tid, title_key=SEED), digests={0: d0_hash, 1: d1_hash})

    # Seed crypto with a program ID absent from seeddb.bin: 6 even with keys.txt.
    blob, digest, plain = protected(
        tid(6), size=0x4000, names=NAMES, version=0, secondary_slot=0,
        seed_crypto=True, seed_value=SEED, program_id=tid(6) ^ 0x100,
        product="CTR-P-ENCS", noise="enc-seed-absent")
    add("encrypted-seed-absent", tid(6), [(0, 0, blob)],
        {"00000000.app": plain}, digests={0: digest})

    # Malformed encrypted headers.
    blob, digest, _ = protected(
        tid(7), size=0x4000, names=NAMES, version=0, secondary_slot=0,
        product="CTR-P-ENCM", noise="enc-malformed")
    bad = bytearray(blob)
    bad[0x18B] = 5  # unknown secondary key slot
    bad = bytes(bad)
    add("encrypted-unknown-slot", tid(7), [(0, 0, bad)], {},
        digests={0: hashlib.sha256(bad).digest()})
    bad = bytearray(blob)
    struct.pack_into("<H", bad, 0x112, 3)  # unknown NCCH version
    bad = bytes(bad)
    add("encrypted-bad-version", tid(8), [(0, 0, bad)], {},
        digests={0: hashlib.sha256(bad).digest()})
    bad = bytearray(blob)
    struct.pack_into("<II", bad, 0x1A0, 0xFFFFFFFF, 0xFFFFFFFF)  # ExeFS outside content
    bad = bytes(bad)
    add("encrypted-wild-exefs", tid(9), [(0, 0, bad)], {},
        digests={0: hashlib.sha256(bad).digest()})

    # Encrypted content whose TMD hash is wrong: inspect succeeds, install fails 11.
    blob, digest, plain = protected(
        tid(10), size=0x4000, names=NAMES, version=0, secondary_slot=0,
        product="CTR-P-ENCH", noise="enc-bad-hash")
    add("encrypted-bad-hash", tid(10), [(0, 0, blob)],
        {"00000000.app": plain}, digests={0: digest}, bad_hash=[0])

    # A malformed encrypted ticket: no usable title key.
    inner = build_ncch(tid(11), 0x4000, names=NAMES, crypto=False)
    stored = cbc_encrypt(SEED, content_ctr(0), inner)
    add("encrypted-title-bad-ticket", tid(11), [(0, ENCRYPTED, stored)], {},
        tik=b"\xff" * 64, digests={0: hashlib.sha256(inner).digest()})

    # A valid ticket with the wrong title key: the header does not decode to NCCH.
    wrong = _synthetic("wrong-title-key")
    stored = cbc_encrypt(wrong, content_ctr(0), inner)
    add("encrypted-title-wrong-key", tid(12), [(0, ENCRYPTED, stored)], {},
        tik=ticket(tid(12), title_key=SEED), digests={0: hashlib.sha256(inner).digest()})

    # Truncated package containing an encrypted content.
    good = out["encrypted-ncch-v0"][0]
    out["encrypted-truncated"] = (good[:-1], {})


def files(big=0x180000):
    """name: (bytes, hashes)"""
    app, upd, dlc = APP << 32 | LOW, UPDATE << 32 | LOW, DLC << 32 | LOW
    main = lambda seed, size=big, **k: ncch(app, size, NAMES, seed=seed, **k)
    manual = ncch(app, 0x4000, seed="manual", executable=False)
    dlcs = [(i, OPTIONAL if i else 0, ncch(dlc, 0x4000 + 0x200 * i, executable=False, seed=i))
            for i in range(6)]
    new_dlcs = dlcs[:5] + [(5, OPTIONAL, ncch(dlc, 0x4A00, executable=False, seed="other"))] + \
        [(6, OPTIONAL, ncch(dlc, 0x6000, executable=False, seed=6))]
    meta = bytes(0x400) + smdh(NAMES)
    good, good_hash = cia(app, 16, [(0, 0, main(1)), (1, 0, manual)], meta=meta)
    out = {
        "app-v16": (good, good_hash),
        "app-v16-other": cia(app, 16, [(0, 0, main(3)), (1, 0, manual)]),
        # The same content IDs and sizes as v16, other data: the stock installer overwrites in place
        "app-v32": cia(app, 32, [(0, 0, main(2)), (1, 0, manual)], meta=meta),
        "app-v48-ids": cia(app, 48, [(7, 0, main(4)), (9, 0, manual)]),
        # The manual is left out of the file
        "app-v64-no-manual": cia(app, 64, [(0, 0, main(5)), (1, 0, manual)], absent=[1]),
        "app-v96-other-manual": cia(app, 96, [(0, 0, main(5)), (1, 0, ncch(
            app, 0x4000, seed="another", executable=False))], absent=[1]),
        "app-sparse-index": cia(app, 80, [(0, 0, main(6, 0x8000)), (2, 0, manual)], index=[0, 2]),
        "demo": cia(DEMO << 32 | LOW, 1, [(0, 0, ncch(DEMO << 32 | LOW, names=NAMES))]),
        "update": cia(upd, 1040, [(3, 0, ncch(upd, 0x9000, NAMES, seed="u"))]),
        "dlc-full": cia(dlc, 0, dlcs),
        "dlc-partial": cia(dlc, 0, dlcs, absent=[2, 4]),
        "dlc-more": cia(dlc, 16, new_dlcs, absent=[1, 2, 3], tik=ticket(dlc, 0x5678)),
        "dlc-only-3": cia(dlc, 0, dlcs, absent=[0, 1, 2, 4, 5]),
        "dlc-swapped-index": cia(dlc, 0, dlcs, index=[0, 1, 2, 3, 4, 7]),
        "encrypted-title-key": cia(app, 16, [(0, ENCRYPTED, main(1, 0x8000))]),
        "encrypted-ncch": cia(app, 16, [(0, 0, main(1, 0x8000, crypto=True))]),
        "encrypted-ncch-second": cia(app, 16, [(0, 0, main(1, 0x8000)),
                                               (1, 0, ncch(app, 0x4000, crypto=True))]),
        "encrypted-absent": cia(dlc, 0, [dlcs[0], (1, OPTIONAL | ENCRYPTED, dlcs[1][2])],
                                absent=[1]),
        "not-ncch": cia(app, 16, [(0, 0, main(1, 0x8000, magic=b"\0\1\2\3"))]),
        "bad-hash": cia(app, 99, [(0, 0, main(1)), (1, 0, manual)], bad_hash=[1]),
        "system": cia(0x0004001000021000, 1, [(0, 0, ncch(0x0004001000021000))]),
        "twl": cia(0x0004800400001234, 1, [(0, 0, ncch(1))]),
        "nand-variation": cia(app | 2, 1, [(0, 0, ncch(app | 2))]),
        "ticket-other-title": cia(app, 16, [(0, 0, main(1, 0x8000))], tik=ticket(app + 0x100)),
        "ticket-garbage": cia(app, 16, [(0, 0, main(1, 0x8000))], tik=b"\xff" * 64),
        "truncated-1": (good[:-1], {}),
        "truncated-content": (good[:0x40000], {}),
        "truncated-header": (good[:0x1000], {}),
        "truncated-tmd": (good[:0x2E00], {}),
        "empty": (b"", {}),
        "text": (b"not a CIA at all\n" * 1000, {}),
    }
    _encrypted_files(out, app, dlc)
    small = [(0, 0, main(1, 0x8000))]
    plain = cia(app, 16, small)[0]
    out["huge-ticket"] = (patch(plain, 0x0C, "<I", 0xFFFFFFF0), {})
    at = align(0x2020) + align(0xA00) + align(len(ticket(app)))
    body = at + 0x140
    out["huge-cert"] = (patch(plain, 0x08, "<I", 0xFFFFFFFF), {})
    out["huge-tmd"] = (patch(plain, 0x10, "<I", 0xFFFFFFFF), {})
    out["tmd-4mib"] = (patch(plain, 0x10, "<I", 4 << 20), {})
    out["huge-meta"] = (patch(plain, 0x14, "<I", 0xFFFFFFFF), {})
    out["huge-content"] = (patch(plain, 0x18, "<Q", 0xFFFFFFFFFFFFFFF0), {})
    out["zero-content"] = (patch(plain, 0x18, "<Q", 0), {})
    out["count-65535"] = (patch(plain, body + 0x9E, ">H", 65535), {})
    out["count-0"] = (patch(plain, body + 0x9E, ">H", 0), {})
    out["chunk-size-huge"] = (patch(plain, body + 0x9C4 + 8, ">Q", 0xFFFFFFFFFFFFFFFF), {})
    out["chunk-size-huge-both"] = (patch(patch(plain, body + 0x9C4 + 8, ">Q", 1 << 62), 0x18,
                                         "<Q", 1 << 62), {})
    out["chunk-size-0"] = (patch(plain, body + 0x9C4 + 8, ">Q", 0), {})
    out["bad-signature-type"] = (patch(plain, at, ">I", 0x20000), {})
    out["duplicate-id"] = cia(app, 16, [(0, 0, small[0][2]), (0, 0, manual)])
    out["no-content-present"] = cia(app, 16, small, absent=[0], content=0x8000)
    out["exefs-wild"] = cia(app, 16, [(0, 0, wild(small[0][2]))])
    return out


def patch(blob, at, fmt, value):
    out = bytearray(blob)
    struct.pack_into(fmt, out, at, value)
    return bytes(out)


def wild(blob):
    """ExeFS offsets that point outside"""
    return patch(patch(blob, 0x1A0, "<I", 0xFFFFFFFF), 0x1A4, "<I", 0xFFFFFFFF)


if __name__ == "__main__":
    import pathlib
    folder = pathlib.Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for name, (blob, _) in files(int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x180000).items():
        (folder / (name + ".cia")).write_bytes(blob)
