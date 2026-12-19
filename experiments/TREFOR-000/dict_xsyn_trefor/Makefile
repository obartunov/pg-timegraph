EXTENSION = dict_xsyn
MODULE_big = dict_xsyn
OBJS = dict_xsyn.o
DATA = dict_xsyn--1.0.sql
DATA_TSEARCH = xsyn_sample.rules
REGRESS = dict_xsyn
SOURCE ?= generated/dict_xsyn.c
TREFOR ?= trefor
PG_CONFIG ?= pg_config
ifeq ($(TRACE),1)
PG_CPPFLAGS += -DXSYN_TRACE
endif
EXTRA_CLEAN = dict_xsyn.c
PGXS := $(shell $(PG_CONFIG) --pgxs)
include $(PGXS)

.PHONY: regen verify FORCE
regen:
	python3 tools/generate.py "$(TREFOR)"

verify:
	python3 tests/check.py "$(PG_CONFIG)"

# Always copy the selected source so changes of TRACE or SOURCE rebuild.
dict_xsyn.c: FORCE
	cp "$(SOURCE)" $@
