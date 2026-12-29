# 05 — Master Multi-Agent Parallel Execution Plan (`nitgb`)

**Scope:** 6 Stages (`Stage 0`..`Stage 5`), 8 Disjoint Ownership Tracks (`Track A`..`Track H`), 48 Work Packages (`WP-00`..`WP-47`), 14 Frozen Ports (`PORT-01`..`PORT-14`), and 30 Mechanical Acceptance Gates (`AT-01`..`AT-30`).

## 1. Multi-Agent Containment & Directory Ownership Law

Every worker agent operates inside a strictly disjoint file set so parallel workers never touch the same file in the same stage:

| Track | Subsystem | Exclusive Owned Directory Prefix(es) | Primary Ports Produced |
| :--- | :--- | :--- | :--- |
| **Track A** | Phase-0 Contracts, Core Arenas, Mangler & `nitgb-core` Entry | `src/contracts/`, `src/core/`, `src/nitgb_core.npk`, `phase0-seed/` | `PORT-01` |
| **Track B** | `libnitgb` Capability-Token Hardware SDK & `comptime` Assets | `sdk/` (except `sdk/sim.npk`) | `PORT-02`, `PORT-03`, `PORT-04` |
| **Track C** | Post-`opt` LLVM 20.1.8 Textual IR Reader & `i64->i16` Narrower | `src/ir/` | `PORT-05` |
| **Track D** | 5-Root Preemption Call-Graph, Static `UNION` Frames & `NitGbABI v1` | `src/abi/` | `PORT-06`, `PORT-07`, `PORT-08` |
| **Track E** | Sharp SM83 ISel, Parallel-Copy De-SSA, `jr`/`jp` Relax & `.asm` Out | `src/codegen/` | `PORT-09`, `PORT-10`, `PORT-12` |
| **Track F** | `nitgb-verify` Static ISR Clobber, WCET & Bank/Vector Auditor | `src/verify/` | `PORT-11` |
| **Track G** | Host Simulator (`sdk/sim.npk`), Oracles & 6-Rung Trophy Cartridges | `sdk/sim.npk`, `tests/`, `examples/` | `PORT-14` |
| **Track H** | `nitgb` CLI Driver (`lib/nproc.npk`), Remapper & CI Release Gate | `driver/`, `nitpick.toml`, `scripts/` | `PORT-13` |

**Worker Tier Definitions:**
- **`TIER-H` (High-Reasoning Architect/Verifier Seat):** Formal soundness checks, SM83 flag-less signed `icmp` synthesis, 5-root `UNION` coloring, ISR transitive clobber/WCET verifiers, critical-edge `phi` de-SSA, and flagship multi-sector game port.
- **`TIER-M` (Mid-Tier Systems Implementation Seat):** Lexers, parsers, emitter formatting, `lib/nproc.npk` subprocess orchestration, hardware wrapper modules, and differential Python/Nitpick test harnesses.
- **`TIER-S` (Standard Scoped Seat):** Manifest parsing, deterministic mangling tables, packed BCD/joypad helpers, JSON serializers, and small Rung 1–3 sample ROMs.

## 2. Stage-by-Stage Execution DAG (`WP-00`..`WP-47`)

### Stage 0 — Phase-0 Contract Freeze & Live Seed Verification (`COMPLETE`)

| WP | Track | Tier | Deps | Owned Paths | Ports | Summary |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `WP-00` | Track A | `TIER-H` | — | `phase0-seed/nitpick.toml`, `phase0-seed/verify_seed.sh`, `phase0-seed/PHASE0-DISPATCH-BRIEF.md`, `phase0-seed/src/nitgb_seed.npk`, `phase0-seed/src/contracts/handles.npk`, `phase0-seed/src/contracts/dmg_hw.npk`, `phase0-seed/src/contracts/sm83_ir.npk`, `phase0-seed/src/contracts/abi_nitgb.npk`, `phase0-seed/src/contracts/diag_catalog.npk` | `PORT-01`, `PORT-08` | Freeze all 5 contract `.npk` modules and pass all 6 live gates (`npkc --extra-picky=no-wildx`, `18/18` self-tests, `-O0 == -O2` `.asm`, SM83 `opt` pipeline, `lib/nproc.npk` 32 KiB `.gb` booting 220 frames in headless PyBoy, and `NIKOS`). |

### Stage 1 — Core Arenas, `libnitgb` Hardware SDK & LLVM 20.1.8 IR Reader (`16` Parallel WPs)

| WP | Track | Tier | Deps | Owned Paths | Ports | Summary |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `WP-01` | Track A | `TIER-M` | `WP-00` | `src/core/pool.npk`, `src/core/intern.npk` | `PORT-01` | Per-module bump indices and deterministic symbol interner with `NPK_HEAP_STATS` zero-leak reset. |
| `WP-02` | Track A | `TIER-S` | `WP-00` | `src/core/manifest.npk` | `PORT-01` | Parse `nitgb.toml` (`title`, `mbc = "rom_only" \| "mbc1" \| "mbc3" \| "mbc5"`, `rom_banks`, `sram_banks`, `strict_wcet`). |
| `WP-03` | Track A | `TIER-S` | `WP-00` | `src/core/json_report.npk`, `src/core/span_fmt.npk` | `PORT-01` | Deterministic JSON writer conforming to `nitgb-contracts.schema.json` and 1-indexed `.npk` span formatter. |
| `WP-04` | Track A | `TIER-S` | `WP-00` | `src/core/mangle.npk` | `PORT-01` | Prefix-free collision-free `npk.` -> `f_`/`k_`/`v_`/`h_`/`.l_` symbol mangler (`_` -> `_u`, `.` -> `__`, `<= 1` dot, zero ~150 reserved-word collisions). |
| `WP-05` | Track B | `TIER-M` | `WP-00` | `sdk/hw.npk` | `PORT-02` | Full DMG `$FF00..$FFFF` MMIO register constants (`R_P1`..`R_IE`, `gbdev` `hardware.inc` flag names) and `@npk.hw.nitgb_hw_*` intrinsic stubs. |
| `WP-06` | Track B | `TIER-H` | `WP-05` | `sdk/ppu.npk` | `PORT-02` | `hidden`-field `LcdOffToken`, `VBlankToken`, `HBlankToken`, `PaletteGuard` (`rBGP`/`rOBP0`/`rOBP1` restoration), and `STAT LYC` HUD split helpers. |
| `WP-07` | Track B | `TIER-M` | `WP-05` | `sdk/oam.npk` | `PORT-02` | Page-aligned `$C000` 160-byte shadow OAM staging API, 16-px `OAMF_XFLIP` pair helper, and `VBlankToken`-gated `$FF80` DMA trigger. |
| `WP-08` | Track B | `TIER-M` | `WP-05` | `sdk/apu.npk` | `PORT-03` | 4-channel DMG APU driver, `Ch3WaveLock` (`rNR30 = $00` before `$FF30..$FF3F` writes), and `audio_silence_all` clearing `rNR30` to prevent hung bass notes. |
| `WP-09` | Track B | `TIER-S` | `WP-05` | `sdk/joypad.npk`, `sdk/timer.npk`, `sdk/bcd.npk` | `PORT-03` | Matrix-debounced `JoyState` (`held`, `pressed`, `released`, `jet_armed` latch), `TacClock`, and 6-digit BCD score counters. |
| `WP-10` | Track B | `TIER-M` | `WP-00` | `sdk/gfx.npk`, `sdk/font8x8.npk` | `PORT-04` | Pure-Nitpick `comptime` 2bpp row encoders (`row_lo_i64`, `row_hi_i64`), `pack_px8`, `ui_fits_20`, and redrawn 64-glyph 7x7 geometric ASCII font (`bit 0 == 0`, `row 7 == 0`). |
| `WP-11` | Track B | `TIER-S` | `WP-05`, `WP-10` | `sdk/cart.npk`, `sdk/lib.npk` | `PORT-04` | Unified `libnitgb` barrel export, `CartHeader` metadata, and ROM bank descriptors. |
| `WP-12` | Track C | `TIER-M` | `WP-01` | `src/ir/ll_lexer.npk` | `PORT-05` | Textual LLVM `20.1.8` `.ll` line tokenizer supporting `%ssa`, `@"quoted"`, `c"bytes"`, `!dbg`, and `#dbg_value`. |
| `WP-13` | Track C | `TIER-H` | `WP-12` | `src/ir/ll_globals.npk` | `PORT-05` | Parse LLVM global constants (`private unnamed_addr constant [N x i8/i16/i64]`, struct tables) into `ROM0`/`ROMX` read-only data descriptors and `WRAM0` zero-init descriptors. |
| `WP-14` | Track C | `TIER-H` | `WP-12` | `src/ir/ll_reader.npk` | `PORT-05` | Parse post-`opt` LLVM `20.1.8` functions, basic blocks, `phi` nodes, arithmetic/comparison/branch instructions, and DWARF `!DILocation` spans (`SourceLoc`). |
| `WP-15` | Track C | `TIER-M` | `WP-13`, `WP-14` | `src/ir/ll_narrow.npk` | `PORT-05` | Narrow `npkc`-emitted `i64` array indices and 64-bit `ptr` GEPs into 16-bit SM83 addresses (`i16`) and lower live 8/16-bit overflow bits, keeping every non-proven `@npk_trap` guard for `f_nitgb_trap`. |
| `WP-16` | Track C | `TIER-M` | `WP-14`, `WP-15` | `src/ir/ll_validate.npk` | `PORT-05` | Enforce Freestanding Game Subset (`NitGbDiagCode::UnsupportedIrOp` for heap/float/indirect/unresolved calls) with `.npk` line/column spans. |

### Stage 2 — 5-Root Preemption Call-Graph, Static `UNION` Frames, `NitGbABI v1` & Host Simulator (`8` Parallel WPs)

| WP | Track | Tier | Deps | Owned Paths | Ports | Summary |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `WP-17` | Track D | `TIER-H` | `WP-16` | `src/abi/callgraph.npk` | `PORT-06` | Build whole-program call graph rooted at `{MainRoot, VBlankRoot, StatRoot, TimerRoot, SerialJoyRoot}` and reject cycles (`UnsupportedRecursion`). |
| `WP-18` | Track D | `TIER-M` | `WP-17` | `src/abi/root_clone.npk` | `PORT-06` | Clone pure leaf/helper functions shared between `MainRoot` and any ISR root into root-suffixed instances (`__r_vbl`, etc.) to guarantee zero frame aliasing under preemption. |
| `WP-19` | Track D | `TIER-H` | `WP-18` | `src/abi/frame_alloc.npk` | `PORT-07` | Allocate hottest leaf locals into disjoint `HRAM` slices (`$FF8E..$FFFE`, `<= 113` B) and emit topological-depth `UNION`/`NEXTU`/`ENDU` `WRAM0` sections (`<= 60` nesting) + `StaticFrameMapV1`. |
| `WP-20` | Track D | `TIER-M` | `WP-18` | `src/abi/abi_lower.npk` | `PORT-08` | Lower `NitGbABI v1` (`A`, `E`, `D`, `DE`, `BC`, `HL`), fold singleton `GameState->` to direct static `WRAM0` labels, and strip `{ RetTy, i32 }` status zero word. |
| `WP-21` | Track D | `TIER-M` | `WP-19`, `WP-20` | `src/abi/bank_plan.npk` | `PORT-08` | Partition code/rodata across `ROM0` (`<= 16 KiB` or `32 KiB` `rom_only`) and `ROMX[1..N]`, tagging cross-bank call sites requiring `f_nitgb_bcall`. |
| `WP-22` | Track G | `TIER-M` | `WP-06`..`WP-11` | `sdk/sim.npk` | `PORT-14` | Cycle-budgeted native Nitpick DMG hardware state simulator (`DmgSimState`) modeling VBlank T-cycle budgets, OAM DMA, joypad fuzzing, and APU channel latches. |
| `WP-23` | Track G | `TIER-S` | `WP-22` | `tests/unit/test_sdk_tokens.npk` | `PORT-14` | Unit and `comptime` tests verifying `VBlankToken`, `PaletteGuard`, `audio_silence_all`, `ui_fits_20`, and 64-glyph `bit 0 == 0` / `row 7 == 0` font invariants. |
| `WP-24` | Track G | `TIER-S` | `WP-19`, `WP-21` | `tests/unit/test_ir_abi.npk` | `PORT-14` | Unit suite testing `.ll` parsing, 5-root helper cloning, collision-free mangling (`@a.b` vs `@a__b`), recursion rejection, and unknown-call rejection (`2002`). |

### Stage 3 — Sharp SM83 ISel, Parallel-Copy De-SSA, Branch Relaxation & `nitsm83` Emitter (`9` Parallel/Staged WPs)

| WP | Track | Tier | Deps | Owned Paths | Ports | Summary |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `WP-25` | Track E | `TIER-M` | `WP-04`, `WP-20` | `src/codegen/sm83_mir.npk` | `PORT-09` | `Sm83Fn` and `Sm83Item` representation with exact opcode byte lengths, T-cycle weights, and `{A,F,B,C,D,E,H,L}` clobber bitmasks. |
| `WP-26` | Track E | `TIER-H` | `WP-25` | `src/codegen/isel_alu_mem.npk` | `PORT-09` | 8/16-bit ALU (`HL += imm16` via `LOW`/`HIGH` `add`/`adc` for signed & 16-bit constants so `$0105 + (-1) == $0104`, pre-carry `sext` for signed `i8` vars, unbroken `sub`/`sbc` borrow), bitwise, `ldh`, and static-frame `load`/`store`. |
| `WP-27` | Track E | `TIER-H` | `WP-25` | `src/codegen/isel_cmp_branch.npk` | `PORT-09` | All 10 `icmp` predicates on `i8` and `i16` (signed `slt/sle/sgt/sge` via `xor $80` MSB-flip without Z80 `S`/`P/V` flags; `i16` high-byte compare + `jr nz` + low-byte `cp`) and `select`. |
| `WP-28` | Track E | `TIER-M` | `WP-25` | `src/codegen/isel_intrinsic_rt.npk` | `PORT-09` | Shifts, inline 8/16-bit `mul`, unsigned `udiv`/`urem`, two's-complement signed `sdiv`/`srem`, `umin`/`umax`/`smin`/`smax`, `@npk.hw.nitgb_hw_*` lowering, and unknown-call hard errors. |
| `WP-29` | Track E | `TIER-H` | `WP-26`, `WP-27`, `WP-28` | `src/codegen/phi_elim.npk`, `src/codegen/reg_coalesce.npk` | `PORT-09` | Split critical CFG edges, resolve `phi` parallel copies with dedicated per-root `h_phi_tmp_r<root>` cycle-breaker, and coalesce redundant static-slot reloads within basic blocks. |
| `WP-30` | Track E | `TIER-M` | `WP-29` | `src/codegen/branch_relax.npk` | `PORT-09` | Seed intra-section branches as `jr` (2 B), loop recomputing byte offsets and promoting `disp < -128 \|\| disp > 127` -> 3-byte `jp` until a full pass makes zero promotions (never demoting `jp` -> `jr`). |
| `WP-31` | Track E | `TIER-H` | `WP-21`, `WP-25` | `src/codegen/crt0_trampoline.npk` | `PORT-10` | Emit fixed `ROM0[$0000]` vectors, `ROM0[$0100]` 48B zero-logo header, inline `di` `$C000..$DFFF` + `$FF8A..$FFFE` clear strictly before `ld sp`/`call`/`push`, `ASSERT <= 10` `$FF80` `LOAD` DMA, and ISR-safe `f_nitgb_bcall` (`28` B on 8-bit `MBC1`/`MBC3`; `48` B on 9-bit `MBC5`). |
| `WP-32` | Track E | `TIER-M` | `WP-30`, `WP-31`, `WP-03` | `src/codegen/asm_emitter.npk` | `PORT-12` | Format complete 9-rule `nitsm83`/RGBDS `.asm` (`[hl]`, `(...)`, `DEF ... EQU`, `LOW()`/`HIGH()`, 1 unique `SECTION`/item, colons on all labels, non-local first label) + `SourceMapV1` JSON. |
| `WP-33` | Track A | `TIER-M` | `WP-19`, `WP-32` | `src/nitgb_core.npk` | `PORT-12` | Pure deterministic `nitgb-core` binary (`exit 0/1/2/3`, zero subprocesses, `-O0 == opt -O2` byte-identical `.asm` output). |

### Stage 4 — Static SM83 Hardware Verifier (`nitgb-verify`) & `nitgb` CLI Driver (`7` Parallel WPs)

| WP | Track | Tier | Deps | Owned Paths | Ports | Summary |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `WP-34` | Track F | `TIER-H` | `WP-30`, `WP-31` | `src/verify/isr_clobber.npk` | `PORT-11` | `NITGB-VERIFY-001`: Transitive ISR clobber & LIFO `push`/`pop` stack-balance verifier guaranteeing every ISR reaching `reti` preserves `{A, F, B, C, D, E, H, L}` + `IsrClobberAuditV1`. |
| `WP-35` | Track F | `TIER-H` | `WP-30` | `src/verify/wcet_cfg.npk` | `PORT-11` | `NITGB-VERIFY-002/003`: Worst-case T-cycle WCET analyzer enforcing `VBlankISR <= 4560T` (accounting for 648T DMA) and `StatISR` post-Mode-0 window `<= 80T` + `WcetReportV1`. |
| `WP-36` | Track F | `TIER-M` | `WP-31`, `WP-32` | `src/verify/rom0_guard.npk` | `PORT-11` | `NITGB-VERIFY-004/005`: Prove fixed `ROM0[$0000]` covers `$0000..$0067`, inline boot RAM clear precedes `SP`/`call`/`push`, DMA `<= 10` B, and `$0104..$0133` has zero `db` bytes before `ds 48, $00`. |
| `WP-37` | Track F | `TIER-M` | `WP-34`, `WP-35`, `WP-36` | `src/verify/sym_audit.npk`, `src/verify/hw_verifier.npk` | `PORT-11` | `NITGB-VERIFY-006/007`: Computed `verify_frame_preemption_disjoint` check (`1007`) + pre-assembly syntax audit + post-link `--sym` (`BANK:ADDR NAME`) cross-bank direct-call auditor. |
| `WP-38` | Track H | `TIER-H` | `WP-33`, `WP-37` | `driver/pipeline.npk`, `driver/nitgb.npk` | `PORT-13` | `nitgb` CLI (`build`, `check`, `verify-asm`) using a private mode-`0700` temp workspace and spawning `npkc -> opt -> nitgb-core -> nitsm83 --sym` via `lib/nproc.npk`. |
| `WP-39` | Track H | `TIER-M` | `WP-03`, `WP-38` | `driver/diag_remap.npk` | `PORT-13` | Remap `FILE:LINE:COLUMN: error\|warning: TEXT` lines through `SourceMapV1` to `.npk` spans (`DiagnosticReportV1`), while passing unlocated `error: TEXT`, space-indented continuations, and summary lines through verbatim. |
| `WP-40` | Track H | `TIER-S` | `WP-38` | `driver/logo_patch.npk`, `driver/nikos_bridge.npk` | `PORT-13` | Zero-bundled-logo `--boot-logo-file <path>` post-link patcher (reads 48 user-supplied bytes from external file + updates `$014D`/`$014E-$014F`) and `--nikos` `ikos-analyzer` + `ikos-report` bridge. |

### Stage 5 — Differential Oracles, 6-Rung Trophy Cartridges & Pure-Nitpick Release Gate (`7` Parallel/Final WPs)

| WP | Track | Tier | Deps | Owned Paths | Ports | Summary |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `WP-41` | Track G | `TIER-H` | `WP-38` | `tests/oracles/oracle_isel_exhaustive.py`, `tests/oracles/isel_harness.npk` | `PORT-14` | Exhaustive 65,536-pair `i8` + 19,968-pair `i16` Python SM83 opcode model check plus live headless `PyBoy 2.9.1` execution (`9,216` `i16` page crossings + unfolded `sdiv`/`srem`/`icmp`/`sext` + `.asm` opcode check). |
| `WP-42` | Track G | `TIER-M` | `WP-38` | `tests/oracles/oracle_dual_assembler.py` | `PORT-14` | Assemble every generated `.asm` with `nitsm83 --dmg [--tiny] --cartridge <type> --pad 0 --title <T>` and `rgbasm + rgblink -d [-t] -p 0 + rgbfix -f hg -p 0 -t <T> -m <HEX>` and assert byte-identical `.gb` ROMs. |
| `WP-43` | Track G | `TIER-M` | `WP-38`, `WP-40` | `tests/oracles/oracle_preemption_fuzz.py` | `PORT-14` | Headless `PyBoy 2.9.1` 6-cartridge verification (`sound_emulated=True`, `B`-button mute on `04_chiptune_apu`) + 3,600-frame seeded random-button preemption soak test on `06_carbon_core_npk`. |
| `WP-44` | Track G | `TIER-S` | `WP-38` | `examples/01_hello_dmg/main.npk`, `examples/02_joypad_sprites/main.npk`, `examples/03_dual_lyc_hud/main.npk` | `PORT-14` | Rungs 1–3 trophy cartridges: redrawn 64-glyph 7x7 font banner, HRAM `$FF80` OAM DMA 16x16 sprite + debounced D-pad, and `STAT LYC=16` split HUD (`<= 80T` verified). |
| `WP-45` | Track G | `TIER-M` | `WP-38` | `examples/04_chiptune_apu/main.npk`, `examples/05_mbc5_banked_world/main.npk` | `PORT-14` | Rungs 4–5 trophy cartridges: 4-channel APU sequencer (`Ch3WaveLock` + `B`-button `audio_silence_all`) and 64 KiB 4-bank `MBC5` world calls via 48 B ISR-safe `f_nitgb_bcall`. |
| `WP-46` | Track G | `TIER-H` | `WP-44`, `WP-45` | `examples/06_carbon_core_npk/main.npk`, `examples/06_carbon_core_npk/sectors.npk`, `examples/06_carbon_core_npk/entities.npk`, `examples/06_carbon_core_npk/audio.npk` | `PORT-14` | Rung 6 Flagship Cartridge: **`CARBON CORE: NITPICK EDITION`** — 4-sector 16-bit scrolling run-and-gun + boss fight + diagnostic sub-screen written 100% in Nitpick, verified across all 8 `CARBON CORE` invariants. |
| `WP-47` | Track H | `TIER-M` | `WP-41`..`WP-46` | `nitpick.toml`, `scripts/ci_full_stack.sh` | `PORT-13` | Top-level workspace `nitpick.toml` and CI gate verifying `-O0 == opt -O2` `.asm` determinism across all 6 cartridges, `NIKOS` soundness, and all 3 headless `PyBoy 2.9.1` / dual-assembler oracles. |

## 3. Thirty Mechanical Acceptance Gates (`AT-01`..`AT-30`)

| Gate ID | Stage | Verifying Command / Check | Pass Criterion |
| :--- | :--- | :--- | :--- |
| `AT-01` | Stage 0 | `bash phase0-seed/verify_seed.sh` | All 6 Phase-0 live gates exit `0` (`18/18` self-tests, `-O0 == -O2` `.asm`, 32 KiB `.gb` boots 220 frames in headless PyBoy with `$FF8A` HRAM clear & `<=10B` DMA `ASSERT`, `NIKOS` `0` unsafe checks). |
| `AT-02` | Stage 0 | `python3 -Werror -B check_nitgb_plan.py` | Schema URN, TOML, 48-WP path disjointness, 14 ports, 30 gates, redrawn font geometry, and 9 `nitsm83`/RGBDS dialect audits pass with `0` warnings. |
| `AT-03` | Stage 1 | `npkc --extra-picky=no-wildx src/nitgb_core.npk` | Zero compiler errors and zero `wildx` violations across `nitgb-core` and `driver/nitgb.npk`. |
| `AT-04` | Stage 1 | `src/core/mangle.npk` reserved-word & collision suite (`test_ir_abi.npk`) | All ~150 case-insensitive reserved words mangle to prefixed identifiers with `<= 1` dot, and `@npk.foo` vs `@foo`, `@a.b` vs `@a__b`, and `@a_b` vs `@a_ub` never collide. |
| `AT-05` | Stage 1 | Capability type check: `ppu_vram_put_lcdoff` / `ppu_vram_put_vblank` | `hidden`-field `LcdOffToken` and `VBlankToken` cannot be forged outside `sdk/` (verified by negative `npkc` compile checks in `scripts/ci_full_stack.sh`). |
| `AT-06` | Stage 1 | Capability type check: `apu_put_wave_byte` requires `Ch3WaveLock` | `Ch3WaveLock` can only be acquired via `apu_lock_wave_ram()`, which writes `rNR30 = $00` first (token privacy verified by `npkc`). |
| `AT-07` | Stage 1 | Compile-time 20-column UI fit check (`test_sdk_tokens.npk`) | `assert_static(comptime(ui_fits_20(6i32, 15i32)) == false)` rejects 21-column HUD clipping at compile time. |
| `AT-08` | Stage 1 | `PaletteGuard` round-trip test (`test_sdk_tokens.npk` & `oracle_preemption_fuzz.py`) | Visiting diagnostic sub-screen with `$D0` `rOBP0` restores `$E0` on exit. |
| `AT-09` | Stage 1 | `comptime` 2bpp encoder & `font8x8.npk` redrawn geometry test (`test_sdk_tokens.npk`) | `row_lo_i64` / `row_hi_i64` folds at compile time and all 64 glyphs / 512 bytes satisfy `(b & 1) == 0` and `row 7 == 0`. |
| `AT-10` | Stage 1 | Freestanding subset & unknown-call rejection (`ll_validate.npk`, `test_ir_abi.npk`) | Heap, float, indirect call, `>16`-bit mul/div/rem/shift, out-of-range `i32` constants, and unresolved external calls emit `NitGbDiagCode::UnsupportedIrOp` (`2002`) and fail compilation. |
| `AT-11` | Stage 2 | `callgraph.npk` cycle detection test (`test_ir_abi.npk`) | Direct or mutual recursion emits `NitGbDiagCode::UnsupportedRecursion` (`2001`) and fails compilation. |
| `AT-12` | Stage 2 | Computed 5-root preemption disjointness check (`hw_verifier.npk`, `test_verify_hw.npk`) | `verify_frame_preemption_disjoint` verifies zero cross-root or active-call-chain slot overlap and rejects injected collisions with `NITGB-VERIFY-007` (`1007`). |
| `AT-13` | Stage 2 | `HRAM` budget & `WRAM0` `UNION` depth check | `HRAM` root allocations fit inside `$FF8E..$FFFE` (`<= 113` B) and `UNION` nesting stays `<= 60` (`< 64` limit). |
| `AT-14` | Stage 2 | `NitGbABI v1` status-elision check | Tuple `{ RetTy, i32 }` error-status words emit zero SM83 status instructions on lowered functions. |
| `AT-15` | Stage 2 | `sdk/sim.npk` host simulator verification (`test_sdk_tokens.npk`) | Verifies `DmgSimState` VBlank T-cycle accounting (`4560 - 648 == 3912`), `audio_silence_all`, and `HostFuzzRng`. |
| `AT-16` | Stage 3 | Exhaustive 65,536-pair `i8` SM83 model & runtime check (`oracle_isel_exhaustive.py`) | All `65,536` `(a, b)` `i8` pairs match signed `xor $80; cp` & `sext` semantics, plus live SM83 signed `i8` `<`, `/`, `%` checks. |
| `AT-17` | Stage 3 | Multi-high-byte signed 16-bit carry & `sdiv`/`srem` check (`oracle_isel_exhaustive.py`) | Verifies `19,968` `i16` model pairs + `9,216` live PyBoy SM83 page-crossing cases (`$0105 + (-1) == $0104`) + unfolded `sdiv`/`srem` & `.asm` opcodes. |
| `AT-18` | Stage 3 | Critical-edge `phi` swap cycle handling (`phi_elim.npk`, `test_isel_sm83.npk`) | `phi_elim.npk` breaks parallel-copy cycles cleanly via per-root `h_phi_tmp_r<root>`. |
| `AT-19` | Stage 3 | Cascading `jr -> jp` fixed-point branch relaxation test (`test_isel_sm83.npk`) | Out-of-range `jr` promotes monotonically to 3-byte `jp` while short `jr` stays 2-byte `jr`. |
| `AT-20` | Stage 3 | `nitgb-core` `-O0` vs `opt -O2` self-determinism (`scripts/ci_full_stack.sh`) | `nitgb-core` built at `-O0` and `opt -O2` emits byte-identical `.asm` across **all 6** trophy cartridges. |
| `AT-21` | Stage 4 | `NITGB-VERIFY-001` synthetic `TimerISR` missing `push af` (`test_verify_hw.npk`) | `nitgb-verify` rejects the ISR with `NitGbDiagCode::IsrUnsavedFlagsOrRegs` (`1001`). |
| `AT-22` | Stage 4 | `NITGB-VERIFY-002/003` synthetic `StatISR` (`> 80T`) (`test_verify_hw.npk`) | `nitgb-verify` rejects over-budget HBlank ISR under `strict_wcet` (`1003`). |
| `AT-23` | Stage 4 | `NITGB-VERIFY-004/005` fixed `ROM0[$0000]`, inline pre-`SP` clear, `<=10B` DMA & 48B zero-logo audit | Rejects any `db` (e.g. `db $12, $34`) before `ds 48, $00` in `Cart_Header` and confirms 48 `$00` bytes at `$0104..$0133`. |
| `AT-24` | Stage 4 | `NITGB-VERIFY-006` pre-link & post-link `--sym` cross-bank direct-call trap (`test_verify_hw.npk`, `pipeline.npk`) | `audit_postlink_sym_cross_bank_calls` parses linker `.sym` (`BANK:ADDR NAME`) and rejects non-trampolined cross-bank calls (`1006`). |
| `AT-25` | Stage 4 | `diag_remap.npk` located remap + unmapped/continuation passthrough (`test_driver_remap.npk`) | `FILE:LINE:COL: error:` maps to `.npk` span, while bare `error: TEXT`, continuations, and summary lines pass through verbatim. |
| `AT-26` | Stage 5 | `oracle_dual_assembler.py` across all 6 trophy cartridges | `nitgb`-built `.gb` is byte-identical (`cmp -s`) to clean `RGBDS 1.0.4` (`rgbasm + rgblink -d [-t] -p 0 + rgbfix -f hg`) and `nitsm83` when on `PATH` (printing explicit `SKIPPED` when absent). |
| `AT-27` | Stage 5 | Zero bundled logo bytes + external `--boot-logo-file <path>` test (`test_driver_remap.npk`) | Repo contains zero Nintendo logo bytes; default ROM has 48 `$00` bytes at `$0104..$0133`; `--boot-logo-file` patches 48 user bytes + updates checksums. |
| `AT-28` | Stage 5 | Rungs 1–5 automated headless `PyBoy 2.9.1` emulation suite (`oracle_preemption_fuzz.py`) | All 5 sample cartridges pass LCD boot, sprite DMA, `LYC=16`, active-to-muted `rNR30` (`B` button), and Rung 5 `$C105` 3-bank checksum progression + `h_cur_rom_bank == 1` assertions. |
| `AT-29` | Stage 5 | Rung 6 **`CARBON CORE: NITPICK EDITION`** 3,600-frame seeded soak (`oracle_preemption_fuzz.py`) | All 8 directed `CARBON CORE` invariants + `3,600`-frame random-button preemption soak pass under headless `PyBoy 2.9.1` (`0` corruptions). |
| `AT-30` | Stage 5 | `NIKOS` (`ikos-analyzer` + `ikos-report`) single-call hook harness audit (`scripts/ci_full_stack.sh`) | `0` definite unsafe checks and `0` warnings on `phase0-seed` contracts and one call of each `06_carbon_core_npk` hook from zeroed state with stubbed hardware reads (`SKIPPED` if absent). |
