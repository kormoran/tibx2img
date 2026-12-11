#!/usr/bin/env python3
"""dump.py - elenca e copia dischi/volumi Windows a livello di settore.

Serve a materializzare in un'immagine raw il disco virtuale creato da Acronis
Tib Mounter dopo il mount di un .tibx.

Uso:
    python dump.py list
    python dump.py dump --disk 3 --out disco.img
    python dump.py dump --volume F --out disco.img
"""

import argparse
import ctypes
import ctypes.wintypes as wt
import os
import sys

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
INVALID_HANDLE = ctypes.c_void_p(-1).value

IOCTL_DISK_GET_LENGTH_INFO = 0x0007405C
IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400

StorageDeviceProperty = 0
PropertyStandardQuery = 0


class STORAGE_PROPERTY_QUERY(ctypes.Structure):
    _fields_ = [("PropertyId", ctypes.c_int),
                ("QueryType", ctypes.c_int),
                ("AdditionalParameters", ctypes.c_byte * 1)]


class STORAGE_DESCRIPTOR_HEADER(ctypes.Structure):
    _fields_ = [("Version", wt.DWORD), ("Size", wt.DWORD)]


def open_device(path):
    h = kernel32.CreateFileW(
        path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
        None, OPEN_EXISTING, 0, None)
    if h == INVALID_HANDLE or h is None:
        return None, ctypes.get_last_error()
    return h, 0


def device_length(h):
    buf = ctypes.c_ulonglong(0)
    ret = wt.DWORD(0)
    ok = kernel32.DeviceIoControl(h, IOCTL_DISK_GET_LENGTH_INFO,
                                  None, 0, ctypes.byref(buf),
                                  ctypes.sizeof(buf), ctypes.byref(ret), None)
    return buf.value if ok else None


def device_desc(h):
    q = STORAGE_PROPERTY_QUERY()
    q.PropertyId = StorageDeviceProperty
    q.QueryType = PropertyStandardQuery
    hdr = STORAGE_DESCRIPTOR_HEADER()
    ret = wt.DWORD(0)
    ok = kernel32.DeviceIoControl(h, IOCTL_STORAGE_QUERY_PROPERTY,
                                  ctypes.byref(q), ctypes.sizeof(q),
                                  ctypes.byref(hdr), ctypes.sizeof(hdr),
                                  ctypes.byref(ret), None)
    if not ok or hdr.Size == 0:
        return None
    buf = ctypes.create_string_buffer(hdr.Size)
    ok = kernel32.DeviceIoControl(h, IOCTL_STORAGE_QUERY_PROPERTY,
                                  ctypes.byref(q), ctypes.sizeof(q),
                                  buf, hdr.Size, ctypes.byref(ret), None)
    if not ok:
        return None
    raw = buf.raw
    # STORAGE_DEVICE_DESCRIPTOR: VendorIdOffset @12, ProductIdOffset @16 (DWORD)
    vendor_off = int.from_bytes(raw[12:16], "little")
    product_off = int.from_bytes(raw[16:20], "little")

    def cstr(off):
        if off <= 0 or off >= len(raw):
            return ""
        end = raw.find(b"\x00", off)
        return raw[off:end].decode("ascii", "replace").strip()

    return cstr(vendor_off), cstr(product_off)


def cmd_list(_args):
    print(f"{'drive':<16} {'size (GB)':>10}  vendor / product")
    for n in range(0, 32):
        path = f"\\\\.\\PhysicalDrive{n}"
        h, err = open_device(path)
        if h is None:
            continue
        try:
            length = device_length(h)
            desc = device_desc(h)
        finally:
            kernel32.CloseHandle(h)
        if length is None:
            continue
        gb = length / (1000 ** 3)
        vp = f"{desc[0]} / {desc[1]}" if desc else "?"
        print(f"PhysicalDrive{n:<2} {gb:10.2f}  {vp}")

    print("\n--- volumi logici ---")
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        path = f"\\\\.\\{letter}:"
        h, err = open_device(path)
        if h is None:
            continue
        length = device_length(h)
        kernel32.CloseHandle(h)
        if length:
            print(f"{letter}:  {length / (1000 ** 3):10.2f} GB")


def list_disks():
    """Restituisce [(n, length, vendor, product)] per i dischi apribili."""
    out = []
    for n in range(0, 32):
        h, err = open_device(f"\\\\.\\PhysicalDrive{n}")
        if h is None:
            continue
        try:
            length = device_length(h)
            desc = device_desc(h)
        finally:
            kernel32.CloseHandle(h)
        if length is None:
            continue
        vendor, product = desc if desc else ("", "")
        out.append((n, length, vendor, product))
    return out


def cmd_auto(args):
    disks = list_disks()
    if not disks:
        print("nessun disco accessibile (serve elevazione?)")
        return 1
    print("dischi visibili:")
    for n, length, vendor, product in disks:
        tag = "  <-- candidato" if "acronis" in (vendor + product).lower() else ""
        print(f"  PhysicalDrive{n:<2} {length/1e9:8.2f} GB  {vendor} / {product}{tag}")

    cands = [d for d in disks if "acronis" in (d[2] + d[3]).lower()]
    if not cands and args.size_gb:
        target = args.size_gb * 1e9
        cands = [min(disks, key=lambda d: abs(d[1] - target))]
    if not cands:
        print("nessun disco Acronis riconosciuto: usa --disk N dopo averlo identificato")
        return 2
    if len(cands) > 1:
        print(f"attenzione: {len(cands)} candidati, uso il primo")

    n = cands[0][0]
    args.disk = n
    args.volume = None
    print(f"\nselezionato PhysicalDrive{n}")
    return cmd_dump(args)


def cmd_dump(args):
    if args.disk is not None:
        src = f"\\\\.\\PhysicalDrive{args.disk}"
    else:
        src = f"\\\\.\\{args.volume.upper().rstrip(':')}:"

    h, err = open_device(src)
    if h is None:
        print(f"impossibile aprire {src}: errore {err}")
        return 1
    try:
        length = device_length(h)
        if length is None:
            print("impossibile leggere la dimensione")
            return 1
        print(f"sorgente : {src}")
        print(f"dimensione: {length} byte ({length / (1000 ** 3):.2f} GB)")
        print(f"destinazione: {args.out}")

        chunk = 4 << 20
        written = 0
        buf = ctypes.create_string_buffer(chunk)
        read = wt.DWORD(0)
        with open(args.out, "wb") as out:
            while written < length:
                want = min(chunk, length - written)
                ok = kernel32.ReadFile(h, buf, want, ctypes.byref(read), None)
                if not ok or read.value == 0:
                    print(f"\nlettura interrotta a {written} byte (errore {ctypes.get_last_error()})")
                    break
                out.write(buf.raw[:read.value])
                written += read.value
                if written % (256 << 20) < chunk:
                    print(f"  {written / (1000 ** 3):.2f} GB", flush=True)
        print(f"completato: {written} byte scritti")
    finally:
        kernel32.CloseHandle(h)
    return 0


def main():
    ap = argparse.ArgumentParser(description="Copia dischi/volumi Windows in immagine raw")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="elenca dischi fisici e volumi")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("dump", help="copia un disco/volume in un file .img")
    p.add_argument("--disk", type=int, help="numero di PhysicalDrive")
    p.add_argument("--volume", help="lettera di unita', es. F")
    p.add_argument("--out", required=True, help="file immagine di destinazione")
    p.set_defaults(func=cmd_dump)

    p = sub.add_parser("auto", help="trova il disco virtuale Acronis e lo copia")
    p.add_argument("--out", required=True, help="file immagine di destinazione")
    p.add_argument("--size-gb", type=float, default=None,
                   help="dimensione attesa in GB, se il vendor non e' riconoscibile")
    p.set_defaults(func=cmd_auto, disk=None, volume=None)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
