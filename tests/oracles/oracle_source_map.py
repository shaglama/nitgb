#!/usr/bin/env python3
"""oracle_source_map.py — checks a build's `source_map.json` against the `.npk` sources and `.asm` it names.

Usage (from the directory the cartridge was built in): oracle_source_map.py <source_map.json>...

Checks:
  1. For every `Code_f_npk__<module>__<name>` section, each row must name a file whose basename is `<module>.npk`,
     at a line that declares `<name>`.
  2. Required runtime/crt0 sections (`Vec_Rst0`, `Vec_VBlank`, `Cart_Header`, `ROM0_Boot`, `HRAM_OamDma`) must all
     appear in `source_map.json` and point at an existing `.npk` file.
  3. If the mapped `asm_file` exists, every mapped `asm_line` must point to a real non-empty, non-comment, non-label
     instruction/directive line in that `.asm` file.
Needs only the standard library.
"""

import json
import re
import sys
from pathlib import Path

CLONE_SUFFIXES = ("__r_vbl", "__r_stat", "__r_tim", "__r_sjoy")
REQUIRED_CRT0_SECTIONS = ("Vec_Rst0", "Vec_VBlank", "Cart_Header", "ROM0_Boot", "HRAM_OamDma")


def split_section(section: str) -> tuple[str, str] | None:
    """`Code_f_npk__ppu__r_ubg_ucol` -> (`ppu`, `r_bg_col`), undoing the symbol mangler's `_u` and `__`."""
    prefix = "Code_f_npk__"
    if not section.startswith(prefix):
        return None
    body = re.sub(r"_(.)", lambda m: {"u": "_", "_": "."}.get(m.group(1), m.group(0)), section[len(prefix):])
    module, _, name = body.partition(".")
    name = name.split(".")[0]
    for suffix in CLONE_SUFFIXES:
        name = name.removesuffix(suffix)
    return module, name


def check_map(path: str) -> list[str]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    payload = doc["payload"]
    entries = payload["entries"]
    asm_file = Path(payload["asm_file"])
    asm_lines = asm_file.read_text(encoding="utf-8").splitlines() if asm_file.is_file() else None

    spans = {(e["section_name"], e["npk_span"]["file"], e["npk_span"]["line"]) for e in entries}
    sections_present = {e["section_name"] for e in entries}
    errors: list[str] = []
    checked = 0

    for req_sec in REQUIRED_CRT0_SECTIONS:
        if req_sec not in sections_present:
            errors.append(f"{path}: missing SourceMapV1 rows for required crt0/vector/header/DMA section {req_sec}")

    for section, file, line in sorted(spans):
        fp = Path(file)
        if not fp.is_file():
            errors.append(f"{path}: section {section} maps to nonexistent file {file}")
            continue
        src_lines = fp.read_text(encoding="utf-8").splitlines()
        if line < 1 or line > len(src_lines):
            errors.append(f"{path}: section {section} maps to out-of-range line {file}:{line}")
            continue
        want = split_section(section)
        if want is None:
            continue
        module, name = want
        if fp.name != f"{module}.npk":
            errors.append(f"{path}: section {section} is mapped to {file}, not to {module}.npk")
            continue
        text = src_lines[line - 1]
        if not re.search(rf"\b(func|Rules<[^>]*>):{re.escape(name)}\b", text):
            errors.append(f"{path}: section {section} is mapped to {file}:{line}, which doesn't declare {name}")
            continue
        checked += 1

    if asm_lines is not None:
        for e in entries:
            ln = e["asm_line"]
            if ln < 1 or ln > len(asm_lines):
                errors.append(f"{path}: asm_line {ln} out of range for {asm_file} ({len(asm_lines)} lines)")
                break
            stripped = asm_lines[ln - 1].strip()
            if not stripped or stripped.startswith(";") or stripped.endswith(":") or stripped.startswith(("SECTION ", "LOAD ", "ENDL")):
                errors.append(f"{path}: asm_line {ln} ({e['section_name']}) points to non-instruction line {stripped!r}")
                break

    if checked == 0:
        errors.append(f"{path}: no function section maps to its declaration")
    if not errors:
        files = len({file for _, file, _ in spans})
        print(f"[oracle_source_map] PASS: {path}: {checked} functions + crt0/vectors/header/DMA in {files} files, {len(entries)} rows")
    return errors


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    errors = [err for path in sys.argv[1:] for err in check_map(path)]
    for err in errors:
        print(f"[oracle_source_map] FAIL: {err}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
