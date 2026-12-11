# Conversione `.tibx` → immagine disco

## Risultato

`FUJITSU_MHW2060AT.img` — immagine raw del disco, 60.011.642.880 byte (60,01 GB),
3,07 GB effettivamente occupati su disco (file sparso).

| # | Boot | Tipo | LBA inizio | Settori | Dimensione | Filesystem |
|---|------|------|-----------|---------|------------|------------|
| 0 | attiva | 0x07 | 63 | 27.117.657 | 13,88 GB | NTFS |
| 1 | - | 0x07 | 27.117.720 | 27.117.720 | 13,88 GB | NTFS |
| 2 | - | 0x07 | 54.235.440 | 1.879.605 | 0,96 GB | NTFS |
| 3 | - | 0x07 | 56.115.045 | 1.879.605 | 0,96 GB | NTFS |

Spazio non partizionato in coda: 30,3 GB (normale: il disco da 60 GB era partizionato
solo nei primi 30 GB).

## Perché non un `.iso`

Il backup contiene un disco HDD con filesystem NTFS. Un `.iso` è l'immagine a settori
di un supporto ottico (ISO 9660/UDF): produrlo da un disco NTFS darebbe un file che
nessun tool monta correttamente. Il formato corretto è l'immagine raw `.img` (o un
`.vhd`/`.vhdX`).

## Pipeline usata

```
.tibx  --[Acronis "Esporta come VHDX"]-->  .vhdx  --[tools/vhdx2img.py]-->  .img
```

1. **Acronis True Image** → esporta il backup come VHDX (`C:\temp\dmu50.vhdx`).
2. **`tools/vhdx2img.py`** converte il VHDX in raw leggendo header, region table,
   metadata region, BAT e blocchi payload secondo [MS-VHDX].
3. **`tools/verify_img.py`** controlla MBR, tabella partizioni e VBR.
4. **`tools/ntfs_info.py`** verifica i parametri NTFS e i record `$MFT`/`$MFTMirr`.

## Verifiche di integrità eseguite

| Verifica | Esito |
|---|---|
| Firma MBR `0x55AA` | presente |
| 4 partizioni con VBR NTFS valido | sì |
| `$MFT` e `$MFTMirr` con magic `FILE` su tutte e 4 le partizioni | sì |
| Record 0 denominato `$MFT` | sì |
| Confronto con un secondo export indipendente (786 blocchi da 4 MB) | 774 identici, 12 diversi |
| Seriali NTFS delle 4 partizioni nei due export | identici |

### I 12 blocchi diversi

Non sono corruzione. Le differenze sono:

- **firma del disco** nella MBR (offset 440): `0x6043AE95` nel primo export,
  `0x79456A90` nel secondo;
- **timestamp NTFS** aggiornati (valori FILETIME coerenti con la data dell'export);
- poche decine di byte in un file di log che registra quella firma.

Windows assegna una nuova firma disco quando il VHDX viene creato/montato: è un
artefatto del metodo di export, non un difetto dei dati. I filesystem (seriali NTFS)
sono identici byte per byte nei due export.

## Comandi

```powershell
# ispezione struttura VHDX
python tools\vhdx2img.py info "C:\temp\dmu50.vhdx"

# conversione in raw (file sparso: occupa solo i blocchi realmente scritti)
python tools\vhdx2img.py convert "C:\temp\dmu50.vhdx" "FUJITSU_MHW2060AT.img"

# verifiche
python tools\verify_img.py "FUJITSU_MHW2060AT.img"
python tools\ntfs_info.py  "FUJITSU_MHW2060AT.img"

# confronto tra due export
python tools\compare_vhdx.py "C:\temp\dmu50.vhdx" "D:\dmu50.vhdx"
```

## Limiti noti

- Gli errori "driver della periferica non trovato" durante l'export non hanno
  prodotto lacune evidenti: i blocchi presenti sono contigui e i filesystem
  coerenti. Non è però possibile dimostrare l'identità byte per byte con il
  `.tibx`, perché il codec dei blocchi TIBX non è stato decodificato
  (vedi `FORMAT_NOTES.md`).
- La firma del disco nell'immagine differisce da quella originale del backup.
  Irrilevante per il montaggio e l'analisi dei dati; da tenere presente se si
  intende avviare il disco in una VM.
- `vhdx2img.py` non gestisce VHDX *differencing* né blocchi `PARTIALLY_PRESENT`:
  in quei casi si ferma con un errore esplicito invece di produrre dati errati.
