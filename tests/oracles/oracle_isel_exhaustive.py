#!/usr/bin/env python3
"""oracle_isel_exhaustive.py — Python SM83 Math-Model Check & Live Headless PyBoy SM83 Execution Oracle (WP-41).

Runs two complementary verification stages:
  1. Exhaustive Python SM83 opcode-level model verification across all 65,536 `(i8, i8)` pairs
     (`xor $80; cp` signed comparison and `rlca; sbc a, a` sign-extension) plus 19,968 multi-high-byte
     `(i16, delta)` pairs (`add a, LOW; adc a, HIGH` two's-complement addition and `sub e; sbc a, d` borrow).
  2. Live emulated SM83 execution of `tests/oracles/isel_harness.npk` compiled via `nitgb` and run in
     headless `PyBoy 2.9.1`:
       - Asserts that `isel_harness.asm` contains the actual lowered SM83 instructions (`rlca`, `sbc a, a`,
         `adc a, $FF`, `sbc a, d`, `xor $80`, `.l_divpc_`, `.l_d16pbc_`, `cpl`, `sub b`) rather than constant-folded values.
       - Executes 9,216 live 16-bit page-crossing round-trips across high bytes `{$00, $01, $7F, $80, $FE, $FF}`
         plus runtime-unfolded signed 8-bit and 16-bit `sdiv`, `srem`, `icmp`, `sext`, and `sub` checks.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from pyboy import PyBoy


def sm83_sext_i8_to_u16(x_u8: int) -> int:
    """Models `ld l, a; rlca; sbc a, a; ld h, a` on Sharp SM83."""
    l_reg = x_u8 & 0xFF
    carry = (x_u8 >> 7) & 1
    h_reg = 0xFF if carry else 0x00
    return (h_reg << 8) | l_reg


def sm83_hl_add_imm16(hl_u16: int, imm_s16: int) -> int:
    """Models `add a, LOW(imm); ld l, a; ld a, h; adc a, HIGH(imm); ld h, a`."""
    imm_u16 = imm_s16 & 0xFFFF
    lo_sum = (hl_u16 & 0xFF) + (imm_u16 & 0xFF)
    carry = 1 if lo_sum > 0xFF else 0
    l_out = lo_sum & 0xFF
    h_out = ((hl_u16 >> 8) + ((imm_u16 >> 8) & 0xFF) + carry) & 0xFF
    return (h_out << 8) | l_out


def sm83_sub16_hl_de(hl_u16: int, de_u16: int) -> tuple[int, bool]:
    """Models `ld a, l; sub e; ld l, a; ld a, h; sbc a, d; ld h, a`."""
    lo_diff = (hl_u16 & 0xFF) - (de_u16 & 0xFF)
    borrow0 = 1 if lo_diff < 0 else 0
    l_out = lo_diff & 0xFF
    hi_diff = ((hl_u16 >> 8) & 0xFF) - ((de_u16 >> 8) & 0xFF) - borrow0
    borrow1 = hi_diff < 0
    h_out = hi_diff & 0xFF
    return ((h_out << 8) | l_out), borrow1


def sm83_slt_i8(a_u8: int, b_u8: int) -> bool:
    return ((a_u8 ^ 0x80) - (b_u8 ^ 0x80)) < 0


def sm83_slt_i16(hl_u16: int, de_u16: int) -> bool:
    borrow0 = 1 if ((hl_u16 & 0xFF) < (de_u16 & 0xFF)) else 0
    hi_cmp = (((hl_u16 >> 8) & 0xFF) ^ 0x80) - (((de_u16 >> 8) & 0xFF) ^ 0x80) - borrow0
    return hi_cmp < 0


def to_s8(u: int) -> int:
    return u - 256 if u >= 128 else u


def to_s16(u: int) -> int:
    return u - 65536 if u >= 32768 else u


def verify_exhaustive_math_models() -> None:
    for a in range(256):
        sa = to_s8(a)
        assert sm83_sext_i8_to_u16(a) == (sa & 0xFFFF), f"sext mismatch at {a}"
        for b in range(256):
            sb = to_s8(b)
            assert sm83_slt_i8(a, b) == (sa < sb), f"slt_i8 mismatch at ({sa}, {sb})"

    hi_bytes = [0x00, 0x01, 0x7F, 0x80, 0xFE, 0xFF]
    deltas = [-32768, -257, -256, -129, -128, -1, 0, 1, 127, 128, 255, 256, 32767]
    checked_16 = 0
    for hi in hi_bytes:
        for lo in range(256):
            base_u16 = (hi << 8) | lo
            base_s16 = to_s16(base_u16)
            for d in deltas:
                d_u16 = d & 0xFFFF
                d_s16 = to_s16(d_u16)
                got_add = sm83_hl_add_imm16(base_u16, d)
                exp_add = (base_u16 + d_u16) & 0xFFFF
                assert got_add == exp_add, f"hl_add_imm16({base_u16:#06x}, {d}) -> {got_add:#06x} != {exp_add:#06x}"

                got_sub, got_ult = sm83_sub16_hl_de(base_u16, d_u16)
                exp_sub = (base_u16 - d_u16) & 0xFFFF
                assert got_sub == exp_sub, f"sub16({base_u16:#06x}, {d_u16:#06x}) -> {got_sub:#06x} != {exp_sub:#06x}"
                assert got_ult == (base_u16 < d_u16)
                assert sm83_slt_i16(base_u16, d_u16) == (base_s16 < d_s16)
                checked_16 += 1

    assert sm83_hl_add_imm16(0x0105, -1) == 0x0104
    print(f"[oracle_isel_exhaustive] Python SM83 opcode model: 65,536 i8 pairs + {checked_16:,} i16 pairs verified.")


REQUIRED_ASM_PATTERNS = (
    "rlca",
    "sbc a, a",
    "adc a, $FF",
    "sbc a, d",
    "xor $80",
    ".l_divpc_",
    ".l_d16pbc_",
    "cpl",
    "sub b",
)


def verify_live_sm83_pyboy(repo_root: Path, nitgb_bin: Path) -> None:
    harness_npk = repo_root / "tests" / "oracles" / "isel_harness.npk"
    with tempfile.TemporaryDirectory(prefix="nitgb_isel_oracle_") as td:
        tdir = Path(td)
        (tdir / "sdk").symlink_to(repo_root / "sdk")
        src_dir = tdir / "tests" / "oracles"
        src_dir.mkdir(parents=True)
        (src_dir / "isel_harness.npk").write_text(harness_npk.read_text(encoding="utf-8"), encoding="utf-8")
        sub_manifest = src_dir / "nitgb.toml"
        sub_manifest.write_text(
            '[package]\nname = "isel_harness"\nentry = "isel_harness.npk"\n\n'
            '[cartridge]\ntitle = "ISEL HARNESS"\nmbc = "rom_only"\nrom_banks = 2\n',
            encoding="utf-8",
        )
        rom_path = tdir / "isel_harness.gb"
        asm_path = tdir / "isel_harness.asm"
        rep_dir = tdir / "reports"
        rep_dir.mkdir(parents=True)
        cmd = [str(nitgb_bin), "build", str(sub_manifest), "-o", str(rom_path), "--emit-asm", str(asm_path), "--report-dir", str(rep_dir)]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            sys.stderr.write(res.stdout + "\n" + res.stderr + "\n")
            raise AssertionError(f"nitgb build failed on isel_harness.npk (rc={res.returncode})")

        # Assert emitted SM83 assembly actually contains the lowered instruction sequences (not folded away by opt)
        asm_txt = asm_path.read_text(encoding="utf-8")
        for pat in REQUIRED_ASM_PATTERNS:
            assert pat in asm_txt, f"isel_harness.asm missing lowered SM83 instruction {pat!r} (folded away by opt?)"

        pb = PyBoy(str(rom_path), window="null", sound_emulated=False)
        try:
            for _ in range(2500):
                pb.tick(1, False)
                if pb.memory[0xC100] in (0xA5, 0xEE):
                    break
            magic = pb.memory[0xC100]
            fail_code = pb.memory[0xC101]
            cases = (pb.memory[0xC102] << 8) | pb.memory[0xC103]
            last_res16 = pb.memory[0xC104] | (pb.memory[0xC105] << 8)
            assert magic == 0xA5 and fail_code == 0, (
                f"Emulated SM83 harness failed: magic={magic:#04x}, fail_code={fail_code}, last_res16={last_res16:#06x}"
            )
            assert cases == 6 * 256 * 6, f"Expected 9,216 live emulated SM83 page-crossing cases, got {cases}"
            assert last_res16 == 260, f"Expected $0105 + (-1) == 260 ($0104), got {last_res16}"
            print(
                f"[oracle_isel_exhaustive] Headless PyBoy SM83 execution PASS "
                f"({cases:,} i16 page-crossing cases + unfolded i8/i16 sdiv/srem/icmp/sext verified)!"
            )
        finally:
            pb.stop(save=False)


def require_nitgb_bin() -> Path:
    raw = os.environ.get("NITGB_BIN", "").strip()
    if not raw:
        raise RuntimeError("NITGB_BIN environment variable is required (path to compiled nitgb binary)")
    p = Path(raw)
    if not (p.is_file() and os.access(p, os.X_OK)):
        raise RuntimeError(f"NITGB_BIN does not point to an executable binary: {p}")
    return p


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    nitgb_bin = require_nitgb_bin()
    verify_exhaustive_math_models()
    verify_live_sm83_pyboy(repo_root, nitgb_bin)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
