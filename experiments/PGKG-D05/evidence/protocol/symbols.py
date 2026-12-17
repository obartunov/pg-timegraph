"""ELF-derived broad observer pool; no single mechanism is preselected."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

NAMED_FUNCTIONS = {
    "ExecInsert",
    "ExecInsertIndexTuples",
    "table_tuple_insert",
    "index_insert",
    "heap_insert",
    "WaitForLockers",
    "WaitOnLock",
    "LockTransaction",
    "LockAcquire",
    "ProcSleep",
    "CheckDeadLock",
}


def symbol_pool(binary: str | Path) -> dict[str, Any]:
    binary = Path(binary)
    aliases: dict[int, list[dict[str, Any]]] = {}
    with binary.open("rb") as stream:
        elf = ELFFile(stream)
        if elf.header.e_type != "ET_DYN":
            raise ValueError("postgres must be a PIE ET_DYN executable")
        symbols = elf.get_section_by_name(".symtab")
        build_id = None
        for section in elf.iter_sections():
            if section.header.sh_type == "SHT_NOTE":
                for note in section.iter_notes():
                    if note.n_type == "NT_GNU_BUILD_ID":
                        build_id = note.n_desc
        for symbol in symbols.iter_symbols():
            name = symbol.name
            if symbol.entry.st_info.type != "STT_FUNC" or not symbol.entry.st_value:
                continue
            if not (name.startswith("_bt_") or name in NAMED_FUNCTIONS):
                continue
            aliases.setdefault(symbol.entry.st_value, []).append({
                "name": name, "rva": symbol.entry.st_value, "size": symbol.entry.st_size,
            })
    targets = []
    for rva, group in sorted(aliases.items()):
        group.sort(key=lambda item: (len(item["name"]), item["name"]))
        targets.append({**group[0], "aliases": [item["name"] for item in group]})
    return {
        "schema": "pgkg-d05-symbol-pool-v1",
        "selection": "all available _bt_* functions plus a registered generic executor/index/locking set",
        "binary": binary.name,
        "build_id": build_id,
        "target_count": len(targets),
        "named_function_count": len(NAMED_FUNCTIONS),
        "targets": targets,
        "limitations": [
            "Availability in the ELF symbol table does not establish activation or necessity.",
            "Aliases sharing one RVA are observed at one address.",
            "The pool is broad but not whole-system or whole-executor coverage.",
        ],
    }
