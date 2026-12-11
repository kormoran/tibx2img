"""Mostra nel dettaglio le differenze tra i blocchi di due VHDX."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vhdx2img as V

a = V.VHDX(sys.argv[1])
b = V.VHDX(sys.argv[2])
bs = a.info["block_size"]
targets = [0, 1, 2, 8, 16, 32, 131, 142, 169, 480, 482, 551]

def get(v, idx):
    data = None
    for i, d in v.block_iter():
        if i == idx:
            return d
    return None

print(f"{'blocco':>6} {'zero A':>7} {'zero B':>7}  primi byte diversi / note")
for idx in targets:
    da = get(a, idx)
    db = get(b, idx)
    if da is None or db is None:
        print(f"{idx:6d}  mancante in {'A' if da is None else 'B'}")
        continue
    za = da.count(0) == len(da)
    zb = db.count(0) == len(db)
    if da == db:
        print(f"{idx:6d}  identici (non dovrebbe accadere)")
        continue
    # trova i range di differenza
    diffs = [i for i in range(bs) if da[i] != db[i]]
    ranges = []
    for x in diffs:
        if ranges and x == ranges[-1][1] + 1:
            ranges[-1][1] = x
        else:
            ranges.append([x, x])
    first = diffs[0]
    print(f"{idx:6d} {str(za):>7} {str(zb):>7}  diff={len(diffs)} byte, primo a +{first:#x} "
          f"A={da[first:first+8].hex()} B={db[first:first+8].hex()}")
    for s, e in ranges[:4]:
        print(f"          range +{s:#x}..+{e:#x} ({e-s+1} byte) "
              f"A={da[s:s+8].hex()} B={db[s:s+8].hex()}")

a.f.close()
b.f.close()
