#!/usr/bin/env python3
"""map2txt.py - converte la mappa JSON nel formato testo del tool C++."""

import json
import os

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build")
src = os.path.join(BASE, "fullmap.json")
dst = os.path.join(BASE, "fullmap.txt")

data = json.load(open(src))
items = sorted(((int(k), v) for k, v in data.items()), key=lambda x: x[0])
with open(dst, "w") as f:
    for idx, off in items:
        f.write(f"{idx} {off}\n")
print(f"scritte {len(items)} righe in {dst}")
print(f"prima: {items[0]}, ultima: {items[-1]}")
