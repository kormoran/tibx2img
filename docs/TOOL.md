# `tibx2img` — convertitore `.tibx` → `.img`

Utility a riga di comando in C, compilata con mingw-w64 (UCRT).

## Cosa implementa

Il livello contenitore e il codec dell'archivio Acronis `.tibx`, ricavati e
verificati sul campo (vedi `FORMAT_NOTES.md`):

| Elemento | Dettaglio |
|---|---|
| Struttura file | sequenza di slot da 4096 byte, dimensione sempre multipla di 4096 |
| Record dati | tipo `0x41FF`, crc32, tag `SG\0\1`, u32 dimensione decompressa, u32 compressa, flag |
| Paginazione | prima pagina con header di 44 byte (4052 utili), continuazioni con header di 8 byte (4088 utili) |
| Codec | zstd (flag `0x03xxxxxx`) oppure dati grezzi quando `u == c` |

## Compilazione

```powershell
gcc -O2 -o tibx2img.exe src\tibx2img.c -IC:\msys64\ucrt64\include -lzstd
```

`-static` produce un eseguibile autonomo che non richiede `libzstd.dll` accanto.

## Comandi

```powershell
tibx2img.exe info    <archivio.tibx>
tibx2img.exe list    <archivio.tibx> [n]
tibx2img.exe extract <archivio.tibx> <uscita.bin>
tibx2img.exe build   <archivio.tibx> <uscita.img> --map <mappa.txt> --size <byte>
```

- `info` — header, numero di estensioni, somme delle dimensioni.
- `list` — tabella delle estensioni (slot, dimensioni, flag).
- `extract` — concatena il contenuto decodificato di tutte le estensioni.
- `build` — colloca ogni estensione all'offset indicato dalla mappa e produce
  un'immagine sparsa della dimensione richiesta.

### Formato della mappa

Un file di testo con una riga per estensione:

```
<indice> <offset_in_byte>
```

Le estensioni assenti dalla mappa vengono saltate e contate nel riepilogo.

## Il limite attuale: la mappa

`extract` funziona su qualunque `.tibx` di questa famiglia: decodifica il 100%
dei payload (15.224 su 15.224 sul campione, 3.005.680.327 byte).

`build` richiede invece la mappa estensione → offset disco. Nel formato `.tibx`
tale mappa è custodita nell'albero `LEAF`/`LDIR`, la cui serializzazione non è
stata ancora decodificata. Per il campione la mappa è stata ricostruita per
allineamento di contenuto contro un'immagine di riferimento.

Di conseguenza:

- **`extract` è generale**, valido per qualunque archivio della stessa famiglia;
- **`build` è generale nel meccanismo**, ma la mappa va fornita.

## Validazione

| Prova | Esito |
|---|---|
| `info` confrontato con l'implementazione Python | identico |
| `extract` | 15.224 estensioni, 3.005.680.327 byte, zero errori |
| `build` su 15.032 estensioni | immagine da 60.011.642.880 byte, sparsa |
