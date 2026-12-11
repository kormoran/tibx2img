"""Confronta firma disco (MBR offset 440) e seriale NTFS delle partizioni."""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vhdx2img as V

results = {}
for tag, path in (("C", r"C:\temp\dmu50.vhdx"), ("D", r"D:\dmu50.vhdx")):
    v = V.VHDX(path)
    b0 = None
    for idx, data in v.block_iter():
        if idx == 0:
            b0 = data
            break
    sig = b0[440:444]
    print(f"{tag}: firma disco MBR @440 = {sig.hex()} ({struct.unpack('<I', sig)[0]:#010x})")

    mbr = b0[:512]
    serials = []
    for i in range(4):
        off = 446 + i * 16
        ptype = mbr[off + 4]
        lba, count = struct.unpack_from("<II", mbr, off + 8)
        if not ptype or not count:
            continue
        base = lba * 512
        blk = base // 4194304
        inner = base % 4194304
        data = None
        for idx, d in v.block_iter():
            if idx == blk:
                data = d
                break
        if data is None:
            serials.append((i, "assente"))
            continue
        vbr = data[inner:inner + 512]
        ser = vbr[0x48:0x50]
        serials.append((i, ser.hex()))
    print(f"   seriali NTFS: {serials}")
    results[tag] = (sig.hex(), serials)
    v.f.close()

print("\nfirma disco identica:", results["C"][0] == results["D"][0])
print("seriali NTFS identici:", results["C"][1] == results["D"][1])
