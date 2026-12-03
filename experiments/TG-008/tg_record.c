/* Experimental per-process bounded recorder, no allocation or I/O in hooks.
 * No arguments or data values. Explicit capture window; longjmp may leave open spans. */
#include "postgres.h"
#include <dlfcn.h>
#include <time.h>
#include <stdint.h>
#define TG_CAP 65536U
#define NI __attribute__((no_instrument_function))
struct tg_event { uint64_t function, continuation, tick; uint32_t kind, reserved; };
struct tg_header { uint64_t magic, count, lost, clock_errors, mode, base, origin; };
StaticAssertDecl(sizeof(struct tg_event)==32, "event size");
StaticAssertDecl(sizeof(struct tg_header)==56, "header size");
static struct tg_event buffer[TG_CAP];
static struct tg_header header;
static uint32_t capacity;
static bool active;
void __cyg_profile_func_enter(void *fn, void *caller) NI;
void __cyg_profile_func_exit(void *fn, void *caller) NI;
int tg008_begin(int limit, int mode) NI;
void tg008_end(void) NI;
const void *tg008_header(void) NI;
const void *tg008_events(void) NI;
static uint64_t NI stamp(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) { header.clock_errors++; return 0; }
    return (uint64_t)ts.tv_sec * UINT64CONST(1000000000) + ts.tv_nsec;
}
int NI tg008_begin(int limit, int mode)
{
    Dl_info info;
    if (active || limit < 1 || limit > TG_CAP || mode < 0 || mode > 1 || !dladdr((void *)tg008_begin, &info)) return -1;
    memset(&header, 0, sizeof(header));
    header.magic = UINT64CONST(0x5447303038000001);
    header.mode = mode;
    header.base = (uintptr_t)info.dli_fbase;
    header.origin = stamp();
    capacity = limit;
    active = true;
    return 0;
}
void NI tg008_end(void) { active=false; }
const void *NI tg008_header(void) { return &header; }
const void *NI tg008_events(void) { return buffer; }
static inline void NI record(void *fn, void *caller, uint32_t kind)
{
    struct tg_event *e;
    if (!active) return;
    if (header.count == capacity) { header.lost++; return; }
    e = &buffer[header.count++];
    e->function = (uintptr_t)fn;
    e->continuation = (uintptr_t)caller;
    e->tick = header.mode ? stamp() : 0;
    e->kind = kind;
    e->reserved = 0;
}
void NI __cyg_profile_func_enter(void *fn, void *caller) { record(fn, caller, 1); }
void NI __cyg_profile_func_exit(void *fn, void *caller) { record(fn, caller, 2); }
