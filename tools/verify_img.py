#!/usr/bin/env python3
"""verify_img.py - controlla che un file .img sia un'immagine disco coerente.

Verifica: firma MBR (0x55AA), tabella delle partizioni, presenza di VBR
riconoscibili (NTFS/FAT) all'inizio di ogni partizione, copertura dello spazio.

Uso: python verify_img.py <immagine.img>
"""

import os
import struct
import sys

PART_TYPES = {
    0x00: "vuota", 0x01: "FAT12", 0x04: "FAT16 <32M", 0x05: "Extended",
    0x06: "FAT16", 0x07: "NTFS/exFAT", 0x0B: "FAT32", 0x0C: "FAT32 LBA",
    0x0E: "FAT16 LBA", 0x0F: "Extended LBA", 0x82: "Linux swap", 0x83: "Linux",
    0xEE: "GPT protective",
}


def vbr_kind(data):
    if len(data) < 512:
        return "?"
    if data[510:512] != b"\x55\xaa":
        return "nessuna firma 55AA"
    if data[3:11] == b"NTFS    ":
        return "NTFS"
    if data[54:62] in (b"FAT16   ", b"FAT32   ", b"FAT     "):
        return "FAT"
    if data[0:2] == b"\xeb" or data[0:1] == b"\xe9":
        return "boot code (filesystem non identificato)"
    return "dati"


def main(path):
    size = os.path.getsize(path)
    print(f"immagine : {path}")
    print(f"dimensione: {size} byte ({size / 1000**3:.2f} GB / {size / 1024**3:.2f} GiB)")

    with open(path, "rb") as f:
        mbr = f.read(512)
        if len(mbr) < 512:
            print("ERRORE: file troppo corto")
            return 1
        if mbr[510:512] != b"\x55\xaa":
            print("ATTENZIONE: firma MBR 0x55AA assente a offset 510")
            print(f"  primi byte: {mbr[:16].hex()}")
        else:
            print("firma MBR : 0x55AA presente")

        entries = []
        for i in range(4):
            off = 446 + i * 16
            status, ptype = mbr[off], mbr[off + 4]
            lba, count = struct.unpack_from("<II", mbr, off + 8)
            entries.append((i, status, ptype, lba, count))

        print("\n#  boot  tipo  inizio(LBA)   settori        dimensione   filesystem")
        end_max = 0
        valid = 0
        for i, status, ptype, lba, count in entries:
            if ptype == 0 or count == 0:
                print(f"{i}  -     0x00  {'-':>10}  {'-':>12}  {'-':>12}   (vuota)")
                continue
            valid += 1
            name = PART_TYPES.get(ptype, f"0x{ptype:02x}")
            nbytes = count * 512
            f.seek(lba * 512)
            kind = vbr_kind(f.read(512))
            boot = "attiva" if status == 0x80 else "-"
            print(f"{i}  {boot:<5} 0x{ptype:02x}  {lba:>10}  {count:>12}  {nbytes/1e9:>9.2f} GB   {name} -> {kind}")
            end_max = max(end_max, (lba + count) * 512)

        print(f"\npartizioni valide : {valid}")
        print(f"ultimo settore    : {end_max} byte ({end_max/1e9:.2f} GB)")
        if end_max > size:
            print("ATTENZIONE: la tabella dichiara più spazio del file (immagine troncata?)")
            return 1
        if size - end_max > 1 << 20:
            print(f"spazio non partizionato in coda: {(size - end_max)/1e6:.1f} MB")
        if valid == 0:
            print("ATTENZIONE: nessuna partizione nella MBR")
            return 1
        print("OK: struttura disco coerente")
        return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
