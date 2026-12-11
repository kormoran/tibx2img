"""Legge i parametri NTFS delle partizioni dell'immagine e verifica i record MFT."""
import os
import struct
import sys

img = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\m.soricetti\Documents\GitHub\tibxout\FUJITSU_MHW2060AT.img"
size = os.path.getsize(img)
f = open(img, "rb")
f.seek(0)
mbr = f.read(512)

parts = []
for i in range(4):
    off = 446 + i * 16
    ptype = mbr[off + 4]
    lba, count = struct.unpack_from("<II", mbr, off + 8)
    if ptype and count:
        parts.append((i, lba, count))

print(f"immagine: {img} ({size} byte)\n")

for i, lba, count in parts:
    base = lba * 512
    f.seek(base)
    vbr = f.read(512)
    bps = struct.unpack_from("<H", vbr, 0x0B)[0]
    spc = vbr[0x0D]
    total = struct.unpack_from("<Q", vbr, 0x28)[0]
    mft_lcn = struct.unpack_from("<Q", vbr, 0x30)[0]
    mftmirr = struct.unpack_from("<Q", vbr, 0x38)[0]
    clusters_per_rec = struct.unpack_from("<b", vbr, 0x40)[0]
    rec_size = (1 << (-clusters_per_rec)) if clusters_per_rec < 0 else clusters_per_rec * (spc * bps)

    print(f"partizione {i}: LBA {lba} ({count} settori, {count*512/1e9:.2f} GB)")
    print(f"  bytes/settore   {bps}")
    print(f"  settori/cluster {spc}")
    print(f"  settori totali  {total} ({total*bps/1e9:.2f} GB)")
    print(f"  MFT LCN         {mft_lcn}  -> offset {base + mft_lcn*spc*bps:#x}")
    print(f"  record size     {rec_size} byte")

    if bps not in (512, 4096) or spc == 0:
        print("  ATTENZIONE: parametri BPB implausibili")
        print()
        continue

    for label, lcn in (("$MFT", mft_lcn), ("$MFTMirr", mftmirr)):
        off = base + lcn * spc * bps
        if off + 48 > size:
            print(f"  {label}: fuori dall'immagine")
            continue
        f.seek(off)
        rec = f.read(48)
        magic = rec[:4]
        usa_off = struct.unpack_from("<H", rec, 4)[0]
        usa_cnt = struct.unpack_from("<H", rec, 6)[0]
        ok = magic == b"FILE"
        print(f"  {label}: magic={magic!r} usa_off={usa_off} usa_count={usa_cnt} -> {'OK' if ok else 'NON VALIDO'}")

    # prova a elencare il primo file nel record 0 ($MFT stesso) tramite attributo FILE_NAME
    off = base + mft_lcn * spc * bps
    f.seek(off)
    rec = f.read(rec_size)
    if rec[:4] == b"FILE":
        attr_off = struct.unpack_from("<H", rec, 20)[0]
        p = attr_off
        names = []
        while p + 8 < len(rec):
            atype = struct.unpack_from("<I", rec, p)[0]
            if atype == 0xFFFFFFFF:
                break
            alen = struct.unpack_from("<I", rec, p + 4)[0]
            if alen <= 0 or p + alen > len(rec):
                break
            nonres = rec[p + 8]
            if atype == 0x30 and nonres == 0:  # FILE_NAME
                vlen = struct.unpack_from("<I", rec, p + 16)[0]
                voff = struct.unpack_from("<H", rec, p + 20)[0]
                v = rec[p + voff:p + voff + vlen]
                nlen = v[64]
                name = v[66:66 + nlen * 2].decode("utf-16-le", "replace")
                names.append(name)
            p += alen
        print(f"  nomi nel record 0: {names if names else '(nessuno)'}")
    print()
