#!/usr/bin/env python3
"""oracle_overflow_trap.py — Live Emulated SM83 Overflow-Trap & Control Cartridge Oracle (N1 / F5).

Compiles four real Nitpick cartridges via `nitgb build` and executes their `.gb` ROMs on a real DMG
emulator (`PyBoy` if installed, or `nitdmg` via `NITDMG` / `PATH` when `PyBoy` is absent):
  1. `u8_overflow`: runtime-unfolded `200u8 + 100u8` (`@llvm.uadd.with.overflow.i8`) — MUST halt in
     `f_nitgb_trap` with `h_trap_code == $0E` (14) and `rBGP == $FF`, never writing `$A5` to `$C100`.
  2. `u8_control`:  runtime-unfolded `100u8 + 100u8` — MUST NOT trap (`h_trap_code == 0`, `rBGP == $E4`),
     writes `$A5` to `$C100` and `200` to `$C102`, and keeps running.
  3. `i16_overflow`: runtime-unfolded `32700i16 + 100i16` (`@llvm.sadd.with.overflow.i16`) — MUST halt
     in `f_nitgb_trap` with `h_trap_code == $0E` and `rBGP == $FF`, never writing `$A5` to `$C100`.
  4. `i16_control`:  runtime-unfolded `32600i16 + 100i16` — MUST NOT trap, writes `$A5` to `$C100` and
     `32700` to `$C102..$C103`, and keeps running.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Machine code of `f_nitgb_trap`:
#   di ; ldh [$FF8B], a ; ld a, $FF ; ldh [$FF47], a ; .l_trap_hold: jr .l_trap_hold
TRAP_SEQ = bytes([0xF3, 0xE0, 0x8B, 0x3E, 0xFF, 0xE0, 0x47, 0x18, 0xFE])


def make_u8_cartridge_npk(init_val: int) -> str:
    return f"""mod:ov_test;

use "../sdk/lib.npk".*;

pub struct:GameState = {{
    uint8:magic;
    uint8:ticks;
    uint8:val;
}};

pub func:on_init = NIL(LcdOffToken->:_~lcd, GameState->:s) never fails {{
    (<-s).magic = 0u8;
    (<-s).ticks = 0u8;
    (<-s).val   = {init_val}u8;
    pass NIL;
}};

pub func:on_update = NIL(GameState->:s) never fails {{
    if (s.ticks == 0u8) {{
        uint8:z = raw nitgb_hw_mmio_read(R_SCY);
        uint8:a = s.val ^ z;
        uint8:b = 100u8 ^ z;
        uint8:sum = a + b;
        (<-s).val = sum;
        (<-s).magic = 165u8;
    }}
    (<-s).ticks = s.ticks +% 1u8;
    pass NIL;
}};

pub func:on_vblank = NIL(VBlankToken->:_~vbl, GameState->:_~s) never fails {{
    pass NIL;
}};

func:main = int32(cstring[]:_~argv) {{
    exit 0i32;
}};

func:failsafe = int32(Error:e) {{
    pick (e) {{
        (OutOfBounds)       {{ exit 84i32; }},
        (IntOverflow)       {{ exit 83i32; }},
        (DivByZero)         {{ exit 86i32; }},
        (DivOverflow)       {{ exit 87i32; }},
        (ShiftRange)        {{ exit 85i32; }},
        (LimitViolated)     {{ exit 81i32; }},
        (DecreasesViolated) {{ exit 99i32; }},
        (HeapOom)           {{ exit 92i32; }},
        (HeapBadRequest)    {{ exit 91i32; }},
        (StackExhausted)    {{ exit 97i32; }},
        (MachineFault)      {{ exit 98i32; }},
        (Unreachable)       {{ exit 95i32; }},
        (WildLeak)          {{ exit 96i32; }},
        (DriverLeak)        {{ exit 94i32; }},
        (*)                 {{ exit 99i32; }}
    }}
    exit 9i32;
}};
"""


def make_i16_cartridge_npk(init_val: int) -> str:
    return f"""mod:ov_test;

use "../sdk/lib.npk".*;

pub struct:GameState = {{
    uint8:magic;
    uint8:ticks;
    int16:val;
}};

pub func:on_init = NIL(LcdOffToken->:_~lcd, GameState->:s) never fails {{
    (<-s).magic = 0u8;
    (<-s).ticks = 0u8;
    (<-s).val   = {init_val}i16;
    pass NIL;
}};

pub func:on_update = NIL(GameState->:s) never fails {{
    if (s.ticks == 0u8) {{
        uint8:z8 = raw nitgb_hw_mmio_read(R_SCY);
        int16:z16 = z8 => int16;
        int16:a = s.val ^ z16;
        int16:b = 100i16 ^ z16;
        int16:sum = a + b;
        (<-s).val = sum;
        (<-s).magic = 165u8;
    }}
    (<-s).ticks = s.ticks +% 1u8;
    pass NIL;
}};

pub func:on_vblank = NIL(VBlankToken->:_~vbl, GameState->:_~s) never fails {{
    pass NIL;
}};

func:main = int32(cstring[]:_~argv) {{
    exit 0i32;
}};

func:failsafe = int32(Error:e) {{
    pick (e) {{
        (OutOfBounds)       {{ exit 84i32; }},
        (IntOverflow)       {{ exit 83i32; }},
        (DivByZero)         {{ exit 86i32; }},
        (DivOverflow)       {{ exit 87i32; }},
        (ShiftRange)        {{ exit 85i32; }},
        (LimitViolated)     {{ exit 81i32; }},
        (DecreasesViolated) {{ exit 99i32; }},
        (HeapOom)           {{ exit 92i32; }},
        (HeapBadRequest)    {{ exit 91i32; }},
        (StackExhausted)    {{ exit 97i32; }},
        (MachineFault)      {{ exit 98i32; }},
        (Unreachable)       {{ exit 95i32; }},
        (WildLeak)          {{ exit 96i32; }},
        (DriverLeak)        {{ exit 94i32; }},
        (*)                 {{ exit 99i32; }}
    }}
    exit 9i32;
}};
"""


def build_cartridge(repo_root: Path, nitgb_bin: Path, tdir: Path, slug: str, npk_src: str) -> tuple[Path, Path]:
    cdir = tdir / slug / "cart"
    cdir.mkdir(parents=True)
    (tdir / slug / "sdk").symlink_to(repo_root / "sdk")
    (cdir / "ov_test.npk").write_text(npk_src, encoding="utf-8")
    manifest = cdir / "nitgb.toml"
    manifest.write_text(
        '[package]\nname = "ov_test"\nentry = "ov_test.npk"\n\n'
        '[cartridge]\ntitle = "OV TEST"\nmbc = "rom_only"\nrom_banks = 2\n',
        encoding="utf-8",
    )
    rom_path = tdir / f"{slug}.gb"
    asm_path = tdir / f"{slug}.asm"
    rep_dir = tdir / f"rep_{slug}"
    rep_dir.mkdir(parents=True)
    res = subprocess.run(
        [str(nitgb_bin), "build", str(manifest), "-o", str(rom_path), "--emit-asm", str(asm_path), "--report-dir", str(rep_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        sys.stderr.write(res.stdout + "\n" + res.stderr + "\n")
        raise AssertionError(f"nitgb build failed for {slug} (rc={res.returncode})")

    asm_txt = asm_path.read_text(encoding="utf-8")
    assert "f_nitgb_trap::" in asm_txt, f"{slug}: missing f_nitgb_trap:: in emitted asm"
    assert "h_trap_code::" in asm_txt, f"{slug}: missing h_trap_code:: in emitted asm"
    assert "ld a, $0E" in asm_txt and "jp f_nitgb_trap" in asm_txt, (
        f"{slug}: overflow trap branch missing or constant-folded away!"
    )
    return rom_path, asm_path


def verify_with_pyboy(slug: str, rom_path: Path, expect_trap: bool, expect_val: int, is_16bit: bool) -> None:
    from pyboy import PyBoy

    pb = PyBoy(str(rom_path), window="null", sound_emulated=False)
    try:
        for _ in range(220):
            pb.tick(1, False)
        trap_code = pb.memory[0xFF8B]
        bgp = pb.memory[0xFF47]
        magic = pb.memory[0xC100]
        ticks0 = pb.memory[0xC101]
        for _ in range(10):
            pb.tick(1, False)
        ticks1 = pb.memory[0xC101]

        if expect_trap:
            assert trap_code == 0x0E, f"{slug}: expected h_trap_code == $0E (14), got {trap_code:#04x}"
            assert bgp == 0xFF, f"{slug}: expected rBGP == $FF on trap, got {bgp:#04x}"
            assert magic == 0, f"{slug}: post-overflow magic $C100 was written ({magic:#04x}) despite overflow!"
            assert ticks0 == 0 and ticks1 == 0, f"{slug}: cartridge kept ticking after overflow ({ticks0} -> {ticks1})!"
        else:
            assert trap_code == 0, f"{slug}: control cartridge trapped with code {trap_code:#04x}!"
            assert bgp == 0xE4, f"{slug}: control cartridge rBGP={bgp:#04x} != $E4!"
            assert magic == 0xA5, f"{slug}: control cartridge did not write $A5 to $C100 (got {magic:#04x})!"
            assert ticks1 != ticks0, f"{slug}: control cartridge stopped ticking ({ticks0} -> {ticks1})!"
            if is_16bit:
                got_val = pb.memory[0xC102] | (pb.memory[0xC103] << 8)
                if got_val >= 32768:
                    got_val -= 65536
            else:
                got_val = pb.memory[0xC102]
            assert got_val == expect_val, f"{slug}: expected val={expect_val}, got {got_val}"
    finally:
        pb.stop(save=False)


TRACE_RE = re.compile(
    r"A:([0-9A-F]{2}).*H:([0-9A-F]{2}) L:([0-9A-F]{2}).*PC:([0-9A-F]{4}) PCMEM:([0-9A-F]{2}),([0-9A-F]{2}),([0-9A-F]{2})"
)


def verify_with_nitdmg(nitdmg_bin: str, slug: str, rom_path: Path, expect_trap: bool) -> None:
    rom_bytes = rom_path.read_bytes()
    trap_addr = rom_bytes.find(TRAP_SEQ, 0, 0x4000)
    assert trap_addr >= 0, f"{slug}: could not locate f_nitgb_trap machine code in ROM0"
    hold_addr = trap_addr + 7  # `.l_trap_hold: jr .l_trap_hold` (`18 FE`)

    trace_path = rom_path.with_suffix(".trace")
    # Boot WRAM clear ($2000 B * 40 T = 327,680 T ~= 4.7 frames) + on_init + several on_update frames.
    res = subprocess.run(
        [nitdmg_bin, str(rom_path), "--frame", "12", "--trace", str(trace_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    # Note: nitdmg exits 30 (WildLeak on its reassigned stderr NioW) after flushing and closing `--trace`.
    assert res.returncode in (0, 30) and trace_path.is_file() and trace_path.stat().st_size > 0, (
        f"{slug}: nitdmg failed (rc={res.returncode}):\n{res.stdout}\n{res.stderr}"
    )

    entered_trap_with_0e = False
    wrote_magic_a5 = False
    tail_pcs: list[int] = []
    tail_as: list[int] = []
    hold_hits = 0
    halt_hits = 0

    with trace_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            m = TRACE_RE.search(line)
            if not m:
                continue
            a = int(m.group(1), 16)
            hl = (int(m.group(2), 16) << 8) | int(m.group(3), 16)
            pc = int(m.group(4), 16)
            b0, b1, b2 = int(m.group(5), 16), int(m.group(6), 16), int(m.group(7), 16)

            if pc == trap_addr and a == 0x0E:
                entered_trap_with_0e = True
            if pc == hold_addr:
                hold_hits += 1
            if b0 == 0x76:  # HALT in main frame loop
                halt_hits += 1
            if a == 0xA5 and ((b0 == 0xEA and b1 == 0x00 and b2 == 0xC1) or (b0 == 0x77 and hl == 0xC100)):
                wrote_magic_a5 = True
            tail_pcs.append(pc)
            tail_as.append(a)
            if len(tail_pcs) > 16:
                tail_pcs.pop(0)
                tail_as.pop(0)

    if expect_trap:
        assert entered_trap_with_0e, f"{slug}: CPU never entered f_nitgb_trap (${trap_addr:04X}) with A=$0E!"
        assert hold_hits >= 10, f"{slug}: CPU did not loop at .l_trap_hold (${hold_addr:04X}) (hits={hold_hits})"
        assert all(p == hold_addr for p in tail_pcs), f"{slug}: tail PCs did not stay halted at ${hold_addr:04X}: {tail_pcs}"
        assert all(av == 0xFF for av in tail_as), f"{slug}: expected A=$FF (rBGP) in trap hold loop, got {tail_as}"
        assert not wrote_magic_a5, f"{slug}: post-overflow magic $A5 was written to $C100 despite overflow!"
    else:
        assert not entered_trap_with_0e and hold_hits == 0, f"{slug}: control cartridge unexpectedly entered f_nitgb_trap!"
        assert wrote_magic_a5, f"{slug}: control cartridge did not write $A5 to $C100!"
        assert halt_hits >= 3, f"{slug}: control cartridge did not keep running main frame loop (halt_hits={halt_hits})!"


def require_nitgb_bin() -> Path:
    raw = os.environ.get("NITGB_BIN", "").strip()
    if not raw:
        raise RuntimeError("NITGB_BIN environment variable is required (path to compiled nitgb binary)")
    p = Path(raw)
    if not (p.is_file() and os.access(p, os.X_OK)):
        raise RuntimeError(f"NITGB_BIN does not point to an executable binary: {p}")
    return p


def detect_emulator() -> tuple[str, str | None]:
    try:
        import pyboy  # noqa: F401
        return "pyboy", None
    except ImportError:
        pass
    nitdmg = os.environ.get("NITDMG", "").strip() or shutil.which("nitdmg")
    if nitdmg and os.access(nitdmg, os.X_OK):
        return "nitdmg", nitdmg
    raise RuntimeError(
        "No DMG emulator available: install PyBoy 2.9.1 or set NITDMG=/path/to/nitdmg"
    )


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    nitgb_bin = require_nitgb_bin()
    emu_kind, emu_bin = detect_emulator()

    cases = [
        ("u8_overflow",  make_u8_cartridge_npk(200),    True,  0,     False),
        ("u8_control",   make_u8_cartridge_npk(100),    False, 200,   False),
        ("i16_overflow", make_i16_cartridge_npk(32700), True,  0,     True),
        ("i16_control",  make_i16_cartridge_npk(32600), False, 32700, True),
    ]

    with tempfile.TemporaryDirectory(prefix="nitgb_ov_trap_") as td:
        tdir = Path(td)
        for slug, src, expect_trap, expect_val, is_16bit in cases:
            rom_path, _asm_path = build_cartridge(repo_root, nitgb_bin, tdir, slug, src)
            if emu_kind == "pyboy":
                verify_with_pyboy(slug, rom_path, expect_trap, expect_val, is_16bit)
            else:
                assert emu_bin is not None
                verify_with_nitdmg(emu_bin, slug, rom_path, expect_trap)
            verdict = "TRAPPED ($0E, rBGP=$FF, halted)" if expect_trap else "CONTROL OK (no trap, magic=$A5)"
            print(f"[oracle_overflow_trap] {slug} ({emu_kind}): {verdict} PASS!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
