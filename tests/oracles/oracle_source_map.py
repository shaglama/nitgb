#!/usr/bin/env python3
"""oracle_source_map.py — checks a build's `source_map.json` against the `.npk` sources it names.

Usage (from the directory the cartridge was built in): oracle_source_map.py <source_map.json>...

For every `Code_f_npk__<module>__<name>` section, each row must name a file whose basename is `<module>.npk`, at a line
that declares `<name>`. A map whose rows all point at the entry file's 1:1 fails. Needs only the standard library.
"""

import json
import re
import sys
from pathlib import Path

CLONE_SUFFIXES = ("__r_vbl", "__r_stat", "__r_tim", "__r_sjoy")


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
    entries = json.loads(Path(path).read_text(encoding="utf-8"))["payload"]["entries"]
    spans = {(e["section_name"], e["npk_span"]["file"], e["npk_span"]["line"]) for e in entries}
    errors = []
    checked = 0
    for section, file, line in sorted(spans):
        want = split_section(section)
        if want is None:
            continue
        module, name = want
        if Path(file).name != f"{module}.npk":
            errors.append(f"{path}: section {section} is mapped to {file}, not to {module}.npk")
            continue
        text = Path(file).read_text(encoding="utf-8").splitlines()[line - 1]
        if not re.search(rf"\b(func|Rules<[^>]*>):{re.escape(name)}\b", text):
            errors.append(f"{path}: section {section} is mapped to {file}:{line}, which doesn't declare {name}")
            continue
        checked += 1
    if checked == 0:
        errors.append(f"{path}: no function section maps to its declaration")
    if not errors:
        files = len({file for _, file, _ in spans})
        print(f"[oracle_source_map] PASS: {path}: {checked} functions in {files} files, {len(entries)} rows")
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
