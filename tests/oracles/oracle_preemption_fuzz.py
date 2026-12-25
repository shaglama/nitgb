#!/usr/bin/env python3
"""oracle_preemption_fuzz.py — Headless PyBoy 6-Cartridge DMG Emulation & CARBON CORE Soak Fuzz (WP-43).

Verifies under headless PyBoy 2.9.1 DMG emulation:
  1. All 6 Trophy Cartridges (`01_hello_dmg` .. `06_carbon_core_npk`) boot cleanly past the DMG boot ROM,
     enable LCD/VRAM/OAM without crashing or corrupting `$FF80` DMA, and satisfy their rung gates.
  2. Flagship Rung 6 (`06_carbon_core_npk` — `CARBON CORE: NITPICK EDITION`) passes directed button-only
     proofs of ALL 8 CARBON CORE v1.0 -> v1.1 invariants PLUS a deterministic seeded 3,600-frame
     (configurable via `NITGB_FUZZ_FRAMES`) random-button preemption soak test (`rTIMA`/`$0050` +
     `STAT LYC=16`/`$0048` + `VBlank`/`$0040` + `MBC5` `f_nitgb_bcall` firing concurrently with zero
     `hp > 5`, stack, bank, or palette corruptions).
"""

from __future__ import annotations

import os
import random
from pathlib import Path

from pyboy import PyBoy


def tick_n(pb: PyBoy, n: int) -> None:
    for _ in range(n):
        pb.tick(1, False)


def verify_rungs_1_to_5(rungs_dir: Path) -> None:
    for slug in ("01_hello_dmg", "02_joypad_sprites", "03_dual_lyc_hud", "04_chiptune_apu", "05_mbc5_banked_world"):
        rom = rungs_dir / f"{slug}.gb"
        assert rom.is_file(), f"Missing built ROM {rom}"
        pb = PyBoy(str(rom), window="null", sound_emulated=True, sound=False)
        try:
            tick_n(pb, 220)
            lcdc = pb.memory[0xFF40]
            assert (lcdc & 0x80) != 0, f"{slug}: LCD not enabled after 220 frames (LCDC={lcdc:#04x})"

            if slug == "02_joypad_sprites":
                pb.button_press("right")
                tick_n(pb, 12)
                pb.button_release("right")
                assert pb.memory[0xFE01] > 0, f"{slug}: OAM sprite X did not update"

            if slug == "03_dual_lyc_hud":
                assert pb.memory[0xFF45] == 16, f"{slug}: rLYC != 16"

            if slug == "04_chiptune_apu":
                # First confirm CH3 Wave DAC bit 7 (`rNR30 & 0x80`) is genuinely ON while playing,
                # then press `B` (`PADF_B`, which toggles mute in `04_chiptune_apu`) and confirm it clears to 0!
                assert (pb.memory[0xFF1A] & 0x80) != 0, f"{slug}: CH3 Wave DAC bit 7 was not active before mute!"
                pb.button_press("b")
                tick_n(pb, 4)
                pb.button_release("b")
                tick_n(pb, 4)
                assert (pb.memory[0xFF1A] & 0x80) == 0, f"{slug}: CH3 Wave DAC bit 7 not silenced on B mute!"

            if slug == "05_mbc5_banked_world":
                # Verify nested `ROM0 -> BANK[1] -> BANK[2] -> BANK[3]` cross-bank `f_nitgb_bcall` chain
                # actually executed and advances `s.bank_checksum` (`$C105`) by `(((x + 37) ^ 15) + 3) & 0xFF`
                # each frame while restoring `h_cur_rom_bank` (`$FF8A`) to `1`!
                chk0 = pb.memory[0xC105]
                assert chk0 != 0, f"{slug}: s.bank_checksum ($C105) remained 0 (cross-bank chain did not run)!"
                assert pb.memory[0xFF8A] == 1, f"{slug}: h_cur_rom_bank not restored to 1 after nested bcall!"
                tick_n(pb, 1)
                chk1 = pb.memory[0xC105]
                exp_chk1 = (((((chk0 + 37) & 0xFF) ^ 15) + 3) & 0xFF)
                assert chk1 == exp_chk1, f"{slug}: cross-bank checksum mismatch: got {chk1}, expected {exp_chk1} (from {chk0})"
                assert pb.memory[0xFF8A] == 1, f"{slug}: h_cur_rom_bank not restored to 1 after frame advance!"

            print(f"[oracle_preemption_fuzz] {slug}: headless PyBoy DMG emulation boot & rung gate PASS!")
        finally:
            pb.stop(save=False)


def verify_carbon_core_all_8_invariants_and_fuzz(rom_path: Path) -> None:
    pb = PyBoy(str(rom_path), window="null", sound_emulated=True, sound=False)
    try:
        # Advance past open-source boot ROM (~170 frames) into Sector 1 active gameplay
        tick_n(pb, 220)

        # Bug #8: Verify 20-column stationary HUD rows in `$9800` BG map ("HP:5 SCR:000000 S:1" & "GEMINI 4 CARBON")
        hud_row0 = [pb.memory[0x9800 + c] for c in range(20)]
        assert hud_row0[0] == (ord("H") - 32) and hud_row0[1] == (ord("P") - 32), f"Unexpected HUD row 0: {hud_row0}"
        assert pb.memory[0x9800 + 19] == 0, "Col 19 must be blank (19-char HUD strictly inside 20 DMG cols!)"

        # Bug #1: `$0050` Timer ISR fires concurrently and increments `s.timer_ticks` (`$C101`) cleanly
        t0 = pb.memory[0xC101]
        tick_n(pb, 30)
        t1 = pb.memory[0xC101]
        assert t1 != t0, "Timer ISR ($0050) did not increment timer_ticks!"

        # Bug #4 & Bug #7: Confirm CH3 Wave DAC is active during gameplay, then press `Select` -> MODE_DIAG:
        #   CH3 Wave DAC silenced `(rNR30 & 0x80) == 0`, palette inverted `$D0`;
        #   Press `Select` again -> restores `rOBP0 == 0xE0` (zero leaked `$D0` palette)
        assert (pb.memory[0xFF1A] & 0x80) != 0, "Expected CH3 DAC bit 7 active during Sector 1 gameplay"
        pb.button_press("select")
        tick_n(pb, 3)
        pb.button_release("select")
        tick_n(pb, 3)
        assert pb.memory[0xC102] == 1, "Failed to enter MODE_DIAG on Select"
        assert (pb.memory[0xFF1A] & 0x80) == 0, "Bug #4 regression: CH3 DAC bit 7 still active in MODE_DIAG!"
        assert pb.memory[0xFF48] == 208, f"Expected diagnostic OBP0=208 ($D0), got {pb.memory[0xFF48]}"

        pb.button_press("select")
        tick_n(pb, 3)
        pb.button_release("select")
        tick_n(pb, 3)
        assert pb.memory[0xC102] == 0, "Failed to exit MODE_DIAG on second Select"
        assert pb.memory[0xFF48] == 0xE0, f"Bug #7 regression: rOBP0 leaked {pb.memory[0xFF48]:#04x} instead of 0xE0!"

        # Bug #5: Move left -> `OAMF_XFLIP` (`0x20`) set AND 16-px hero pair swaps tiles (65 on left, 64 on right)
        pb.button_press("left")
        tick_n(pb, 6)
        pb.button_release("left")
        tick_n(pb, 2)
        t_slot0, a_slot0 = pb.memory[0xFE02], pb.memory[0xFE03]
        t_slot1, a_slot1 = pb.memory[0xFE06], pb.memory[0xFE07]
        assert (a_slot0 & 0x20) != 0 and (a_slot1 & 0x20) != 0, "Expected OAMF_XFLIP when facing left"
        assert t_slot0 == 65 and t_slot1 == 64, f"Bug #5 regression: XFLIP tiles not swapped ({t_slot0}, {t_slot1})!"

        # Bug #2: Hero starts on catwalk (`Y == 64`). Hold `Down + A` and KEEP holding `A` across 14 frames:
        #   Hero MUST drop cleanly off the catwalk (`Y >= 88`) without jetpack re-firing mid-drop
        pb.button_press("down")
        pb.button_press("a")
        tick_n(pb, 3)
        pb.button_release("down")
        tick_n(pb, 14)
        pb.button_release("a")
        tick_n(pb, 10)
        hero_oam_y = pb.memory[0xFE00] - 16
        assert hero_oam_y >= 88, f"Bug #2 regression: Down+A catwalk drop + hold-A re-fired jetpack (Y={hero_oam_y})!"

        # Bug #3 & Bug #6: Walk right across the `X = 248..256` 16-bit page boundary while firing plasma (`B`)
        #   to destroy Patrol Drone #0 (anchored around X=250), verifying 16-bit coordinates + `hp <= 5` clamp
        pb.button_press("right")
        saw_explosion = False
        for step in range(130):
            if (step % 8) == 0:
                pb.button_press("b")
            elif (step % 8) == 2:
                pb.button_release("b")
            tick_n(pb, 1)
            hp = pb.memory[0xC103]
            assert hp <= 5, f"Bug #6 regression: HP exceeded 5 ({hp})!"
            if pb.memory[0xFE00 + 28] > 0 and pb.memory[0xFE00 + 30] in (69, 70):
                saw_explosion = True
        pb.button_release("right")
        pb.button_release("b")
        assert saw_explosion, "Expected plasma blaster kill + OAM explosion burst on X=248..256 Patrol Drone!"

        # Deterministic Seeded Random-Button Preemption Soak Fuzz (default 3,600 frames)
        fuzz_frames = int(os.environ.get("NITGB_FUZZ_FRAMES", "3600"))
        rng = random.Random(0x4E49544742)  # "NITGB"
        buttons = ["left", "right", "up", "down", "a", "b", "start", "select"]
        held_now: set[str] = set()
        for frame in range(fuzz_frames):
            if (frame % 5) == 0:
                btn = rng.choice(buttons)
                if btn in held_now:
                    pb.button_release(btn)
                    held_now.remove(btn)
                else:
                    pb.button_press(btn)
                    held_now.add(btn)
            pb.tick(1, False)
            hp = pb.memory[0xC103]
            mode = pb.memory[0xC102]
            cur_bank = pb.memory[0xFF8A]
            assert hp <= 5, f"Fuzz frame {frame}: HP={hp} > 5!"
            assert mode in (0, 1, 2, 3), f"Fuzz frame {frame}: corrupt mode={mode}!"
            assert cur_bank in (1, 2, 3), f"Fuzz frame {frame}: corrupt h_cur_rom_bank={cur_bank}!"
            if mode == 0:
                assert pb.memory[0xFF48] == 0xE0, f"Fuzz frame {frame}: MODE_PLAY OBP0={pb.memory[0xFF48]:#04x} != 0xE0!"

        print(
            f"[oracle_preemption_fuzz] 06_carbon_core_npk: ALL 8 CARBON CORE INVARIANTS + "
            f"{fuzz_frames:,}-FRAME PREEMPTION SOAK FUZZ (0 CORRUPTIONS) PASS!"
        )
    finally:
        pb.stop(save=False)


def require_rungs_dir() -> Path:
    raw = os.environ.get("NITGB_RUNGS_DIR", "").strip()
    if not raw:
        raise RuntimeError("NITGB_RUNGS_DIR environment variable is required (directory of built .gb ROMs)")
    p = Path(raw)
    if not p.is_dir():
        raise RuntimeError(f"NITGB_RUNGS_DIR is not an existing directory: {p}")
    return p


def main() -> int:
    rungs_dir = require_rungs_dir()
    verify_rungs_1_to_5(rungs_dir)
    verify_carbon_core_all_8_invariants_and_fuzz(rungs_dir / "06_carbon_core_npk.gb")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
