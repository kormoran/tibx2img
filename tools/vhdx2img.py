#!/usr/bin/env python3
"""vhdx2img.py - converte un disco VHDX in immagine raw (.img).

Implementazione diretta della specifica Microsoft [MS-VHDX]:
file identifier, header primario/secondario, region table, metadata region,
BAT e blocchi payload. Supporta dischi fissi e dinamici senza differencing.

Uso:
    python vhdx2img.py info  disco.vhdx
    python vhdx2img.py convert disco.vhdx disco.img [--force]
"""

import argparse
import os
import struct
import sys

# ---------------------------------------------------------------- CRC32C

_CRC_TABLE = None


def _crc32c_table():
    global _CRC_TABLE
    if _CRC_TABLE is None:
        poly = 0x82F63B78
        tbl = []
        for i in range(256):
            crc = i
            for _ in range(8):
                crc = (crc >> 1) ^ poly if crc & 1 else crc >> 1
            tbl.append(crc)
        _CRC_TABLE = tbl
    return _CRC_TABLE


def crc32c(data):
    tbl = _crc32c_table()
    crc = 0xFFFFFFFF
    for b in data:
        crc = tbl[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


# ---------------------------------------------------------------- GUID

def guid_str(raw16):
    d1, d2, d3 = struct.unpack_from("<IHH", raw16, 0)
    d4 = raw16[8:10]
    d5 = raw16[10:16]
    return (f"{d1:08X}-{d2:04X}-{d3:04X}-"
            f"{d4.hex().upper()}-{d5.hex().upper()}")


ITEM_FILE_PARAMETERS = "CAA16737-FA36-4D43-B3B6-33F0AA44E76B"
ITEM_VIRTUAL_SIZE = "2FA54224-CD1B-4876-B211-5DBED83BF4B8"
ITEM_VIRTUAL_ID = "BECA12AB-B2E6-4523-93EF-C309E000C746"
ITEM_LOGICAL_SECTOR = "8141BF1D-A96F-4709-BA47-F233A8FAAB5F"
ITEM_PHYSICAL_SECTOR = "CDA348C7-445D-4471-9CC9-E9885251C556"
ITEM_PARENT_LOCATOR = "A8D35F2D-B30B-454D-ABF7-D3D84834AB0C"

REGION_BAT = "2DC27766-F623-4200-9D64-115E9BFD4A08"
REGION_METADATA = "8B7CA206-4790-4B9A-B8FE-575F050F886E"

# stati BAT
NOT_PRESENT, UNDEFINED, ZERO, UNMAPPED, FULLY_PRESENT, PARTIALLY_PRESENT = 0, 1, 2, 3, 6, 7
STATE_NAME = {
    0: "NOT_PRESENT", 1: "UNDEFINED", 2: "ZERO", 3: "UNMAPPED",
    4: "reserved4", 5: "reserved5", 6: "FULLY_PRESENT", 7: "PARTIALLY_PRESENT",
}


class VHDXError(Exception):
    pass


class VHDX:
    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        self.info = {}
        self._parse()

    # ---- helpers
    def _read(self, off, n):
        self.f.seek(off)
        data = self.f.read(n)
        if len(data) != n:
            raise VHDXError(f"lettura troncata a {off:#x} ({len(data)}/{n})")
        return data

    def _parse(self):
        ident = self._read(0, 64)
        if ident[:8] != b"vhdxfile":
            raise VHDXError("firma 'vhdxfile' assente: non e' un VHDX")
        self.info["creator"] = ident[8:].decode("utf-16-le", "replace").rstrip("\x00")

        hdr = self._pick_header()
        self.info["header_seq"] = hdr["seq"]

        regions = self._parse_regions()
        bat_off = regions.get(REGION_BAT, (None,))[0]
        meta_off = regions.get(REGION_METADATA, (None,))[0]
        if bat_off is None or meta_off is None:
            raise VHDXError("region table priva di BAT o metadata")

        self._parse_metadata(meta_off)
        self._parse_bat(bat_off)

    def _pick_header(self):
        best = None
        # [MS-VHDX] 2.2: gli header occupano 4 KB ma sono allineati a blocchi
        # di 64 KB, quindi stanno a 0x10000 e 0x20000.
        for off in (0x10000, 0x20000):
            raw = self._read(off, 4096)
            if raw[:4] != b"head":
                continue
            stored = struct.unpack_from("<I", raw, 4)[0]
            probe = bytearray(raw)
            probe[4:8] = b"\x00\x00\x00\x00"
            ok = crc32c(bytes(probe)) == stored
            seq = struct.unpack_from("<Q", raw, 8)[0]
            cand = {"off": off, "seq": seq, "valid": ok}
            if best is None or (ok, seq) > (best["valid"], best["seq"]):
                best = cand
        if best is None:
            raise VHDXError("nessun header VHDX valido (ne' primario ne' secondario)")
        if not best["valid"]:
            raise VHDXError("header VHDX con checksum non valido")
        return best

    def _parse_regions(self):
        # [MS-VHDX] 2.3: region table a 0x30000 e 0x40000 (64 KB ciascuna).
        for off in (0x30000, 0x40000):
            raw = self._read(off, 65536)
            if raw[:4] != b"regi":
                continue
            stored = struct.unpack_from("<I", raw, 4)[0]
            probe = bytearray(raw)
            probe[4:8] = b"\x00\x00\x00\x00"
            if crc32c(bytes(probe)) != stored:
                continue
            count = struct.unpack_from("<I", raw, 8)[0]
            if count > 2047:
                continue
            regions = {}
            for i in range(count):
                base = 16 + i * 32
                guid = guid_str(raw[base:base + 16])
                foff, flen, req = struct.unpack_from("<QII", raw, base + 16)
                regions[guid] = (foff, flen, req)
            return regions
        raise VHDXError("nessuna region table valida")

    def _parse_metadata(self, off):
        head = self._read(off, 32)
        if head[:8] != b"metadata":
            raise VHDXError("firma 'metadata' assente")
        count = struct.unpack_from("<H", head, 10)[0]
        items = {}
        for i in range(count):
            e = self._read(off + 32 + i * 32, 32)
            guid = guid_str(e[0:16])
            ioff, ilen, iflags = struct.unpack_from("<III", e, 16)
            items[guid] = (off + ioff, ilen, iflags)

        if ITEM_FILE_PARAMETERS in items:
            p, _, _ = items[ITEM_FILE_PARAMETERS]
            block_size, flags = struct.unpack("<II", self._read(p, 8))
            self.info["block_size"] = block_size
            self.info["leave_blocks_allocated"] = bool(flags & 1)
            self.info["has_parent"] = bool(flags & 2)
        else:
            raise VHDXError("metadata: File Parameters mancanti")

        if ITEM_VIRTUAL_SIZE in items:
            p, _, _ = items[ITEM_VIRTUAL_SIZE]
            self.info["virtual_size"] = struct.unpack("<Q", self._read(p, 8))[0]

        if ITEM_LOGICAL_SECTOR in items:
            p, _, _ = items[ITEM_LOGICAL_SECTOR]
            self.info["logical_sector"] = struct.unpack("<I", self._read(p, 4))[0]

        if ITEM_PHYSICAL_SECTOR in items:
            p, _, _ = items[ITEM_PHYSICAL_SECTOR]
            self.info["physical_sector"] = struct.unpack("<I", self._read(p, 4))[0]

        if ITEM_PARENT_LOCATOR in items:
            self.info["has_parent_locator"] = True

        if self.info.get("has_parent"):
            raise VHDXError("VHDX differencing non supportato (disco padre richiesto)")

    def _parse_bat(self, off):
        bs = self.info["block_size"]
        ls = self.info.get("logical_sector", 512)
        vsize = self.info["virtual_size"]
        payload_blocks_per_chunk = (2 ** 23) * ls // bs
        self.info["blocks_per_chunk"] = payload_blocks_per_chunk

        total_blocks = (vsize + bs - 1) // bs
        total_chunks = (total_blocks + payload_blocks_per_chunk - 1) // payload_blocks_per_chunk

        entries_needed = total_chunks * (payload_blocks_per_chunk + 1)
        raw = self._read(off, entries_needed * 8)
        self.info["chunks"] = total_chunks
        self.info["total_blocks"] = total_blocks

        self.blocks = []  # (state, payload_file_offset or None)
        idx = 0
        for _ in range(total_chunks):
            chunk_states = []
            for b in range(payload_blocks_per_chunk):
                e = struct.unpack_from("<Q", raw, idx * 8)[0]
                idx += 1
                state = e & 0x7
                foff = ((e >> 20) & 0xFFFFFFFFFFFF) * (1 << 20)
                chunk_states.append((state, foff if state in (FULLY_PRESENT, PARTIALLY_PRESENT) else None))
            # slot successivo del chunk (sector bitmap o "resto")
            idx += 1
            self.blocks.append(chunk_states)

    def block_iter(self):
        """Genera (block_index, data) per i blocchi; data=None se il blocco e' azzerato."""
        bs = self.info["block_size"]
        n = self.info["total_blocks"]
        done = 0
        for chunk in self.blocks:
            for state, foff in chunk:
                if done >= n:
                    return
                if state == FULLY_PRESENT and foff is not None:
                    yield done, self._read(foff, bs)
                elif state == PARTIALLY_PRESENT:
                    raise VHDXError(
                        f"blocco {done} PARTIALLY_PRESENT (sector bitmap): non supportato")
                else:
                    yield done, None
                done += 1


def cmd_info(path):
    v = VHDX(path)
    i = v.info
    print(f"file            : {path}")
    print(f"creatore        : {i.get('creator', '?')!r}")
    print(f"header seq      : {i.get('header_seq')}")
    print(f"dimensione virt.: {i['virtual_size']} byte ({i['virtual_size']/1e9:.2f} GB)")
    print(f"block size      : {i['block_size']} byte")
    print(f"settore logico  : {i.get('logical_sector')} byte")
    print(f"settore fisico  : {i.get('physical_sector')} byte")
    print(f"blocchi totali  : {i['total_blocks']} in {i['chunks']} chunk")
    print(f"blocchi/chunk   : {i['blocks_per_chunk']}")

    from collections import Counter
    cnt = Counter()
    for chunk in v.blocks:
        for state, _ in chunk:
            cnt[STATE_NAME.get(state, str(state))] += 1
    print("\nstati BAT:")
    for k, c in cnt.most_common():
        print(f"  {k:18} {c}")
    v.f.close()


def _try_make_sparse(fobj):
    """Su Windows marca il file come sparso: i buchi non occupano spazio reale."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt
        import msvcrt
        FSCTL_SET_SPARSE = 0x000900C4
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = msvcrt.get_osfhandle(fobj.fileno())
        ret = wt.DWORD(0)
        ok = k32.DeviceIoControl(ctypes.c_void_p(handle), FSCTL_SET_SPARSE,
                                 None, 0, None, 0, ctypes.byref(ret), None)
        return bool(ok)
    except Exception:
        return False


def cmd_convert(path, out, force):
    v = VHDX(path)
    if os.path.exists(out) and not force:
        print(f"ERRORE: {out} esiste gia' (usa --force)")
        return 2
    vsize = v.info["virtual_size"]
    bs = v.info["block_size"]
    written = 0
    nblocks = v.info["total_blocks"]
    print(f"converto {path} -> {out}  ({vsize/1e9:.2f} GB, {nblocks} blocchi da {bs})")
    with open(out, "wb") as o:
        sparse = _try_make_sparse(o)
        if sparse:
            print("file di output marcato come sparso")
        for idx, data in v.block_iter():
            if data is None:
                o.seek(bs, os.SEEK_CUR)   # buco: non alloca spazio su disco
            else:
                o.write(data)
                written += len(data)
            if idx % 256 == 0:
                print(f"  {written/1e9:6.2f} GB scritti  ({100*written/vsize:5.1f}%)", flush=True)
        # Portare il file alla dimensione virtuale scrivendo l'ultimo byte:
        # truncate() su NTFS alloca i cluster della coda, la scrittura crea un buco.
        o.flush()
        if os.path.getsize(out) < vsize:
            o.seek(vsize - 1)
            o.write(b"\x00")
        o.flush()
        print(f"  dimensione finale {os.path.getsize(out)} (attesa {vsize})")
    print(f"completato: {vsize} byte virtuali, {written} byte di dati -> {out}")
    v.f.close()
    return 0


def main():
    ap = argparse.ArgumentParser(description="Convertitore VHDX -> immagine raw")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="mostra la struttura del VHDX")
    p.add_argument("file")

    p = sub.add_parser("convert", help="converte in .img")
    p.add_argument("file")
    p.add_argument("out")
    p.add_argument("--force", action="store_true")

    a = ap.parse_args()
    try:
        if a.cmd == "info":
            return cmd_info(a.file)
        return cmd_convert(a.file, a.out, a.force)
    except VHDXError as e:
        print(f"ERRORE VHDX: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
