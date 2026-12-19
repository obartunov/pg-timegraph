# PostgreSQL Query Timegraph

Research corpus and reproducible experiments for Slonik. See STATE.md for current scope and NEXT. Historical experiment directories preserve original evidence; import commits are not original development history.

TG-008: selective native recorder and same-build Frida equivalence.

## Research collections
- [TimeGraph MVP and PGKG](timegraph/) — [original B02 semantic analysis](experiments/PGKG-B02-Semantic/), [independent runtime audit](experiments/PGKG-B02-audit/) and [hstore rollback counterexample](experiments/PGKG-B02-audit/ROLLBACK.md).

- [TREFOR-000a–h and two PostgreSQL extension examples](experiments/TREFOR-000/) — start with 000h for the two design trees that expand to identical C.
- [PGKG-B01](experiments/PGKG-B01/) — conditional structural knowledge on a reduced fixture.
- [TG-009b/C2](experiments/TG-009b-C2/STATE.md) — tuple versions, WAL order and the original failed hypothesis.

Run `python3 experiments/verify_20261219.py` from the repository root to verify the imported evidence offline. Use `--integrity-only` for the archive and checksum checks alone.

## Historical Trefor toolchain

[C Trefor 5.2.3](third_party/OpenStella/) includes the original C sources, examples, manual, upstream license and build instructions. Run `python3 experiments/verify_trefor.py` to build it and compare the regenerated outputs with the archived experiments. No network or PostgreSQL installation is needed for this check.
