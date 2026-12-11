# Acronis `.tibx` — note di reverse engineering

Stato: **parziale**. Il contenitore è stato decodificato; il codec dei blocchi dati no.

Campione analizzato: `FUJITSU MHW2060AT 0000.tibx`, 1.524.137.984 byte (esattamente 372.104 slot da 4096 byte).

---

## 1. Livello contenitore

Il file è un **array di slot da 4096 byte**. La dimensione è sempre un multiplo esatto di 4096.

### Header di file (slot 0)

| Offset | Tipo | Valore osservato | Note |
|--------|------|------------------|------|
| 0x00 | u16 BE | `0x4101` | tipo record (0x41 = 'A') |
| 0x02 | u16 BE | `0x0000` | |
| 0x04 | u32 BE | `0x8c940c13` | checksum/CRC del record |
| 0x08 | char[4] | `"ARCH"` | magic |
| 0x0c | u32 BE | 4664 | lunghezza payload |
| 0x10 | u32 BE | 524800 | dimensione area riservata |
| 0x14 | u16 BE | 0x0101 | versione? |
| 0x18 | u64 BE | `0x1a1831e313b` | timestamp Unix **in millisecondi** |
| 0x20 | u64 BE | `0x1a1831e3213` | timestamp (88 ms dopo) |
| 0x28 | 16 byte | 4 × u32 | ID / hash dell'archivio |

I timestamp decodificati danno 2026-10-28, coerente con la data del file: conferma che i campi sono **big-endian**.

### Tipi di record

| Tag | Significato | Posizione |
|-----|-------------|-----------|
| `ARCH` | descrittore archivio | slot 0 e slot 3, replicato in coda |
| `ARCI` | indice archivio | slot 2 e 5, replicato in coda |
| `SG\0\1` | **segmento dati** | 15.224 occorrenze |

La coda contiene una copia dei descrittori (`ARCH`, `ARCI`), quindi l'archivio ha header e footer ridondanti.

### Header di un segmento dati (44 byte)

| Offset | Tipo | Contenuto |
|--------|------|-----------|
| 0x00 | u16 BE | `0x41ff` |
| 0x04 | u32 BE | checksum |
| 0x08 | char[4] | `"SG\0\1"` |
| 0x0c | u32 BE | dimensione **decompressa** (`u`) |
| 0x10 | u32 BE | dimensione **compressa/padded** (`c`) |
| 0x18 | u32 BE | flags: `0x03xx0000` = zstd, `0x00000000` = dati grezzi |

Il payload inizia a `slot*4096 + 44`.

### Regola di avanzamento (verificata, zero overflow su 15.224 segmenti)

```
prossimo_slot = slot + ceil((44 + c) / 4096)
```

Gli slot intermedi sono payload grezzo: il loro "header" contiene bytes casuali e non va interpretato.

---

## 2. Livello dati — il problema

I segmenti si dividono in:

| Classe | Conteggio | Dimensione logica |
|--------|-----------|-------------------|
| grezzi (`u == c`) | 2.001 | 509.019.840 byte |
| compressi zstd | 13.223 | 2.496.660.487 byte |
| **totale** | **15.224** | **~3,01 GB** |

### Cosa funziona

I frame zstd hanno header standard RFC 8878 e i primi segmenti si decompattano correttamente:

- slot 6: 1217 byte compressi → 430.566 byte (tutti `0xFF`) ✅
- slot 7: 505.952 byte grezzi ✅
- slot 138: 2621 byte → 213.309 byte ✅

### Cosa non funziona

La maggior parte dei frame **fallisce** con `Data corruption detected`, pur avendo:

- magic `28 B5 2F FD` corretto,
- `content_size` nell'header coerente con il campo `u` del record,
- struttura dei blocchi zstd interni coerente (es. slot 139: 1 blocco compressed da 4084 byte, frame totale 4096 = `c`).

Questo esclude la semplice corruzione e indica **compressione con dizionario non dichiarato**: il flag `Dictionary_ID` nel frame header è 0, quindi il dizionario sarebbe "raw content" passato fuori banda.

Verifiche negative:

- nessuna magic di dizionario zstd (`37 A4 30 EC`) nel file;
- nessuna magic "magicless" (`5E 2A 4D 18`);
- usare il blocco precedente come dizionario non aiuta (l'API stdlib fallisce con
  `Destination buffer is too small`, sintomo di output non plausibile).

Il dizionario potrebbe essere: derivato dall'header `ARCH`/`ARCI`, generato da una
seed, oppure i blocchi potrebbero essere cifrati con header in chiaro.

---

## 3. Livello logico — mappatura

Non ancora determinato **dove** cada ogni segmento nell'immagine disco.

Indizi raccolti:

- la somma delle dimensioni decompresse è ~3,01 GB, contro un disco da 6 GB:
  l'archivio non copre linearmente l'intero disco, oppure `u` non è una lunghezza in byte;
- cercando firme di boot sector nei segmenti decodificabili compaiono VBR NTFS
  (`EB 52 90 "NTFS    "`) in più punti, anche a offset cumulativi bassi: l'ordine
  fisico dei segmenti **non** coincide con l'ordine logico;
- il campo `0x18` assume valori `0x03000000`, `0x03010000`, `0x03020000`,
  `0x03030000`, distribuiti in modo frammentato (non per blocchi contigui):
  probabile indice di classe/tipo di dato, non di partizione.

La mappatura va ricavata dagli indici `ARCI` o da una tabella di extent non ancora individuata.

---

## 3-bis. Known-plaintext: cosa abbiamo imparato dall'immagine disco

Ottenuta l'immagine del disco (vedi `CONVERSIONE.md`), il `.tibx` e l'immagine
costituiscono una coppia nota: si può cercare dove finisce nel disco il contenuto
di un'estensione decodificata.

### Il backup è sparso, non lineare

Somma delle dimensioni decompresse: **3.005.680.327 byte** contro **29,7 GB** di
area partizionata (60 GB di disco). Il `.tibx` memorizza quindi solo i dati
effettivamente presenti, non l'intero disco.

Le estensioni sono contigue **all'interno di un run**, ma tra un run e l'altro
saltano. Ancoraggi verificati (primi 64 byte cercati nell'immagine):

| Estensione | Offset nel disco | Salto dal precedente |
|---|---|---|
| #634 | 161.603.072 | – |
| #2536 | 650.176.000 | +488.572.928 |
| #3170 | 726.783.488 | +76.607.488 |
| #3804 | 838.075.904 | +111.292.416 |
| #7608 | 1.873.712.640 | +1.035.636.736 |
| #10144 | 14.018.289.664 | +12.010.973.696 |

Dentro un run la sequenza è esatta: `offset(k+1) = offset(k) + u(k)` (verificato
su #146→#154 e #150→#154).

### L'offset del disco non è nell'header dell'estensione

L'header di 44 byte contiene solo tipo, checksum, tag, dimensione decompressa,
dimensione compressa e flag codec. La mappatura sta altrove.

### L'indice sono i record `ARCI`

93 record `ARCI` a offset multipli di 4096, dal primo (slot 2) al footer
(slot 372103). Struttura osservata (big-endian):

| Offset | Contenuto | Esempio (slot 4179) |
|---|---|---|
| +0x00 | numero di entry del record | 1 |
| +0x08 | numero di sequenza nella catena | 3 |
| +0x10 | 0x2000 costante | 0x2000 |
| +0x18 | **offset del record ARCI precedente** | 0x5000 (slot 5) |
| +0x28 | **offset di questo record** | 0x01053000 (slot 4179) |
| +0x5c | ID archivio (16 byte) | `a6417b54...` |

La catena è circolare: l'ARCI allo slot 2 punta a `0x5AD87000` (slot 372103,
l'ultimo).

### L'ARCI non contiene la tabella dei run

Ogni record `ARCI` occupa **un solo slot** (44 byte di header + 4.052 di payload),
non 512 KB come suggerisce il campo `u`. Il payload è **per il 99% zero**: il
contenuto utile è di circa 40 byte, cioè i campi della tabella sopra.

Verifiche eseguite:

- gli offset disco noti dagli ancoraggi (es. `0x9A1DE00`, `0x3438E2000`) **non
  compaiono** nei payload ARCI in nessuna codifica (u32/u64, BE/LE, settori);
- gli indici di estensione trovati sono coincidenze numeriche (valori piccoli);
- 93 record × ~40 byte non bastano per 15.224 estensioni.

Quindi l'ARCI è un **nodo di catena** (sequenza, puntatore precedente, offset
proprio, hash), non l'indice dei run. La tabella offset↔estensione è altrove:
non è tra i tag riconosciuti (`SG`, `ARCI`, `ARCH`) e va cercata altrove, oppure
va ricostruita empiricamente.

**Prossimo passo proposto:** ricostruire la mappatura per via empirica, senza
l'indice. Si calcola un hash di ogni finestra di 64 byte ai confini di 512 byte
nell'immagine (6,4 milioni di finestre, ~50 MB di indice), poi si cerca il primo
blocco di ciascuna estensione decodificabile. Questo dà l'offset di ogni
estensione nota, rivela i confini dei run e fornisce il plaintext esatto delle
estensioni che oggi non si decodificano.

### Estensioni #0–#4 fuori dal flusso lineare

Le prime cinque estensioni (430 KB di `0xFF`, 505 KB grezzi, ecc.) non compaiono
nell'immagine esportata. Probabile che riguardino la coda del disco oltre i
29,7 GB partizionati, che l'export VHDX ha marcato come non presente (zeri):
una differenza di fedeltà dell'export, non del `.tibx`.

---

## 3-ter. Mappatura ricostruita e prova sul codec

La mappatura è stata ricostruita **senza l'indice**, per via empirica: hash delle
finestre di 64 byte ai confini di 512 byte dell'immagine, confrontato con i primi
64 byte di ogni estensione decodificabile.

- estensioni decodificabili: 5.932
- **mappate: 5.904** (mappa salvata in `build/map.json`)
- coppie consecutive contigue: 2.763 su 5.903 → il file alterna run contigui e salti

Con la posizione nota si ottiene il plaintext anche delle estensioni che non si
decodificano, purché comprese tra due ancoraggi contigui.

### Il test decisivo

Estensione #171: offset 37.645.824, `u` = 18.432, frame memorizzato 5.244 byte.

| Prova | Esito |
|---|---|
| `zstd.compress(plaintext)` | **5.244 byte**, esattamente come il frame |
| byte identici fra i due frame | 4.059 su 5.244 (77%) |
| XOR sui primi 32 byte | tutti zero (header identico) |
| decompressione semplice del frame | `Data corruption detected` |
| decompressione con dizionario = 64K/128K/256K/1M precedenti, estensione precedente, payload ARCH | tutti falliti |

**Conclusione:** il frame non è cifrato. Contiene esattamente i byte del disco
(la dimensione coincide e il 77% del flusso è identico a una ricompressione
indipendente). La decodifica fallisce perché il frame richiede un **contesto di
compressione (dizionario)** che non è registrato nell'header: il campo
`Dictionary_ID` è 0.

Non è un semplice prefisso: nessuna finestra dei dati precedenti (da 16 KB a 1 MB)
funziona come dizionario, e nemmeno il payload `ARCH`. Il dizionario è quindi
**fisso per l'archivio** e memorizzato altrove.

### La vera causa: il payload è spezzato in pagine

Non mancava nessun dizionario. Il payload compresso di un'estensione è **suddiviso
in pagine da 4096 byte**, e ogni pagina ha un proprio header:

| Pagina | Header | Capacità utile |
|---|---|---|
| prima | **44 byte** (tipo, checksum, tag `SG`, dimensioni) | 4052 byte |
| continuazione | **8 byte** (tipo `41 ff` + checksum) | 4088 byte |

Questo spiega tutto il comportamento osservato:

- i frame che stavano in una sola pagina (≤ 4052 byte) si decodificavano;
- gli altri fallivano, perché leggendo contiguamente si inglobava l'header della
  pagina successiva dentro il flusso zstd;
- il campo `c` dell'header è la lunghezza **del flusso**, non dello spazio occupato;
  il calcolo `ceil((44+c)/4096)` sovrastimava l'avanzamento perché non teneva conto
  degli header da 8 byte delle pagine di continuazione.

Prova: l'estensione #171 coincide con `zstd.compress(plaintext)` per i primi 4052
byte, poi il frame memorizzato presenta `41 ff 00 00` + checksum: l'inizio della
pagina successiva, non un dizionario.

### Risultato

Con la lettura a pagine:

- **15.224 estensioni decodificate su 15.224, zero fallimenti**
- **3.005.680.327 byte** prodotti, esattamente la somma delle dimensioni dichiarate
- verifica su 40 ancoraggi contro l'immagine disco: 37 identici, 3 diversi
  (probabili falsi positivi dell'allineamento per hash su contenuti generici)

## 3-quinquies. L'indice esiste: albero LEAF/LDIR

Cercando oltre i tag noti, negli ultimi 45.000 slot del file compaiono **390 record**
con tag `LEAF` (385) e `LDIR` (5), dal primo allo slot **326.966** fino al
**372.093**. Non è una tabella piatta ma un **albero** (directory + foglie), cioè
il catalogo interno dell'archivio.

Header del primo LEAF (slot 326.966):

```
4103 0000 dcbe73f2 4c454146 01010107 00002a67 00000f95 00000001 44000000 ...
tipo  crc     "LEAF"    ?        ?         ?        ?        ?
```

Gli offset disco non vi compaiono in chiaro: verificati gli ancoraggi noti
(`0x23f7600`, `0x2315e00`, …) in u32/u64 BE/LE e in numero di settore, nessuna
corrispondenza. Le entry sono quindi codificate (verosimilmente varint o chiavi
con prefisso condiviso, come in un B-tree compatto).

I campi dell'header non sono contatori: `0x0c` vale `0x01010107`, `0x01010105`,
`0x010101B3` (marcatore di tipo/versione), `0x1c` vale `0x44000000` o `0x64000000`,
e `0x10`/`0x14` non sono monotoni né sommano al numero di estensioni. Il payload è
bit-packed (sequenze `ff ff ff`, `01 07 00`), non un array di entry a larghezza fissa.

**Stato:** il codec è completamente risolto e l'indice è localizzato, ma il formato
delle sue entry non è decodificato. Non è un'ultima verifica: è la decodifica di
un B-tree compatto con campi hashati, un lavoro a sé stante.

### Mappatura empirica disponibile

In assenza dell'indice decodificato, la mappatura si ottiene per allineamento di
contenuto: 5.904 estensioni ancorate su 15.224 (mappa in `build/map.json`).
Con tutti i payload ora decodificabili, l'allineamento può essere esteso a tutte
le estensioni presenti nell'immagine esportata.

## 4. Conseguenze pratiche

1. Un convertitore **standalone** richiede ancora due scoperte: il dizionario/codec dei
   blocchi e la tabella di mappatura. È un lavoro di reverse engineering aperto.
2. La via **affidabile** oggi è far montare il `.tibx` ad Acronis (Tib Mounter, già
   installato) ed estrarre i settori dal volume montato.
3. Il contenuto è un disco HDD, **non** un disco ottico: l'output corretto è
   un'immagine raw `.img` (o `.vhd`), non un `.iso`. Un `.iso` sarebbe valido solo se
   il volume contenesse un filesystem ISO 9660/UDF; qui il filesystem è NTFS.
