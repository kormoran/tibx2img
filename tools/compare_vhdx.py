"""Confronta due VHDX blocco per blocco (contenuto, non container)."""
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vhdx2img as V

a_path, b_path = sys.argv[1], sys.argv[2]
a = V.VHDX(a_path)
b = V.VHDX(b_path)

for name, v in (("A", a), ("B", b)):
    i = v.info
    print(f"{name}: {os.path.basename(v.path)} virtual={i['virtual_size']} block={i['block_size']} blocchi={i['total_blocks']}")

if a.info["virtual_size"] != b.info["virtual_size"] or a.info["block_size"] != b.info["block_size"]:
    print("ATTENZIONE: geometria diversa, confronto non significativo")
    sys.exit(2)

bs = a.info["block_size"]
n = a.info["total_blocks"]

def block_hashes(v):
    out = {}
    for idx, data in v.block_iter():
        if data is not None:
            out[idx] = hashlib.sha256(data).hexdigest()
    return out

ha = block_hashes(a)
hb = block_hashes(b)
print(f"\nblocchi presenti: A={len(ha)} B={len(hb)}")

only_a = sorted(set(ha) - set(hb))
only_b = sorted(set(hb) - set(ha))
both = sorted(set(ha) & set(hb))
diff = [i for i in both if ha[i] != hb[i]]

print(f"solo in A: {len(only_a)}  solo in B: {len(only_b)}  diversi: {len(diff)}  uguali: {len(both)-len(diff)}")

def ranges(lst):
    out = []
    for x in lst:
        if out and x == out[-1][1] + 1:
            out[-1][1] = x
        else:
            out.append([x, x])
    return out

for label, lst in (("solo A", only_a), ("solo B", only_b), ("diversi", diff)):
    if not lst:
        continue
    print(f"\n{label} ({len(lst)} blocchi) - intervalli:")
    for s, e in ranges(lst)[:15]:
        print(f"  blocchi {s}..{e}  offset {s*bs/1e9:.3f}..{(e+1)*bs/1e9:.3f} GB  ({e-s+1} blocchi)")
    if len(ranges(lst)) > 15:
        print(f"  ... altri {len(ranges(lst))-15} intervalli")

a.f.close()
b.f.close()
