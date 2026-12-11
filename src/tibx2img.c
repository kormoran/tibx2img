/*
 * tibx2img.c - convertitore da archivio Acronis .tibx a immagine disco .img
 *
 * Implementa il livello contenitore e il codec, verificati sul campo:
 *   - file = sequenza di slot da 4096 byte, dimensione sempre multipla di 4096
 *   - record dati: tipo u16 0x41ff, crc32, tag "SG\0\1", u32 dimensione
 *     decompressa, u32 dimensione compressa, flag
 *   - il payload e' suddiviso in pagine: la prima ha header di 44 byte, le
 *     continuazioni di 8 byte (capacita' utile 4052 e 4088 byte)
 *   - payload zstd (flag 0x03xxxxxx) oppure memorizzato tal quale (u == c)
 *
 * Il posizionamento sul disco richiede la mappa estensione -> offset, che in
 * questa versione va fornita con --map (formato: righe "indice offset").
 *
 * Compilazione (mingw-w64 UCRT):
 *   gcc -O2 -o tibx2img.exe src/tibx2img.c -lzstd
 */

#define _FILE_OFFSET_BITS 64
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>

#include <zstd.h>

#ifdef _WIN32
#include <io.h>
#include <windows.h>
  #define fseek64 _fseeki64
  #define ftell64 _ftelli64
#else
  #define fseek64 fseeko
  #define ftell64 ftello
#endif

#define SLOT        4096
#define HDR         44
#define CONT_HDR    8
#define TAG_DATA    "SG\0\1"
#define CHUNK       (4u << 20)

typedef struct {
    uint64_t slot;
    uint32_t u;
    uint32_t c;
    uint32_t flags;
} extent_t;

static uint32_t rd_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

/* Legge `len` byte di payload saltando l'header di ogni pagina. */
static size_t read_paged(FILE *f, uint64_t slot, uint32_t len, uint8_t *out)
{
    size_t got = 0;
    uint64_t page = slot;
    int first = 1;

    while (got < len) {
        size_t hdr = first ? HDR : CONT_HDR;
        size_t cap = SLOT - hdr;
        size_t want = len - got;
        size_t n;

        if (want > cap)
            want = cap;
        if (fseek64(f, (int64_t)(page * SLOT + hdr), SEEK_SET) != 0)
            break;
        n = fread(out + got, 1, want, f);
        if (n == 0)
            break;
        got += n;
        page++;
        first = 0;
    }
    return got;
}

/* Apre il file e raccoglie gli estent dati. Restituisce il numero, 0 in errore. */
static size_t scan_extents(const char *path, extent_t **out)
{
    FILE *f = fopen(path, "rb");
    uint8_t *buf;
    extent_t *list = NULL;
    size_t count = 0, cap = 0;
    uint64_t base = 0;

    if (!f) {
        fprintf(stderr, "errore: impossibile aprire %s\n", path);
        return 0;
    }
    buf = malloc(CHUNK);
    if (!buf) {
        fclose(f);
        return 0;
    }

    for (;;) {
        size_t n = fread(buf, 1, CHUNK, f);
        size_t off;

        if (n < HDR)
            break;
        for (off = 0; off + HDR <= n; off += SLOT) {
            if (memcmp(buf + off + 8, TAG_DATA, 4) != 0)
                continue;
            if (count == cap) {
                size_t ncap = cap ? cap * 2 : 1024;
                extent_t *nl = realloc(list, ncap * sizeof(*list));
                if (!nl) {
                    free(list);
                    free(buf);
                    fclose(f);
                    return 0;
                }
                list = nl;
                cap = ncap;
            }
            list[count].slot = base / SLOT + off / SLOT;
            list[count].u = rd_be32(buf + off + 0x0c);
            list[count].c = rd_be32(buf + off + 0x10);
            list[count].flags = rd_be32(buf + off + 0x18);
            count++;
        }
        base += n;
        if (n < CHUNK)
            break;
    }

    free(buf);
    fclose(f);
    *out = list;
    return count;
}

/* Decodifica un'estensione. Restituisce il buffer (da liberare) o NULL. */
static uint8_t *decode_extent(FILE *f, const extent_t *e, size_t *out_len)
{
    uint8_t *raw, *dst;

    if (e->c == 0 || e->u == 0)
        return NULL;

    raw = malloc(e->c);
    if (!raw)
        return NULL;
    if (read_paged(f, e->slot, e->c, raw) != e->c) {
        free(raw);
        return NULL;
    }

    if (e->u == e->c) {           /* dati memorizzati tal quali */
        *out_len = e->u;
        return raw;
    }

    dst = malloc(e->u);
    if (!dst) {
        free(raw);
        return NULL;
    }
    {
        size_t r = ZSTD_decompress(dst, e->u, raw, e->c);
        free(raw);
        if (ZSTD_isError(r) || r != e->u) {
            free(dst);
            return NULL;
        }
        *out_len = r;
        return dst;
    }
}

/* Rende sparso il file di output: i buchi non occupano spazio su disco. */
static void set_sparse(FILE *f)
{
#ifdef _WIN32
    HANDLE h = (HANDLE)_get_osfhandle(_fileno(f));
    DWORD ret = 0;
    DeviceIoControl(h, FSCTL_SET_SPARSE, NULL, 0, NULL, 0, &ret, NULL);
#else
    (void)f;
#endif
}

static int cmd_info(const char *path)
{
    extent_t *list = NULL;
    size_t n = scan_extents(path, &list);
    uint64_t sum_u = 0, sum_c = 0;
    size_t raw = 0, comp = 0, i;
    FILE *f = fopen(path, "rb");
    uint8_t hdr[HDR];
    int64_t size;

    if (n == 0) {
        free(list);
        return 1;
    }
    for (i = 0; i < n; i++) {
        sum_u += list[i].u;
        sum_c += list[i].c;
        if (list[i].u == list[i].c)
            raw++;
        else
            comp++;
    }
    fseek64(f, 0, SEEK_END);
    size = (int64_t)ftell64(f);
    fseek64(f, 0, SEEK_SET);
    memset(hdr, 0, sizeof(hdr));
    if (fread(hdr, 1, HDR, f) != HDR) {
        fclose(f);
        free(list);
        return 1;
    }
    fclose(f);

    printf("file            : %s\n", path);
    printf("dimensione      : %lld byte (%.3f GiB)\n", (long long)size, size / 1073741824.0);
    printf("slot da %d B    : %lld\n", SLOT, (long long)(size / SLOT));
    printf("magic           : %.4s\n", (const char *)hdr + 8);
    printf("segmenti dati   : %zu (grezzi %zu, compressi %zu)\n", n, raw, comp);
    printf("somma decompressa: %llu byte\n", (unsigned long long)sum_u);
    printf("somma compressa  : %llu byte\n", (unsigned long long)sum_c);
    free(list);
    return 0;
}

static int cmd_list(const char *path, size_t max)
{
    extent_t *list = NULL;
    size_t n = scan_extents(path, &list), i;

    if (n == 0) {
        free(list);
        return 1;
    }
    printf("%6s %8s %10s %10s %10s %s\n", "#", "slot", "u", "c", "flags", "tipo");
    for (i = 0; i < n && i < max; i++) {
        printf("%6zu %8llu %10u %10u 0x%08x %s\n", i,
               (unsigned long long)list[i].slot, list[i].u, list[i].c,
               list[i].flags, list[i].u == list[i].c ? "grezzo" : "zstd");
    }
    if (n > max)
        printf("... (%zu altri)\n", n - max);
    free(list);
    return 0;
}

static int cmd_extract(const char *path, const char *out)
{
    extent_t *list = NULL;
    size_t n = scan_extents(path, &list), i, ok = 0, fail = 0;
    FILE *f, *o;
    uint64_t written = 0;

    if (n == 0) {
        free(list);
        return 1;
    }
    f = fopen(path, "rb");
    o = fopen(out, "wb");
    if (!f || !o) {
        fprintf(stderr, "errore: apertura file fallita\n");
        if (f) fclose(f);
        if (o) fclose(o);
        free(list);
        return 1;
    }
    for (i = 0; i < n; i++) {
        size_t len = 0;
        uint8_t *d = decode_extent(f, &list[i], &len);
        if (!d) {
            fail++;
            continue;
        }
        fwrite(d, 1, len, o);
        written += len;
        ok++;
        free(d);
    }
    fclose(f);
    fclose(o);
    free(list);
    printf("segmenti decodificati : %zu\n", ok);
    printf("segmenti falliti      : %zu\n", fail);
    printf("byte scritti          : %llu -> %s\n", (unsigned long long)written, out);
    return fail ? 2 : 0;
}

/* Mappa: righe "indice offset". */
static int load_map(const char *path, uint64_t **offs, size_t *count)
{
    FILE *f = fopen(path, "r");
    unsigned long long idx, off;
    size_t cap = 1024, n = 0;
    uint64_t *tab;

    if (!f)
        return 0;
    tab = malloc(cap * sizeof(*tab));
    if (!tab) {
        fclose(f);
        return 0;
    }
    while (fscanf(f, "%llu %llu", &idx, &off) == 2) {
        if (idx >= cap) {
            size_t ncap = idx + 1024;
            uint64_t *nt = realloc(tab, ncap * sizeof(*tab));
            if (!nt)
                break;
            memset(nt + cap, 0, (ncap - cap) * sizeof(*tab));
            tab = nt;
            cap = ncap;
        }
        tab[idx] = off;
        if (idx + 1 > n)
            n = idx + 1;
    }
    fclose(f);
    *offs = tab;
    *count = n;
    return 1;
}

static int cmd_build(const char *path, const char *out, const char *map_path,
                     uint64_t disk_size)
{
    extent_t *list = NULL;
    uint64_t *offs = NULL;
    size_t n, nmap = 0, i, placed = 0, skipped = 0;
    FILE *f, *o;
    uint64_t written = 0;

    n = scan_extents(path, &list);
    if (n == 0) {
        free(list);
        return 1;
    }
    if (!load_map(map_path, &offs, &nmap)) {
        fprintf(stderr, "errore: impossibile leggere la mappa %s\n", map_path);
        free(list);
        return 1;
    }
    f = fopen(path, "rb");
    o = fopen(out, "wb");
    if (!f || !o) {
        fprintf(stderr, "errore: apertura file fallita\n");
        if (f) fclose(f);
        if (o) fclose(o);
        free(list);
        free(offs);
        return 1;
    }
    set_sparse(o);

    for (i = 0; i < n; i++) {
        size_t len = 0;
        uint8_t *d;
        uint64_t off;

        if (i >= nmap || offs[i] == 0) {
            skipped++;
            continue;
        }
        off = offs[i];
        if (disk_size && off + list[i].u > disk_size) {
            skipped++;
            continue;
        }
        d = decode_extent(f, &list[i], &len);
        if (!d) {
            skipped++;
            continue;
        }
        if (fseek64(o, (int64_t)off, SEEK_SET) != 0) {
            free(d);
            skipped++;
            continue;
        }
        fwrite(d, 1, len, o);
        written += len;
        placed++;
        free(d);
    }
    /* porta il file alla dimensione del disco con un buco, non con zeri */
    if (disk_size) {
        fseek64(o, (int64_t)(disk_size - 1), SEEK_SET);
        fputc(0, o);
    }
    fclose(f);
    fclose(o);
    free(list);
    free(offs);

    printf("estensioni          : %zu\n", n);
    printf("posizionate         : %zu\n", placed);
    printf("saltate             : %zu\n", skipped);
    printf("byte scritti        : %llu\n", (unsigned long long)written);
    printf("immagine            : %s\n", out);
    return 0;
}

static void usage(const char *prog)
{
    fprintf(stderr,
        "uso:\n"
        "  %s info    <archivio.tibx>\n"
        "  %s list    <archivio.tibx> [n]\n"
        "  %s extract <archivio.tibx> <uscita.bin>\n"
        "  %s build   <archivio.tibx> <uscita.img> --map <mappa> [--size <byte>]\n",
        prog, prog, prog, prog);
}

int main(int argc, char **argv)
{
    if (argc < 3) {
        usage(argv[0]);
        return 1;
    }
    if (strcmp(argv[1], "info") == 0)
        return cmd_info(argv[2]);
    if (strcmp(argv[1], "list") == 0)
        return cmd_list(argv[2], argc > 3 ? (size_t)strtoul(argv[3], NULL, 10) : 20);
    if (strcmp(argv[1], "extract") == 0 && argc >= 4)
        return cmd_extract(argv[2], argv[3]);
    if (strcmp(argv[1], "build") == 0 && argc >= 4) {
        const char *map = NULL;
        uint64_t size = 0;
        int i;
        for (i = 4; i < argc - 1; i++) {
            if (strcmp(argv[i], "--map") == 0)
                map = argv[++i];
            else if (strcmp(argv[i], "--size") == 0)
                size = strtoull(argv[++i], NULL, 10);
        }
        if (!map) {
            fprintf(stderr, "errore: --map obbligatorio\n");
            return 1;
        }
        return cmd_build(argv[2], argv[3], map, size);
    }
    usage(argv[0]);
    return 1;
}
