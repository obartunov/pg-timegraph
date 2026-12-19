PG_CONFIG ?= pg_config
TREFOR ?= trefor
SOURCE ?= generated/hstore_gin.c
TRACE ?= 0
ifeq ($(TRACE),1)
TRACE_CPP = -DHSTORE_TRF_TRACE
endif
.PHONY: all regen verify clean
all:
	cp "$(SOURCE)" pg/hstore_gin.c
	$(MAKE) -C pg USE_PGXS=1 PG_CONFIG="$(PG_CONFIG)" PG_CPPFLAGS="$(TRACE_CPP)" PG_CFLAGS=-Werror all
regen:
	python3 tools/generate.py "$(TREFOR)"
verify:
	python3 tests/check.py "$(PG_CONFIG)"
clean:
	$(MAKE) -C pg USE_PGXS=1 PG_CONFIG="$(PG_CONFIG)" clean
	rm -f pg/hstore_gin.c
