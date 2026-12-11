#!/usr/bin/env python3
"""tibx.py - parser sperimentale per contenitori Acronis .tibx.

Implementa il livello *contenitore* (verificato su un campione reale) e tenta
la decodifica dei segmenti dati. Vedi docs/FORMAT_NOTES.md per i dettagli e per
i limiti noti (dizionario zstd non identificato).

Uso:
    python tibx.py info   <file.tibx>
    python tibx.py list   <file.tibx> [n]
    python tibx.py extract <file.tibx> <out.bin>
"""

import argparse
import os
import struct
import sys

try:
    from compression import zstd as _zstd
except ImportError:  # Python < 3.14
    _zstd = None

SLOT = 4096
HDR = 44        # header della prima pagina di un'estensione
CONT_HDR = 8    # header delle pagine di continuazione (tipo + checksum)
TAG_DATA = b"SG\x00\x01"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def read_stream(fh, slot, length):
    """Legge `length` byte di payload saltando l'header di ogni pagina.

    Il payload di un'estensione e' spezzato in pagine da 4096 byte: la prima ha
    un header di 44 byte, le successive di 8. Capacita' utile: 4052 e 4088 byte.
    """
    out = bytearray()
    page = slot
    first = True
    while len(out) < length:
        hdr = HDR if first else CONT_HDR
        cap = SLOT - hdr
        fh.seek(page * SLOT + hdr)
        chunk = fh.read(min(cap, length - len(out)))
        if not chunk:
            break
        out += chunk
        page += 1
        first = False
    return bytes(out)


def read_header(fh, slot):
    fh.seek(slot * SLOT)
    raw = fh.read(HDR)
    if len(raw) < HDR:
        return None
    return {
        "slot": slot,
        "type": struct.unpack_from(">H", raw, 0)[0],
        "crc": struct.unpack_from(">I", raw, 4)[0],
        "tag": raw[8:12],
        "u": struct.unpack_from(">I", raw, 0x0C)[0],
        "c": struct.unpack_from(">I", raw, 0x10)[0],
        "flags": struct.unpack_from(">I", raw, 0x18)[0],
    }


def scan_extents(path):
    """Restituisce la lista dei segmenti dati, in ordine fisico."""
    size = os.path.getsize(path)
    nslots = size // SLOT
    out = []
    with open(path, "rb") as fh:
        base = 0
        while base < nslots * SLOT:
            buf = fh.read(16 << 20)
            if not buf:
                break
            start = base // SLOT
            off = 0
            while off + HDR <= len(buf):
                if buf[off + 8:off + 12] == TAG_DATA:
                    out.append({
                        "slot": start + off // SLOT,
                        "u": struct.unpack_from(">I", buf, off + 0x0C)[0],
                        "c": struct.unpack_from(">I", buf, off + 0x10)[0],
                        "flags": struct.unpack_from(">I", buf, off + 0x18)[0],
                    })
                off += SLOT
            base += len(buf)
    return out, size, nslots


def decode(fh, ext):
    """Decodifica un segmento. Restituisce (dati, errore)."""
    if ext["c"] == 0:
        return None, "dimensione nulla"
    buf = read_stream(fh, ext["slot"], ext["c"])
    if ext["u"] == ext["c"]:
        return buf[:ext["u"]], None
    if _zstd is None:
        return None, "modulo zstd non disponibile"
    try:
        return _zstd.decompress(buf), None
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)


def cmd_info(path):
    extents, size, nslots = scan_extents(path)
    with open(path, "rb") as fh:
        head = read_header(fh, 0)
    print(f"file            : {path}")
    print(f"dimensione      : {size} byte ({size / (1 << 30):.3f} GiB)")
    print(f"slot da {SLOT}B   : {nslots} (resto {size % SLOT})")
    if head:
        print(f"header          : tag={head['tag']!r} flags={head['flags']:#010x}")
        fh = open(path, "rb")
        fh.seek(0)
        raw = fh.read(HDR)
        ts = struct.unpack_from(">Q", raw, 0x18)[0] / 1000.0
        import datetime
        print(f"timestamp       : {datetime.datetime.fromtimestamp(ts)}")
        fh.close()
    raw_n = sum(1 for e in extents if e["u"] == e["c"])
    print(f"segmenti dati   : {len(extents)} (grezzi {raw_n}, compressi {len(extents) - raw_n})")
    print(f"somma 'u'       : {sum(e['u'] for e in extents)} byte")
    print(f"somma 'c'       : {sum(e['c'] for e in extents)} byte")


def cmd_list(path, n):
    extents, _, _ = scan_extents(path)
    print(f"{'#':>6} {'slot':>8} {'u':>10} {'c':>10} {'flags':>10} tipo")
    for i, e in enumerate(extents[:n]):
        kind = "grezzo" if e["u"] == e["c"] else "zstd"
        print(f"{i:6d} {e['slot']:8d} {e['u']:10d} {e['c']:10d} {e['flags']:#010x} {kind}")
    if len(extents) > n:
        print(f"... ({len(extents) - n} altri)")


def cmd_extract(path, out_path):
    extents, _, _ = scan_extents(path)
    ok = fail = 0
    written = 0
    with open(path, "rb") as fh, open(out_path, "wb") as out:
        for i, e in enumerate(extents):
            data, err = decode(fh, e)
            if data is None:
                fail += 1
                continue
            out.write(data)
            written += len(data)
            ok += 1
    print(f"segmenti decodificati : {ok}")
    print(f"segmenti falliti      : {fail}")
    print(f"byte scritti          : {written} -> {out_path}")
    if fail:
        print("ATTENZIONE: i segmenti falliti sono lacune; l'immagine non e' completa.")


def main():
    ap = argparse.ArgumentParser(description="Parser sperimentale Acronis .tibx")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="mostra header e statistiche")
    p.add_argument("file")

    p = sub.add_parser("list", help="elenca i segmenti dati")
    p.add_argument("file")
    p.add_argument("n", nargs="?", type=int, default=20)

    p = sub.add_parser("extract", help="estrae i segmenti decodificabili")
    p.add_argument("file")
    p.add_argument("out")

    args = ap.parse_args()
    if args.cmd == "info":
        cmd_info(args.file)
    elif args.cmd == "list":
        cmd_list(args.file, args.n)
    else:
        cmd_extract(args.file, args.out)


if __name__ == "__main__":
    sys.exit(main())
