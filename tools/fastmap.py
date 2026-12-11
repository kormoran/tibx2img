#!/usr/bin/env python3
"""fastmap.py - mappatura rapida: impronta + CRC32 precalcolato per estensione."""

import json
import os
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compression import zstd

TIBX = r"C:\Users\m.soricetti\Desktop\DMU50\FUJITSU MHW2060AT 0000.tibx"
IMG = r"C:\Users\m.soricetti\Documents\GitHub\tibxout\FUJITSU_MHW2060AT.img"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build", "fastmap.json")
SLOT = 4096
HDR = 44
CONT_HDR = 8
WIN = 64
ALIGN = 512
CH = 4 << 20


def scan_extents(path):
    size = os.path.getsize(path)
    out = []
    with open(path, "rb") as f:
        base = 0
        while base < size:
            buf = f.read(16 << 20)
            if not buf:
                break
            start = base // SLOT
            off = 0
            while off + HDR <= len(buf):
                if buf[off + 8:off + 12] == b"SG\x00\x01":
                    out.append((start + off // SLOT,
                                int.from_bytes(buf[off + 0x0c:off + 0x10], "big"),
                                int.from_bytes(buf[off + 0x10:off + 0x14], "big")))
                off += SLOT
            base += len(buf)
    return out


def read_stream(f, slot, length):
    out = bytearray()
    page = slot
    first = True
    while len(out) < length:
        hdr = HDR if first else CONT_HDR
        f.seek(page * SLOT + hdr)
        chunk = f.read(min(SLOT - hdr, length - len(out)))
        if not chunk:
            break
        out += chunk
        page += 1
        first = False
    return bytes(out)


def decode(f, slot, u, c):
    if u == c:
        return read_stream(f, slot, u)
    try:
        return zstd.decompress(read_stream(f, slot, c))
    except Exception:
        return None


def main():
    extents = scan_extents(TIBX)
    n = len(extents)
    print(f"estensioni: {n}", flush=True)

    tib = open(TIBX, "rb")
    meta = {}
    index = {}
    for i in range(n):
        slot, u, c = extents[i]
        if u < WIN:
            continue
        d = decode(tib, slot, u, c)
        if d is None:
            continue
        meta[i] = (u, zlib.crc32(d), d[:WIN])
        index.setdefault(d[:WIN], []).append(i)
    tib.close()
    print(f"con impronta: {len(meta)}", flush=True)

    mapped = {}
    ref = open(IMG, "rb")
    blk = 0
    while True:
        data = ref.read(CH)
        if len(data) < CH:
            break
        if data.count(0) == len(data):
            blk += 1
            continue
        base = blk * CH
        limit = len(data) - WIN
        for off in range(0, limit, ALIGN):
            lst = index.get(data[off:off + WIN])
            if not lst:
                continue
            for i in lst:
                if i in mapped:
                    continue
                u, crc, _ = meta[i]
                pos = base + off
                if len(data) - off >= u:
                    if zlib.crc32(data[off:off + u]) == crc:
                        mapped[i] = pos
                else:
                    ref.seek(pos)
                    if zlib.crc32(ref.read(u)) == crc:
                        mapped[i] = pos
                    ref.seek(base + CH)
        blk += 1
    ref.close()

    print(f"mappate: {len(mapped)} su {n}", flush=True)
    with open(OUT, "w") as f:
        json.dump({str(k): v for k, v in sorted(mapped.items())}, f)
    print(f"salvata in {OUT}", flush=True)

    items = sorted(mapped.items())
    inc = sum(1 for (a, oa), (b, ob) in zip(items, items[1:]) if ob > oa)
    dec = sum(1 for (a, oa), (b, ob) in zip(items, items[1:]) if ob < oa)
    print(f"coppie crescenti: {inc}, decrescenti: {dec}")


if __name__ == "__main__":
    main()
