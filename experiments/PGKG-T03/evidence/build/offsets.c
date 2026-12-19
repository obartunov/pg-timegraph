#include "postgres.h"
#include "access/gin_private.h"
#include <stddef.h>
#include <stdio.h>
#undef printf

#define PRINT_OFFSET(type, field) printf("  \"" #type "." #field "\": %zu,\n", offsetof(type, field))

/* Mirror of the file-local pendingPosition in ginget.c at the fixed commit. */
typedef struct pendingPositionMirror
{
    Buffer      pendingBuffer;
    OffsetNumber firstOffset;
    OffsetNumber lastOffset;
    ItemPointerData item;
    bool       *hasMatchKey;
} pendingPositionMirror;

int
main(void)
{
    printf("{\n");
    PRINT_OFFSET(GinScanKeyData, nentries);
    PRINT_OFFSET(GinScanKeyData, nuserentries);
    PRINT_OFFSET(GinScanKeyData, scanEntry);
    PRINT_OFFSET(GinScanKeyData, requiredEntries);
    PRINT_OFFSET(GinScanKeyData, nrequired);
    PRINT_OFFSET(GinScanKeyData, additionalEntries);
    PRINT_OFFSET(GinScanKeyData, nadditional);
    PRINT_OFFSET(GinScanKeyData, entryRes);
    PRINT_OFFSET(GinScanKeyData, boolConsistentFn);
    PRINT_OFFSET(GinScanKeyData, triConsistentFn);
    PRINT_OFFSET(GinScanKeyData, curItem);
    PRINT_OFFSET(GinScanKeyData, curItemMatches);
    PRINT_OFFSET(GinScanKeyData, recheckCurItem);
    PRINT_OFFSET(GinScanKeyData, isFinished);
    PRINT_OFFSET(GinScanEntryData, queryKey);
    PRINT_OFFSET(GinScanEntryData, queryCategory);
    PRINT_OFFSET(GinScanEntryData, isPartialMatch);
    PRINT_OFFSET(GinScanEntryData, searchMode);
    PRINT_OFFSET(GinScanEntryData, strategy);
    PRINT_OFFSET(GinScanEntryData, attnum);
    PRINT_OFFSET(GinScanEntryData, curItem);
    PRINT_OFFSET(GinScanEntryData, predictNumberResult);
    PRINT_OFFSET(pendingPositionMirror, item);
    printf("  \"sizeof.ItemPointerData\": %zu,\n", sizeof(ItemPointerData));
    printf("  \"sizeof.GinScanKeyData\": %zu,\n", sizeof(GinScanKeyData));
    printf("  \"sizeof.GinScanEntryData\": %zu\n", sizeof(GinScanEntryData));
    printf("}\n");
    return 0;
}
