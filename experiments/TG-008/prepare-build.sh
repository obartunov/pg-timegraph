#!/bin/bash
# Applies only to a freshly extracted, isolated kit; no global installation.
set -euo pipefail
D=$(realpath "$1"); TOOLS=$(realpath "$2"); R=$(cd "$(dirname "$0")" && pwd)
S=$D/src
sed -i "s@/tmp/pg-dev-kit/src@$S@g; s@^BISON = /usr/bin/bison@BISON = $TOOLS/usr/bin/bison@; s@^FLEX = /usr/bin/flex@FLEX = $TOOLS/usr/bin/flex@" "$S/src/Makefile.global"
cp "$R/tg_record.c" "$S/src/backend/utils/misc/tg_record.c"
printf '\nOBJS += tg_record.o\n' > "$S/src/backend/utils/misc/tg008-objects.mk"
sed -i '/^include $(top_srcdir)\/src\/backend\/common.mk/i include tg008-objects.mk' "$S/src/backend/utils/misc/Makefile"
printf '\nnumeric.o: CFLAGS += -finstrument-functions -finstrument-functions-exclude-file-list=src/include,/usr/include\n' >> "$S/src/backend/utils/adt/Makefile"
printf '\nnodeAgg.o nodeIndexscan.o: CFLAGS += -finstrument-functions -finstrument-functions-exclude-file-list=src/include,/usr/include\n' >> "$S/src/backend/executor/Makefile"
