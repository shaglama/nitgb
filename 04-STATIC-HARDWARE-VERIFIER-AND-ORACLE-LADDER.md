# 04 — Static SM83 Hardware Verifier (`nitgb-verify`), Automated Oracles & 6-Rung Cartridge Ladder

**Scope:** Tracks F & G (`PORT-11`, `PORT-14`)
**Files Owned:** `src/verify/isr_clobber.npk`, `src/verify/wcet_cfg.npk`, `src/verify/rom0_guard.npk`, `src/verify/sym_audit.npk`, `src/verify/hw_verifier.npk`, `sdk/sim.npk`, `tests/unit/*`, `tests/oracles/*`, `examples/*`

---

## 1. Static SM83 Hardware Verifier (`nitgb-verify`)

Before `nitsm83` (or `RGBDS`) writes a `.gb` image—and again immediately after the linker writes the post-link `.sym` symbol table—`nitgb-verify` enforces seven static hardware-soundness gates (`NITGB-VERIFY-001`..`NITGB-VERIFY-007`).

### 1.1 `NITGB-VERIFY-001`: Transitive ISR Register & `AF` Flag-Preservation Verifier
- **Roots audited:** `$0040` (`VBlankRoot`), `$0048` (`StatRoot`), `$0050` (`TimerRoot`), `$0058` / `$0060` (`SerialJoyRoot`).
- **Transitive Clobber Propagation:** Propagates `clob_mask ⊆ {A, F, B, C, D, E, H, L}` to a fixed point across the call graph, modeling implicit flag-mutating instructions (`inc [hl]`, `dec [hl]`, `inc r8`, `dec r8`, `add hl, rr`, `rlca`/`rrca`/`rla`/`rra`, `daa`, `cpl`, `bit`, `call h_oam_dma`).
- Recomputes transitive callee clobbers from `Sm83Fn` bodies, then verifies that every ISR wrapper saves and restores all clobbered register pairs (including `AF` whenever `CLOB_F` is set) in strict LIFO `push`/`pop` order with `stack_delta_bytes == 0` at `reti`.

### 1.2 `NITGB-VERIFY-002` & `003`: Worst-Case Execution Time (WCET) T-Cycle Analyzer
- Computes worst-case T-cycle weights across each ISR root (including `20` T DMG IRQ dispatch on VBlank/Timer/SerialJoy and `648` T for `call h_oam_dma`). STAT's `80` T budget is the post-Mode-0 window after the HBlank wait, which absorbs IRQ dispatch:
  - **Multiplicative bounded-loop accounting (`src/verify/wcet_cfg.npk`):** Compiler-emitted software arithmetic/shift/stride helper loops carry exact worst-case trip multipliers—`8` trips for 8-bit `.l_sh8_*`, `.l_mull_*`, `.l_divl_*`, and `.l_gepmul_*`, and `16` trips for 16-bit `.l_sh16_*`, `.l_m16l_*`, `.l_d16l_*`, and `.l_gepm16_*`. Every instruction and `call` inside one or more enclosing loops has its T-cycle cost multiplied by the product of all enclosing loop trip counts.
  - **Fail-closed user-loop rejection in `strict_wcet` ISRs:** Any backward branch inside `VBlankRoot`, `StatRoot` (post-HBlank-wait), or `TimerRoot` targeting a general user loop label (outside the fixed-trip compiler helper prefixes and the `.l_whb_*` Mode-0 poll loop) is rejected under `strict_wcet = true` with `NITGB-VERIFY-002` (`1002`) or `NITGB-VERIFY-003` (`1003`).
  - **`VBlankRoot` (`NITGB-VERIFY-002`, `code: 1002`)**: Requires `WCET(VBlankRoot) <= 4,560` T-cycles (`10` VBlank scanlines `LY = 144..153 × 456` T-cycles).
  - **`StatRoot` & `TimerRoot` (`NITGB-VERIFY-003`, `code: 1003`)**: `StatRoot` computes the exact worst-case wait-to-wait or wait-to-`ret` span across the full CFG via monotone fixed-point DP (including helper pre-wait work and paths that skip a wait, failing closed with `1003` if a cycle prevents convergence within `n + 2` passes) against `80` T-cycles; `TimerRoot` requires `WCET(TimerRoot) <= 256` T-cycles under `strict_wcet`, including `20` T IRQ dispatch.

### 1.3 `NITGB-VERIFY-004`..`007`: `ROM0` Guard, Zero-Logo, `--sym` Audit & Preemption Disjointness
- **`NITGB-VERIFY-004` (`ROM0` Vector, Boot Clear & `<=10B` DMA Reservation, `code: 1004`)**: Verifies each fixed `ROM0[$0000]`..`[$0060]` vector section (all 13 `Vec_Rst0`..`Vec_Joypad`), `Cart_Header` at `$0100`, and `ROM0_Boot` at `$0150` appear exactly once and no other fixed `ROM0` section is present; that before `ld sp, v_stack_top`, `ROM0_Boot` runs `di`, the `$C000..$DFFF` WRAM clear, and the `$FF8A..$FFFE` HRAM clear and nothing else (matched line by line against `crt0_trampoline.npk`); that `ASSERT (h_oam_dma_end - h_oam_dma) <= 10` stands inside `LOAD "HRAM_OamDma", HRAM[$FF80]` after `h_oam_dma_end::` (commented out or outside the block is refused); and that every `HRAM_Frames_*` section is pinned at a fixed `HRAM[$FF..]` address.
- **`NITGB-VERIFY-005` (Header Logo Purity, `code: 1005`)**: Rejects any `db` directive emitted before `ds 48, $00` in `Cart_Header` and verifies post-link that bytes `$0104..$0133` in the `.gb` ROM are all `$00` unless `--boot-logo-file <path>` was explicitly supplied by the user.
- **`NITGB-VERIFY-006` (Pre-Link & Post-Link `--sym` Cross-Bank Direct-Call Audit, `code: 1006`)**: Checks both pre-link `Sm83Fn` bank assignments and the post-link `.sym` table (`nitsm83 --sym` / `rgblink -n`, `BANK:ADDR NAME`) to guarantee that no function makes a direct `call f_target` or `jp f_target` into a `ROMX` (`addr >= $4000`) function residing in a different bank without routing through `f_nitgb_bcall`.
- **`NITGB-VERIFY-007` (HRAM/WRAM0 Frame Budget & Computed Preemption Frame Disjointness, `code: 1007`)**: Reports `1007` (without duplicate `1004` noise) whenever static frames exceed `HRAM` (`113` B in `$FF8E..$FFFE`) or `WRAM0` (`8,192` B), and `verify_frame_preemption_disjoint` inspects `FramePlan` directly to verify that no two functions in different preemption roots share a function symbol or non-folded frame slot symbol, and no two functions at different active DAG depths in the same root share a non-folded frame slot symbol (emitting `NITGB-VERIFY-007` / `1007` and setting `"preemption_disjoint": false` on any overlap).

---

## 2. Automated Verification Suites & Differential Oracles

1. **9-Rule Dialect & Dual-Assembler Oracle (`tests/oracles/oracle_dual_assembler.py`)**:
   Audits all 6 Trophy Cartridges (`01_hello_dmg` .. `06_carbon_core_npk`) against the 9 `nitsm83`/RGBDS dialect rules (rejecting any malformed or unprefixed `:`/`::` label line), confirms 48 zero bytes at `$0104..$0133`, re-assembles each emitted `.asm` cleanly with `RGBDS` (`rgbasm` + `rgblink -d [-t] -p 0` + `rgbfix -f hg -p 0 -t <TITLE> -m <CART_HEX>`) to assert byte-identical `.gb` output, and runs the `nitsm83` byte-identity comparison when `nitsm83` is on `PATH` or `NITSM83` (printing explicit `SKIPPED` when `nitsm83` is absent).
2. **SM83 Math-Model & Headless PyBoy Execution Oracle (`tests/oracles/oracle_isel_exhaustive.py` + `isel_harness.npk`)**:
   Verifies all `65,536` `(i8, i8)` pairs and `19,968` multi-high-byte `(i16, delta)` pairs in a Python SM83 opcode model, compiles `isel_harness.npk` via `nitgb`, asserts that `isel_harness.asm` contains all 9 `REQUIRED_ASM_PATTERNS` (`rlca`, `sbc a, a`, `adc a, $FF`, `sbc a, d`, `xor $80`, `.l_divpc_`, `.l_d16pbc_`, `cpl`, `sub b`), and runs `9,216` runtime-barrier-guarded (`^ rt_z16`) 16-bit page-crossing round-trips plus `>255` `i16 -> i64` widening (`300`, `-300`) and signed 8-bit/16-bit `sdiv`/`srem`/`icmp`/`sext` checks under headless `PyBoy 2.9.1` DMG emulation.
3. **Headless PyBoy 6-Cartridge & Preemption Soak Oracle (`tests/oracles/oracle_preemption_fuzz.py`)**:
   Boots all 6 Trophy Cartridges under headless `PyBoy 2.9.1` DMG emulation (`sound_emulated=True`), checking LCD activation, sprite DMA movement, `LYC=16` split setup, active `CH3` audio (`(rNR30 & 0x80) != 0`) transitioning to silence (`== 0`) on `B`-button mute in `04_chiptune_apu`, nested 3-bank `bank_checksum` (`$C105`) progression + `h_cur_rom_bank == 1` restoration in `05_mbc5_banked_world`, the 8 directed `CARBON CORE` oracle invariants (doc 06 numbers 11 guarantees across static, SDK, and soak categories), and a deterministic seeded `3,600`-frame random-button preemption soak test (`NITGB_FUZZ_FRAMES`, default `3600`) with zero `hp > 5`, mode, bank, or palette corruptions.
4. **Pure-Nitpick Unit & Negative Fault-Injection Suites (`tests/unit/test_*.npk` + CI `NITPICK-TYPE-080` checks)**:
   Five standalone `--extra-picky=no-wildx` unit binaries (`test_sdk_tokens`, `test_ir_abi`, `test_isel_sm83`, `test_verify_hw`, `test_driver_remap`) plus positive/negative `npkc` `hidden`-field token-privacy checks (`LcdOffToken{ active: true }`, `VBlankToken{ budget_rem: 4560i32 }`, `Ch3WaveLock{ dac_off: true }` -> `NITPICK-TYPE-080`) exercise `DmgSimState` VBlank cycle accounting, 64-glyph `bit 0 == 0` & `row 7 == 0` redrawn font invariants, collision-free mangling across ~150 reserved words + `_L` local/global non-collision, 16-bit interval validation, 16-bit GEP strides & 9-bit `MBC5` bank `300`, `Phi` swap-cycle breaking via `h_phi_tmp_r0`, 164-byte variable-indexed `GameState` struct sizing, multiplicative/strict ISR WCET, and negative rejection fixtures (`1001`, `1002`, `1003`, `1005`, `1006`, `1007`, `2001`, `2002`, `3001`, and `exit 3` on unwritable `--report-dir`).

---

## 3. Six-Rung Trophy Cartridge Ladder

| Rung | Cartridge Target | Subsystems Exercised | Automated Verification Gate |
| :---: | :--- | :--- | :--- |
| **Rung 0** | `00_seed_cart` (`phase0-seed/`) | Fixed vectors, zero-logo header, inline pre-`SP` `$C000..$DFFF` + `$FF8A..$FFFE` clear, `ASSERT <=10B` HRAM `$FF80` OAM DMA, `AF`-safe `TimerISR`+`VBlankISR`, `comptime` 2bpp sprite | Live-verified in `phase0-seed/verify_seed.sh` (headless `PyBoy` 220 frames + `NIKOS` on `run_contract_selftests`) |
| **Rung 1** | `01_hello_dmg` | Redrawn 64-glyph 7x7 geometric font banner (`VBlank = 916 <= 4,560` T, including `20` T IRQ dispatch) + `-O0 == opt -O2` determinism | 9-rule dialect + `RGBDS` (and optional `nitsm83`) ROM check + headless `PyBoy 2.9.1` boot check |
| **Rung 2** | `02_joypad_sprites` | Page-aligned `$C000` Shadow OAM, HRAM `$FF80` OAM DMA 16x16 sprite pair (`OAMF_XFLIP` column swap), debounced D-pad | Headless `PyBoy 2.9.1` D-pad input -> OAM `$FE01` position update |
| **Rung 3** | `03_dual_lyc_hud` | Stationary top HUD (`LY 0..15`) + `STAT LYC=16` HBlank split scroll (`StatRoot = 68 <= 80` T) | Static `NITGB-VERIFY-003` `<= 80` T proof + headless `PyBoy 2.9.1` `rLYC == 16` check |
| **Rung 4** | `04_chiptune_apu` | 4-channel APU sequencer (`Ch3WaveLock` wave load + `B`-button `audio_silence_all` clearing `rNR30 = 0`) + `$0050` `TimerISR` | Headless `PyBoy 2.9.1` (`sound_emulated=True`) verifies `(rNR30 & 0x80) != 0` while playing and `== 0` after pressing `B` |
| **Rung 5** | `05_mbc5_banked_world` | `64 KiB` (`4` banks, `MBC5`) nested cross-bank `ROM0 -> BANK[1] -> BANK[2] -> BANK[3]` calls via `f_nitgb_bcall` + `--sym` audit | Post-link `--sym` cross-bank audit + headless `PyBoy 2.9.1` `$C105` 3-bank checksum progression & `h_cur_rom_bank == 1` check |
| **Rung 6** | **`06_carbon_core_npk`** | **Pure-Nitpick `CARBON CORE: NITPICK EDITION` (`64 KiB` 4-bank `MBC5`, jetpack + `Down+A` `jet_armed` catwalk drop, `X=248..256` 16-bit drones, 4-ch APU, diagnostic sub-screen)** | **`NIKOS` single-call hook harness (one call of each hook from zeroed `GameState`, stubbed hardware reads: `0` unsafe checks, `0` warnings) + all 8 directed `CARBON CORE` invariants + `3,600`-frame seeded random-button soak (`0` corruptions) in headless `PyBoy 2.9.1`** |
