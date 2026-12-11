#!/usr/bin/env python3
"""compare_img.py - confronta l'immagine ricostruita con quella di riferimento."""

import os
import sys

REF = r"C:\Users\m.soricetti\Documents\GitHub\tibxout\FUJITSU_MHW2060AT.img"
NEW = r"C:\Users\m.soricetti\Documents\GitHub\tibxout\build\rebuilt.img"
CH = 4 << 20

if not os.path.exists(NEW):
    print("immagine ricostruita assente")
    sys.exit(1)

size = min(os.path.getsize(REF), os.path.getsize(NEW))
print(f"riferimento: {size} byte")
print(f"ricostruita: {os.path.getsize(NEW)} byte")

ref = open(REF, "rb")
new = open(NEW, "rb")
nblk = size // CH
nonzero = same = diff = 0
diff_bytes = 0
first_diffs = []

for i in range(nblk):
    a = ref.read(CH)
    if len(a) < CH:
        break
    if a.count(0) == len(a):
        continue
    nonzero += 1
    new.seek(i * CH)
    b = new.read(CH)
    if b == a:
        same += 1
    else:
        diff += 1
        d = sum(1 for x, y in zip(a, b) if x != y)
        diff_bytes += d
        if len(first_diffs) < 8:
            first_diffs.append((i * CH, d))

ref.close()
new.close()

print(f"\nblocchi non nulli: {nonzero}")
print(f"  identici       : {same}")
print(f"  diversi        : {diff}")
print(f"  byte diversi   : {diff_bytes}")
if first_diffs:
    print("\nprimi blocchi diversi (offset, byte diversi):")
    for off, d in first_diffs:
        print(f"  {off:#x}  {d}")
