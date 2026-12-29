# 06 — `nitsm83` & `nitdmg` Interface Design Notes (`nitgb` v1.0)

**Scope:** Technical interface contract between `nitgb` (`nitgb-core` + `driver/nitgb.npk`) and Duet's pure-Nitpick `nitsm83` SM83 assembler/linker and `nitdmg` DMG emulator.

---

## 1. Standalone CLI Assembler Interface & Nine SM83 Dialect Invariants

`nitgb` targets `nitsm83` strictly as a standalone command-line assembler/linker (with `RGBDS` `1.0.4` serving as a byte-identical reference/fallback toolchain). Every `.asm` file emitted by `src/codegen/asm_emitter.npk` and `phase0-seed/src/nitgb_seed.npk` satisfies the same nine dialect rules as doc 03 §3. The six groups below are those rules, collected for the assembler interface:

1. **Label Syntax & Scoping:** Every global and local label ends with `:` (or `::` for exported symbols), sits alone on its own line, never places a `.l_*` local label before the first non-local label of a `SECTION`, and never contains more than one dot (`.`).
2. **Collision-Free Reserved-Word Prefix Shield:** Every emitted identifier begins with an explicit namespace prefix—`f_` (functions), `k_` (ROM constants / `DEF`), `v_` (`WRAM0` variables), `h_` (`HRAM` variables), or `.l_` (basic-block local labels)—escapes body characters injectively (`_` $\to$ `_u`, `.` $\to$ `__`, `-` $\to$ `_m`, `$` $\to$ `_d`, other $\to$ `_xHH`), and joins function-local frame slots with `_L` (`v_<fn>_L<local>`, `h_<fn>_L<local>`). Neither reserved SM83 register/condition tokens (`a..l`, `af`, `bc`, `de`, `hl`, `sp`, `z`, `nz`, `nc`, `c`) nor ~150 case-insensitive assembler keywords (`set`, `load`, `bank`, `high`, `low`, `div`, `union`, `section`, `align`, `for`, `break`, `print`, `strlen`, etc.) can ever appear as a bare symbol, and distinct Nitpick/LLVM identifiers (`a.b` vs `a__b`, or local `%ux` in `@f` vs global `@f_x`) remain distinct.
3. **Constants, Memory Brackets & Byte Splits:** Symbolic constants use `DEF k_name EQU expr`; memory operands use `[...]` while arithmetic grouping uses `(...)`; `$FF00..$FFFF` high-RAM accesses use full 16-bit addresses (`ldh [$FF40], a`, `ldh a, [$FF44]`) or `ldh a, [c]`; 16-bit address splits use `LOW(...)` and `HIGH(...)`; ROM data tables emit numeric `db $XX, ...` lines while RAM reservations emit valueless `ds N`.
4. **Fixed `ROM0[$0000]` Vector & `ROM0[$0100]` Header Reservations:** Because floating `ROM0` sections can otherwise be placed starting at `$0000`, `crt0` explicitly occupies all `104` vector bytes `$0000..$0067` (`SECTION "Vec_Rst0", ROM0[$0000]` .. `SECTION "Vec_Joypad", ROM0[$0060]`) and reserves `SECTION "Cart_Header", ROM0[$0100]` (`$0100..$014F`) with `ds 48, $00` at `$0104..$0133`.
5. **Inline Boot RAM Clear & `ASSERT`-Bounded `LOAD` HRAM OAM DMA:** Under `di` and **strictly inline before initializing `ld sp, v_stack_top` or executing any `call` or `push`** (preventing the clear loop from overwriting a live return address on the stack), `f_nitgb_boot` zeroes all `8,192` bytes of `WRAM0` (`$C000..$DFFF`) and all `117` runtime bytes of `HRAM` (`$FF8A..$FFFE`), sets `ld sp, v_stack_top`, latches `h_cur_rom_bank = 1`, and copies `LOAD "HRAM_OamDma", HRAM[$FF80] ... ASSERT (h_oam_dma_end - h_oam_dma) <= 10 ... ENDL` (`$FF80..$FF89`) from ROM. Setting `HRAM_RuntimeState` at `HRAM[$FF8A]` (`4` bytes `$FF8A..$FF8D`) leaves `113` bytes (`$FF8E..$FFFE`) for disjoint per-root static frames (`10 + 4 + 113 = 127` bytes).
6. **Monotonic Fixed-Point Branch Relaxation (`src/codegen/branch_relax.npk`):** Because promoting one 2-byte `jr` to a 3-byte `jp` shifts downstream section offsets by `+1` byte and can push neighboring `jr` instructions past `[-128, +127]`, `relax_branches_monotone` recomputes full-section offsets and promotes out-of-range `jr -> jp` in a loop until a complete pass makes zero promotions, never demoting `jp` back to `jr`.

---

## 2. Subprocess Supervision, Diagnostics, Checksums & Cross-Bank Verification

### 2.1 Subprocess Supervision via `lib/nproc.npk` (`driver/pipeline.npk`)
`driver/pipeline.npk` invokes `npkc`, `opt`, `ikos-analyzer`, `ikos-report`, and `nitsm83` (or `rgbasm`/`rgblink`/`rgbfix`) directly through Nitpick's standard `lib/nproc.npk` interface:
- Always pushes the executable path first as `argv[0]` into `ProcArgs`.
- Spawns via `proc_spawn(exe_path, @argv, @env) -> Proc` and reaps with a bounded deadline via `await proc_wait(move(pr), within) -> Result<ProcExit>`.
- Tests `wx.value.exited` **before** reading `wx.value.status` (processes terminated by a signal have `exited == false`).
- Stages all intermediate build files inside a private mode-`0700` temporary directory (`/tmp/nitgb_<pid>_<random16hex>`) and removes all files and the directory via `defer`.

### 2.2 Dual-Assembler CLI Invocation & Post-Link `--sym` Audit
To guarantee byte-identical `.gb` outputs and post-link bank verification across both assemblers:
- **`nitsm83`**:
  ```sh
  nitsm83 <game.asm> -o <out.gb> --sym <cart.sym> --dmg [--tiny] --cartridge <rom_only|mbc1|mbc3|mbc5> --pad 0 --title "<TITLE>"
  ```
- **`RGBDS` (`1.0.4` verified)**:
  ```sh
  rgbasm -o <cart.o> <game.asm>
  rgblink -d [-t] -p 0 -n <cart.sym> -o <out.gb> <cart.o>
  rgbfix -f hg -p 0 -t "<TITLE>" -m <CART_HEX> <out.gb>
  ```
- Immediately after linking, `driver/pipeline.npk` reads `<cart.sym>` (`BANK:ADDR NAME`) and runs `audit_postlink_sym_cross_bank_calls` (`NITGB-VERIFY-006`) to confirm from the linker's placed symbol addresses that no function makes a direct `call` or `jp` across distinct `ROMX` banks without routing through `f_nitgb_bcall`.

### 2.3 Diagnostic Span Remapping & Exit Codes (`driver/diag_remap.npk`)
- Lines matching `FILE:LINE:COLUMN: (error|warning): TEXT` are remapped through `SourceMapV1` back to `.npk` `FILE:LINE:COLUMN` spans (annotating `[asm line L, section S]`): function and ISR rows map to the function's declaration line/column until `npkc` emits `!dbg` metadata, and runtime `crt0`/vector/header/DMA rows map to the cartridge entry `.npk` file at `1:1`.
- Unlocated `error: TEXT` lines, leading-space source-snippet continuation lines, and final summary lines (`N errors, so there's no ROM`) return `matched == false` from `parse_nitsm83_diag_line` and pass through verbatim to stderr.
- Exit codes preserve `nitsm83`'s classification: `0` = ROM built; `1` = source or missing-include error; `2` = CLI usage error; `3` = output file write failure; `>= 10` = internal tool fault.

### 2.4 Zero Bundled Logo Bytes (`--boot-logo-file <path>`)
`nitgb` ships zero Nintendo boot-logo bytes anywhere in its source code, unit tests, or compiled binaries. Default builds emit 48 `$00` bytes at `$0104..$0133` (`NITGB-VERIFY-005`). Developers testing on hardware that checks `$0104..$0133` can pass `--boot-logo-file <path>` to read 48 user-supplied bytes from an external local file and recompute the `$014D` header checksum and `$014E..$014F` big-endian global checksum.

---

## 3. Classification of `CARBON CORE` Hardware & Gameplay Guarantees

To keep static proof claims distinct from tested library behavior and emulation soak checks, `nitgb` separates the `CARBON CORE` verification guarantees into three explicit categories. The headless oracle reports 8 directed checks; the table below numbers 11 guarantees so each mechanism stays distinct:

| Category | Invariants Covered | Mechanism in `nitgb` v1.0 |
| :--- | :--- | :--- |
| **A. Statically Checked at Compile / Build Time** (`npkc` types/`comptime` or `nitgb-verify`) | Unsaved ISR `AF`/registers (`#1`), intra-function `sub/sbc` & `add/adc` 16-bit signed carry/borrow across `$0105 + (-1) == $0104` and `X = 248..256` (`#3`, `#5`, `#6`), 20-column visible HUD bounds (`#8`), 48 zero bytes at `$0104..$0133` (`#11`) | `NITGB-VERIFY-001` transitive ISR clobber audit (`test_verify_hw.npk`); interval-validated two's-complement `LOW(imm)`/`HIGH(imm)` & pre-carry `rlca; sbc a, a` ISel templates (`test_isel_sm83.npk`, `oracle_isel_exhaustive.py`); `assert_static(comptime(ui_fits_20(...)))` & `limit<r_vis_col>`; `NITGB-VERIFY-005` zero-logo check. |
| **B. `libnitgb` SDK Runtime Invariants Covered by Automated Tests** | `Down+A` one-way catwalk drop + `jet_armed` button-release latch (`#2`), `rNR30 = $00` CH3 Wave DAC silence on mute / sub-screen (`#4`), `rOBP0 = $E0` sprite palette restoration on diagnostic exit (`#7`) | Implemented in `sdk/joypad.npk`, `sdk/apu.npk` (`audio_silence_all`), and `sdk/ppu.npk` (`PaletteGuard`), and verified in `test_sdk_tokens.npk` and headless `PyBoy 2.9.1` (`oracle_preemption_fuzz.py` with `sound_emulated=True`). |
| **C. Emulation Soak & Redrawn Asset Provenance** | Multi-interrupt random-button endurance (`hp <= 5`, valid mode & `h_cur_rom_bank`) (`#9`), redrawn 8x8 bitmap font provenance (`#10`) | Deterministic seeded `3,600`-frame random-button soak in headless `PyBoy 2.9.1` (`oracle_preemption_fuzz.py`, configurable via `NITGB_FUZZ_FRAMES`) + `NIKOS` single-call hook harness check (one call of each hook from zeroed `GameState`, stubbed hardware reads: `0` unsafe checks, `0` warnings) + redrawn 64-glyph 7x7 geometric font in `sdk/font8x8.npk` (`bit 0 == 0` and `row 7 == 0` verified on all 64 glyphs). |
