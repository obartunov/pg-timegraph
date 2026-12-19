# C Trefor 5.2.3 (May 2009)

This is the historical C preprocessor used to generate the TREFOR-000 examples in pg-timegraph. The C implementation is credited to Vlad Popolitov in [the manual](trefor/trefor.tex). The manual also describes the original Fortran implementation, authors and later additions. See the [HTML manual](trefor/trefor.html) and [original build notes](trefor/README).

## Origin

- [OpenStella source snapshot](https://github.com/sblinnikov/OpenStella/tree/6c6ad649a9987595da7fc57e735f640c5375e329/trefor)
- Upstream commit `6c6ad649a9987595da7fc57e735f640c5375e329`
- Original Git tree `999915e2820819f2a46ac451508f23b086213dcb` for the complete 39-file directory `trefor/`
- [LICENSE](LICENSE) is copied verbatim from the root of that revision of OpenStella. Source notices remain intact.
- SHA256SUMS covers the original directory and license. This README and SHA256SUMS were added for preservation. No upstream files were edited.

## Offline build

Tested with Linux x86-64, GNU make and GCC 14.2. Run from the directory containing this README. Build in a separate directory because configuration generates headers.

```sh
set -eu
sha256sum -c SHA256SUMS
build=$(mktemp -d)
cp -R trefor "$build/src"
make -C "$build/src" conf CCOPT=-std=gnu89 </dev/null
make -C "$build/src" trefor CCOPT=-std=gnu89
printf 'Executable %s\n' "$build/src/trefor"
```

To translate a local input, run `"$build/src/trefor" example.trf` in a scratch directory with that file. The default output suffix is .f even for a C target. The separate trf wrapper and Fortran 95 variants have not been tested here. This snapshot includes source only.

## Check the research collection

In a checkout of pg-timegraph, run `python3 experiments/verify_trefor.py` from the repository root. This builds the preprocessor in a temporary directory, translates all saved .trf inputs and compares the generated outputs with the archived bytes. Timestamped .lst files are not comparison targets. The standalone source tarball omits the repository's experiment fixtures.
