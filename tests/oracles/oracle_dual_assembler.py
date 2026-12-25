#!/usr/bin/env python3
"""oracle_dual_assembler.py — 9-Rule SM83 Dialect & Dual-Assembler Byte-Identity Oracle (WP-42).

Audits all 6 Trophy Cartridges (`01_hello_dmg` .. `06_carbon_core_npk`):
  1. Verifies generated `.asm` satisfies all 9 `nitsm83` / `RGBDS 1.0.4` dialect rules
     (fixed `ROM0[$0000]` & `ROM0[$0100]`, inline pre-`SP`/pre-`call` `$C000..$DFFF` + `$FF8A..$FFFE`
     clear under `di`, `LOAD "HRAM_OamDma"` with `ASSERT (h_oam_dma_end - h_oam_dma) <= 10`, valueless `ds`
     in RAM sections, and reserved-word prefix shield on every label line).
  2. Verifies 48 zero bytes at `$0104..$0133` (`NITGB-VERIFY-005` zero-bundled-logo invariant).
  3. Re-assembles every emitted `.asm` directly with `RGBDS` (`rgbasm` + `rgblink -d [-t] -p 0` +
     `rgbfix -f hg -p 0 -t <TITLE> -m <MBC>`) and (when `nitsm83` is on `PATH` or `NITSM83`) `nitsm83`,
     printing explicit `SKIPPED` for the `nitsm83` comparison when `nitsm83` is absent.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

CARTRIDGES = [
    ("01_hello_dmg", "HELLO DMG", "rom_only", 0x00, True, 32768),
    ("02_joypad_sprites", "JOY SPRITES", "rom_only", 0x00, True, 32768),
    ("03_dual_lyc_hud", "DUAL LYC HUD", "rom_only", 0x00, True, 32768),
    ("04_chiptune_apu", "CHIPTUNE APU", "rom_only", 0x00, True, 32768),
    ("05_mbc5_banked_world", "MBC5 WORLD", "mbc5", 0x19, False, 65536),
    ("06_carbon_core_npk", "CARBON CORE NPK", "mbc5", 0x19, False, 65536),
]

LABEL_RE = re.compile(r"^([A-Za-z_.][A-Za-z0-9_]*)::?$")
ALLOWED_PREFIXES = ("f_", "k_", "v_", "h_", ".l_")


def audit_asm_spec(name: str, asm_text: str) -> None:
    assert 'SECTION "Vec_Rst0", ROM0[$0000]' in asm_text, f"{name}: missing fixed ROM0[$0000] vector section"
    assert 'SECTION "Cart_Header", ROM0[$0100]' in asm_text, f"{name}: missing fixed ROM0[$0100] header section"
    assert 'LOAD "HRAM_OamDma", HRAM[$FF80]' in asm_text, f"{name}: missing HRAM[$FF80] OAM DMA LOAD block"
    assert "ASSERT (h_oam_dma_end - h_oam_dma) <= 10" in asm_text, f"{name}: missing <=10B DMA ASSERT"
    assert "Made with Gemini 4 Carbon" in asm_text, f"{name}: missing Gemini 4 Carbon header comment"

    idx_entry = asm_text.index("f_nitgb_boot::")
    idx_sp = asm_text.index("ld sp, v_stack_top", idx_entry)
    pre_sp = asm_text[idx_entry:idx_sp]
    assert "di" in pre_sp and "$C000" in pre_sp and "$FF8A" in pre_sp, f"{name}: inline RAM clear not before ld sp"
    assert "\n    call " not in pre_sp and "\n    push " not in pre_sp, f"{name}: call/push before ld sp!"

    in_ram_section = False
    for raw_line in asm_text.splitlines():
        code_line = raw_line.split(";", 1)[0].strip()
        if not code_line:
            continue
        if code_line.startswith("SECTION "):
            in_ram_section = ("WRAM0" in code_line) or ("HRAM" in code_line and 'LOAD "' not in code_line)
        if code_line.startswith('LOAD "'):
            in_ram_section = False
        if in_ram_section and code_line.startswith("ds "):
            assert "," not in code_line, f"{name}: valued ds inside RAM section forbidden by nitsm83: {code_line}"
        if code_line.endswith(":"):
            m = LABEL_RE.match(code_line)
            assert m is not None, f"{name}: malformed SM83 label syntax {code_line!r}"
            sym = m.group(1)
            assert sym.startswith(ALLOWED_PREFIXES), f"{name}: unshielded symbol {sym!r}"


def verify_cartridge(
    repo_root: Path,
    nitgb_bin: Path,
    rgbasm: str,
    rgblink: str,
    rgbfix: str,
    nitsm83: str | None,
    spec: tuple[str, str, str, int, bool, int],
) -> None:
    slug, _title, mbc_str, mbc_hex, is_tiny, expected_bytes = spec
    manifest = repo_root / "examples" / slug / "nitgb.toml"

    with tempfile.TemporaryDirectory(prefix=f"nitgb_dual_{slug}_") as td:
        tdir = Path(td)
        rom_driver = tdir / f"{slug}_driver.gb"
        asm_path = tdir / "game.asm"
        rep_dir = tdir / "reports"
        rep_dir.mkdir(parents=True)
        res = subprocess.run(
            [str(nitgb_bin), "build", str(manifest), "-o", str(rom_driver), "--emit-asm", str(asm_path), "--report-dir", str(rep_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"{slug} build failed:\n{res.stdout}\n{res.stderr}"
        assert asm_path.is_file(), f"{slug}: missing {asm_path}"
        audit_asm_spec(slug, asm_path.read_text(encoding="utf-8"))

        rom_bytes = rom_driver.read_bytes()
        assert len(rom_bytes) == expected_bytes, f"{slug}: expected {expected_bytes} B, got {len(rom_bytes)} B"
        assert rom_bytes[0x0104:0x0134] == (b"\x00" * 48), f"{slug}: non-zero bytes in $0104..$0133 logo slot!"

        raw_hdr_title = rom_bytes[0x0134:0x0144].rstrip(b"\x00").decode("ascii")

        obj_p = tdir / "ref.o"
        rom_rgb = tdir / "ref_rgbds.gb"
        subprocess.run([rgbasm, "-o", str(obj_p), str(asm_path)], check=True)
        link_cmd = [rgblink, "-d", "-p", "0"]
        if is_tiny:
            link_cmd.append("-t")
        link_cmd.extend(["-o", str(rom_rgb), str(obj_p)])
        subprocess.run(link_cmd, check=True)
        subprocess.run(
            [rgbfix, "-f", "hg", "-p", "0", "-t", raw_hdr_title, "-m", f"0x{mbc_hex:02X}", str(rom_rgb)],
            check=True,
        )
        assert rom_rgb.read_bytes() == rom_bytes, f"{slug}: driver ROM != clean RGBDS oracle ROM!"

        if nitsm83:
            rom_nit = tdir / "ref_nitsm83.gb"
            nit_cmd = [nitsm83, str(asm_path), "-o", str(rom_nit), "--dmg", "--cartridge", mbc_str, "--pad", "0", "--title", raw_hdr_title]
            if is_tiny:
                nit_cmd.append("--tiny")
            subprocess.run(nit_cmd, check=True)
            assert rom_nit.read_bytes() == rom_bytes, f"{slug}: nitsm83 ROM != RGBDS ROM!"
            print(f"[oracle_dual_assembler] {slug}: 9-rule dialect + 48B zero-logo + RGBDS/nitsm83 byte-identical ROM ({expected_bytes} B) PASS!")
        else:
            print(f"[oracle_dual_assembler] {slug}: 9-rule dialect + 48B zero-logo + RGBDS byte-identical ROM ({expected_bytes} B) PASS (nitsm83: SKIPPED)")


def require_nitgb_bin() -> Path:
    raw = os.environ.get("NITGB_BIN", "").strip()
    if not raw:
        raise RuntimeError("NITGB_BIN environment variable is required (path to compiled nitgb binary)")
    p = Path(raw)
    if not (p.is_file() and os.access(p, os.X_OK)):
        raise RuntimeError(f"NITGB_BIN does not point to an executable binary: {p}")
    return p


def require_tool(primary_key: str, fallback_key: str, bin_name: str) -> str:
    for key in (primary_key, fallback_key):
        override = os.environ.get(key, "").strip()
        if override and os.access(override, os.X_OK):
            return override
    found = shutil.which(bin_name)
    if not found:
        raise RuntimeError(f"Required tool {bin_name!r} not found on PATH (or via {primary_key} / {fallback_key})")
    return found


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    nitgb_bin = require_nitgb_bin()
    rgbasm = require_tool("RGBASM", "NITGB_RGBASM", "rgbasm")
    rgblink = require_tool("RGBLINK", "NITGB_RGBLINK", "rgblink")
    rgbfix = require_tool("RGBFIX", "NITGB_RGBFIX", "rgbfix")
    nitsm83 = (
        os.environ.get("NITSM83", "").strip()
        or os.environ.get("NITGB_NITSM83", "").strip()
        or shutil.which("nitsm83")
    )
    if nitsm83 and not os.access(nitsm83, os.X_OK):
        nitsm83 = None

    if not nitsm83:
        print("[oracle_dual_assembler] Dual-assembler nitsm83 comparison: SKIPPED (nitsm83 not found on PATH or NITSM83; running 9-rule dialect + RGBDS verification).")

    for spec in CARTRIDGES:
        verify_cartridge(repo_root, nitgb_bin, rgbasm, rgblink, rgbfix, nitsm83, spec)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
