#!/usr/bin/env python3
"""test_vhdx.py - genera un VHDX sintetico e verifica il round-trip con vhdx2img.

Costruisce un VHDX valido (header, region table, metadata, BAT, payload) con
contenuto noto, lo converte con vhdx2img e confronta l'immagine risultante.
"""

import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vhdx2img as V

BLOCK = 1 << 20
VSIZE = 8 * BLOCK
LS = 512
PS = 4096

NPART = 5
ITEMS = [
    (V.ITEM_FILE_PARAMETERS, 8),
    (V.ITEM_VIRTUAL_SIZE, 8),
    (V.ITEM_VIRTUAL_ID, 16),
    (V.ITEM_LOGICAL_SECTOR, 4),
    (V.ITEM_PHYSICAL_SECTOR, 4),
]

# Layout [MS-VHDX]: 0x00000 identificatore, 0x10000 header1, 0x20000 header2,
# 0x30000 region table 1, 0x40000 region table 2, 0x50000 log, poi BAT e metadata.
BAT_OFF = 0x200000
BAT_LEN = 0x40000
META_OFF = 0x300000
META_LEN = 0x10000
PAYLOAD_OFF0 = 0x400000
LOG_OFF = 0x50000
LOG_LEN = 0x100000


def guid_bytes(s):
    d1, d2, d3, d4, d5 = s.split("-")
    return (struct.pack("<IHH", int(d1, 16), int(d2, 16), int(d3, 16))
            + bytes.fromhex(d4) + bytes.fromhex(d5))


def mk_header(seq):
    h = bytearray(4096)
    h[0:4] = b"head"
    struct.pack_into("<Q", h, 8, seq)
    struct.pack_into("<H", h, 64, 0)   # LogVersion
    struct.pack_into("<H", h, 66, 1)   # Version
    struct.pack_into("<I", h, 68, LOG_LEN)
    struct.pack_into("<Q", h, 72, LOG_OFF)
    struct.pack_into("<I", h, 4, 0)
    struct.pack_into("<I", h, 4, V.crc32c(bytes(h)))
    return bytes(h)


def mk_region_table(entries):
    t = bytearray(65536)
    t[0:4] = b"regi"
    struct.pack_into("<I", t, 8, len(entries))
    for i, (guid, off, length, req) in enumerate(entries):
        base = 16 + i * 32
        t[base:base + 16] = guid_bytes(guid)
        struct.pack_into("<QII", t, base + 16, off, length, req)
    struct.pack_into("<I", t, 4, 0)
    struct.pack_into("<I", t, 4, V.crc32c(bytes(t)))
    return bytes(t)


def mk_metadata():
    m = bytearray(META_LEN)
    m[0:8] = b"metadata"
    struct.pack_into("<H", m, 10, len(ITEMS))
    data_off = 32 + 32 * len(ITEMS)
    for i, (guid, size) in enumerate(ITEMS):
        base = 32 + i * 32
        m[base:base + 16] = guid_bytes(guid)
        struct.pack_into("<III", m, base + 16, data_off, size, 1)  # required
        if guid == V.ITEM_FILE_PARAMETERS:
            struct.pack_into("<II", m, data_off, BLOCK, 0)
        elif guid == V.ITEM_VIRTUAL_SIZE:
            struct.pack_into("<Q", m, data_off, VSIZE)
        elif guid == V.ITEM_LOGICAL_SECTOR:
            struct.pack_into("<I", m, data_off, LS)
        elif guid == V.ITEM_PHYSICAL_SECTOR:
            struct.pack_into("<I", m, data_off, PS)
        data_off += (size + 7) & ~7
    return bytes(m)


def build(path, payloads):
    """payloads: lista di bytes per blocco, None = blocco ZERO."""
    blocks_per_chunk = (2 ** 23) * LS // BLOCK
    nblocks = len(payloads)
    assert nblocks <= blocks_per_chunk

    bat_entries = []
    data_off = PAYLOAD_OFF0
    placement = {}
    for i, p in enumerate(payloads):
        if p is None:
            bat_entries.append((V.ZERO, None))
        else:
            bat_entries.append((V.FULLY_PRESENT, data_off))
            placement[i] = data_off
            data_off += BLOCK
    total_chunks = 1
    entries = bytearray()
    for b in range(blocks_per_chunk):
        state, foff = bat_entries[b] if b < len(bat_entries) else (V.NOT_PRESENT, None)
        val = state | (((foff or 0) // (1 << 20)) << 20)
        entries += struct.pack("<Q", val)
    entries += struct.pack("<Q", 0)  # filler del chunk
    entries += b"\x00" * (BAT_LEN - len(entries))

    entries_rt = [
        (V.REGION_BAT, BAT_OFF, BAT_LEN, 1),
        (V.REGION_METADATA, META_OFF, META_LEN, 1),
    ]
    with open(path, "wb") as f:
        f.write(b"vhdxfile" + "roundtrip-test".encode("utf-16-le"))
        f.seek(0x10000)
        f.write(mk_header(1))
        f.seek(0x20000)
        f.write(mk_header(2))
        f.seek(0x30000)
        f.write(mk_region_table(entries_rt))
        f.seek(0x40000)
        f.write(mk_region_table(entries_rt))
        f.seek(BAT_OFF)
        f.write(bytes(entries))
        f.seek(META_OFF)
        f.write(mk_metadata())
        for i, p in enumerate(payloads):
            if p is None:
                continue
            f.seek(placement[i])
            f.write(p)
        f.truncate(data_off)


def main():
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build")
    os.makedirs(base, exist_ok=True)
    tmp = base
    vhdx = os.path.join(tmp, "test_roundtrip.vhdx")
    img = os.path.join(tmp, "test_roundtrip.img")

    payloads = []
    expected = b""
    for i in range(8):
        if i % 3 == 2:
            payloads.append(None)
            expected += b"\x00" * BLOCK
        else:
            data = bytes(((i * 37 + j) & 0xFF) for j in range(BLOCK))
            payloads.append(data)
            expected += data

    build(vhdx, payloads)
    print(f"VHDX sintetico: {vhdx} ({os.path.getsize(vhdx)} byte)")

    v = V.VHDX(vhdx)
    print("header seq:", v.info["header_seq"], "virtual:", v.info["virtual_size"],
          "block:", v.info["block_size"], "blocchi:", v.info["total_blocks"])
    v.f.close()

    rc = V.cmd_convert(vhdx, img, True)
    if rc != 0:
        print("FAIL: conversione fallita")
        return 1

    with open(img, "rb") as f:
        got = f.read()

    print(f"immagine: {len(got)} byte, attesa: {len(expected)} byte")
    if got == expected:
        print("PASS: round-trip identico byte per byte")
        return 0
    for i in range(min(len(got), len(expected))):
        if got[i] != expected[i]:
            print(f"FAIL: primo byte diverso a {i} (0x{got[i]:02x} != 0x{expected[i]:02x})")
            return 1
    print("FAIL: lunghezze diverse")
    return 1


if __name__ == "__main__":
    sys.exit(main())
