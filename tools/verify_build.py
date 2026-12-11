#!/usr/bin/env python3
"""verify_build.py - verifica per estensione i byte scritti dal tool C++."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compression import zstd

TIBX = r"C:\Users\m.soricetti\Desktop\DMU50\FUJITSU MHW2060AT 0000.tibx"
REF = r"C:\Users\m.soricetti\Documents\GitHub\tibxout\FUJITSU_MHW2060AT.img"
NEW = r"C:\Users\m.soricetti\Documents\GitHub\tibxout\build\rebuilt.img"
MAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build", "map.json")
SLOT = 4096
HDR = 44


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


extents = scan_extents(TIBX)
mp = {int(k): v for k, v in json.load(open(MAP)).items()}
print(f"ancore: {len(mp)}")

ref = open(REF, "rb")
new = open(NEW, "rb")
ok = bad = 0
bad_list = []

for i, off in sorted(mp.items()):
    u = extents[i][1]
    ref.seek(off)
    a = ref.read(u)
    new.seek(off)
    b = new.read(u)
    if a == b:
        ok += 1
    else:
        bad += 1
        if len(bad_list) < 10:
            bad_list.append((i, off, sum(1 for x, y in zip(a, b) if x != y)))

ref.close()
new.close()

print(f"estensioni verificate: {ok + bad}")
print(f"  byte identici     : {ok}")
print(f"  diversi           : {bad}")
if bad_list:
    print("  primi casi diversi (indice, offset, byte diversi):")
    for i, off, d in bad_list:
        print(f"    #{i} @{off:#x}: {d}")
