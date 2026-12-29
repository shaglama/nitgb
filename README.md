# `nitgb` v1.0 — Pure-Nitpick DMG Game Boy SDK, LLVM-to-SM83 Lowerer & Static Hardware Verifier

**Status:** v1.0 full-stack gates are implemented in `scripts/ci_full_stack.sh`. A complete run needs `npkc` + `npkrt.o`, LLVM 20.1.8 (`opt`/`llc`/`ld.lld`, or the `*-20` names), `RGBDS 1.0.4` and/or `nitsm83`, Python 3.11+ with `PyBoy 2.9.1`, and optionally `NIKOS` (`ikos-analyzer` + `ikos-report`). Gate `[6/7]` runs the `NIKOS` single-call hook harness on `06_carbon_core_npk` only, and is skipped when `NITGB_ALLOW_NO_NIKOS=1` and IKOS is absent. Dual-assembler byte identity is checked when both `nitsm83` and RGBDS are present; `nitsm83` reports `SKIPPED` when it is not on `PATH`.
**Target Hardware:** Original Game Boy (`DMG-01`, Sharp `LR35902` / `SM83` @ `4.194304 MHz`, `8 KiB` WRAM, `127 B` HRAM, `ROM_ONLY` `32 KiB` & `MBC1`/`MBC3`/`MBC5` banked cartridges)
**Assembler Integration:** Turnkey CLI target for **`nitsm83`** (the companion pure-Nitpick SM83 assembler/linker developed alongside the `nitdmg` emulator by **Duet**, the companion Nitpick Game Boy toolchain team) with automatic `RGBDS` fallback.
**License:** Apache-2.0 (see root `LICENSE` and `NOTICE`)
**Attribution:** Made with Gemini 4 Carbon

## 1. End-to-End Pure-Nitpick Architecture

`nitgb` closes the Game Boy cartridge development loop inside Nitpick (`safety > correctness > performance > all else`):

```text
  examples/<cartridge>/*.npk  +  sdk/*.npk (libnitgb: zero-cost linear hardware capability tokens)
              │
              ▼  npkc --extra-picky=no-wildx  +  opt (SROA, InstCombine, EarlyCSE, SimplifyCFG, DCE)
         game_raw.ll ────►  NIKOS (ikos-analyzer + ikos-report: one call of each hook from zeroed state, constant-stubbed hardware reads)
              │
              ▼  nitgb-core (src/*: 100% pure-Nitpick LLVM 20.1.8 IR -> Sharp SM83 compiler & verifier)
   ┌──────────┴────────────────────────────────────────────────────────────────────────┐
   │ • 5-Root Preemption Call-Graph Coloring (Main, VBlank, STAT, Timer, Serial/Joy)   │
   │ • Disjoint Static HRAM ($FF8E..$FFFE, 113 B) & Topological WRAM0 UNION Frames     │
   │ • Interval-Proven 8/16-Bit Signed SM83 ISEL ($0105+(-1)==$0104) & jr->jp Relax    │
   │ • Static Hardware Verifier NITGB-VERIFY-001..007 (ISR Clobber, WCET, Zero Logo)   │
   └──────────┬────────────────────────────────────────────────────────────────────────┘
              ▼
         game.asm  +  SourceMapV1 JSON  +  nitgb-contracts.schema.json Reports
              │
              ▼  nitsm83 --sym (via lib/nproc.npk proc_spawn + await proc_wait)  [or RGBDS]
              ▼  Post-link --sym cross-bank call & k_* constant audit (NITGB-VERIFY-006)
         cartridge.gb  (48 $00 bytes at $0104..$0133; optional --boot-logo-file <user_48b.bin>)
```

## 2. Requirements & Environment Overrides

Toolchain binaries are discovered automatically on `PATH` and can be overridden with unified environment variables across `nitgb`, `scripts/ci_full_stack.sh`, `phase0-seed/verify_seed.sh`, and `tests/oracles/oracle_dual_assembler.py` (legacy `NITGB_*` aliases are also accepted):

- **Nitpick compiler & freestanding runtime:** `npkc` (`NPKC`) and `npkrt.o` (`NPKRT_O`), verified against `alternative-intelligence-cp/nitpick` (`https://github.com/alternative-intelligence-cp/nitpick`, commit `2ab8d2c4`). `scripts/ci_full_stack.sh` looks for `npkrt.o` next to `npkc`, then in `../lib/nitpick/npkrt.o`, then in `$NITPICK_ROOT/build/npkrt.o`.
- **LLVM `20.1.8`:** `opt` (`OPT`), `llc` (`LLC`), and `ld.lld` (`LLD`). Distro packages that install `opt-20`, `llc-20`, and `ld.lld-20` are accepted by the CI scripts. The tools inherit the caller's `LD_LIBRARY_PATH` when custom shared libraries are used.
- **SM83 Assembler / Linker:** Either `nitsm83` (`NITSM83`) or `RGBDS` (`1.0.4` verified: `rgbasm` via `RGBASM`, `rgblink` via `RGBLINK`, `rgbfix` via `RGBFIX`).
- **Python `3.11+` & `PyBoy` (`2.9.1` verified):** Used by `check_nitgb_plan.py` and the three headless DMG emulation & differential oracles in `tests/oracles/`.
- **Optional — `NIKOS` (`v2.5.2` verified):** `ikos-analyzer` (`IKOS_ANALYZER`, or `IKOS`) and `ikos-report` (`IKOS_REPORT`), used by `nitgb check --nikos` and CI Gate `[6/7]` to check one call of each cartridge hook from zeroed state with constant-stubbed hardware reads. `--nikos` must be run from the repository root so `scripts/lower_select_for_nikos.py` can expand `select`/`freeze` for IKOS, and it needs `python3` on `PATH`. Set `NITGB_ALLOW_NO_NIKOS=1` when running `scripts/ci_full_stack.sh` on a machine without `NIKOS`, or with one that doesn't start.

## 3. Repository Layout

- **`sdk/` (`libnitgb`)**: Pure-Nitpick DMG hardware SDK (`hw.npk`, `ppu.npk`, `oam.npk`, `apu.npk`, `joypad.npk`, `timer.npk`, `bcd.npk`, `gfx.npk`, `font8x8.npk`, `cart.npk`, `sim.npk`, `lib.npk`) with `hidden`-field capability tokens (`LcdOffToken`, `VBlankToken`, `HBlankToken`, `Ch3WaveLock`, `PaletteGuard`), `jet_armed` one-way platform latch, `OAMF_XFLIP` 16-px sprite-pair column swap, redrawn 64-glyph 7x7 geometric font, and `comptime` 2bpp tile encoders.
- **`src/` (`nitgb-core` & `nitgb-verify`)**:
  - `src/contracts/`: Typed handles, DMG-01 MMIO/cycle tables, SM83 opcodes, `NitGbABI v1` rules (`113`-byte HRAM static-frame budget), and diagnostic catalog (`NITGB-VERIFY-001`..`007`).
  - `src/core/`: Arena pool, string interner (with checked 64-bit integer parsing), collision-free injective prefix-shielded symbol mangler (`f_`, `k_`, `v_`, `h_`, `.l_`, using `_L` local-slot separation), per-mapper `nitgb.toml` parser, `SourceMapV1` and its `.npk` declaration lookup (`npk_spans.npk`), and `nitgb-contracts.schema.json` serializer.
  - `src/ir/`: Textual LLVM `20.1.8` `.ll` lexer (with `x86_64` ABI struct field alignment), constant/global extractor, multi-index GEP & SSA parser, pre-narrowing freestanding DMG subset validator & 16-bit interval/error-status prover (refusing unproven `> 16`-bit operations, non-zero/unproven error statuses, multi-field aggregate values, non-zero mutable global initializers, odd integer widths, SIMD vectors, and `ptr`-embedding types with `NITGB-LOWER-002`), and 16-bit integer narrower.
  - `src/abi/`: 5-root call-graph colorer, shared helper cloner, disjoint `HRAM`/`WRAM0` `UNION` frame allocator (computing exact ABI struct byte size for `v_game_state` and refusing untyped escaping state pointers or unbound SSA registers), register-pair ABI lowerer, and `ROM0`/`ROMX, BANK[k]` planner (enforcing per-mapper bank limits, `MBC1` `$20/$40/$60` bank-hole exclusions, and same-bank `MainRoot` visibility for banked `ROMX` constants).
  - `src/codegen/`: SM83 MIR, 8/16-bit signed & unsigned ALU/div/rem/memory/branch/intrinsic selectors (including 16-bit GEP strides `1..32,767` B), parallel-copy `phi` de-SSA, store/reload coalescer, monotonic fixed-point `jr -> jp` branch relaxer, inline pre-`SP` boot RAM clear + `<= 10 B` HRAM `$FF80` OAM DMA `crt0` + `f_nitgb_bcall` (`28` B on 8-bit `MBC1`/`MBC3`; `48` B with `$2000`+`$3000` 9-bit bank latch on `MBC5` up to `512` banks), and 9-rule `.asm` emitter.
  - `src/verify/`: Static hardware verifier enforcing `NITGB-VERIFY-001` (ISR `push`/`pop` clobber soundness), `002` (VBlank `<= 4,560` T + OAM DMA), `003` (HBlank STAT `<= 80` T & Timer `<= 256` T, with multiplicative loop-trip accounting and rejection of general user loops anywhere inside `strict_wcet` ISRs), `004` (`ROM0[$0000]`/`[$0100]` reservation, inline boot RAM clear & `<= 10 B` DMA `ASSERT`), `005` (48 zero bytes at `$0104..$0133`), `006` (pre-link and post-link `--sym` cross-bank direct-call and `k_*` constant-access audit), and `007` (HRAM/WRAM0 frame budget & computed preemption/call-chain frame slot disjointness).
- **`lib/` & `driver/` (`nitgb` CLI)**: Bundled Nitpick OS/subprocess support modules (`lib/{nsys,nproc,nhash}.npk`) + turnkey CLI (`nitgb build`, `nitgb check`, `nitgb verify-asm`, `nitgb --help`, `nitgb --version`), private mode-`0700` temp workspace cleanup, `SourceMapV1` diagnostic remapper, dynamic `rgbasm --version` tagging, external `--boot-logo-file` patcher, and `NIKOS` single-call hook harness bridge sized to the cartridge's real `GameState`.
- **`examples/` (6 Trophy Cartridges)**:
  1. `01_hello_dmg` — 32 KiB `ROM_ONLY` redrawn 64-glyph 2bpp ASCII banner (`VBlank = 916 <= 4,560` T, including `20` T IRQ dispatch and `648` T OAM DMA).
  2. `02_joypad_sprites` — 32 KiB `ROM_ONLY` 60 FPS D-pad 16x16 sprite pair with automatic `OAMF_XFLIP` column swap & HRAM `$FF80` DMA.
  3. `03_dual_lyc_hud` — 32 KiB `ROM_ONLY` stationary top HUD (`LY 0..15`) + `LYC=16` HBlank split scroll (`StatRoot = 68 <= 80` T).
  4. `04_chiptune_apu` — 32 KiB `ROM_ONLY` 4-channel APU sequencer with linear `Ch3WaveLock` and `B`-button mute (`(rNR30 & 0x80) == 0` verified under PyBoy audio emulation).
  5. `05_mbc5_banked_world` — 64 KiB 4-bank `MBC5` nested cross-bank `ROM0 -> BANK[1] -> BANK[2] -> BANK[3]` trampoline proof (`f_nitgb_bcall` + 3-bank checksum update + `h_cur_rom_bank` restore + `--sym` post-link audit).
  6. `06_carbon_core_npk` — **`CARBON CORE: NITPICK EDITION`**: 64 KiB 4-bank `MBC5` run-and-gun platformer written 100% in Nitpick, verified across the 8 directed `CARBON CORE` oracle invariants (doc 06 also numbers 11 guarantees across static, SDK, and soak categories) and a seeded `3,600`-frame random-button preemption soak test in headless `PyBoy 2.9.1`.
- **`tests/` & `scripts/`**:
  - `tests/unit/test_{ir_abi,sdk_tokens,isel_sm83,verify_hw,driver_remap}.npk`
  - `tests/oracles/{isel_harness.npk,oracle_isel_exhaustive.py,oracle_dual_assembler.py,oracle_preemption_fuzz.py,oracle_source_map.py,oracle_overflow_trap.py}`
  - `scripts/ci_full_stack.sh`
- **`00`..`06`, `NOTICE`, `nitgb-contracts.schema.json`, `nitgb-workspace.toml`, `check_nitgb_plan.py`, `phase0-seed/`**: Architectural specification, `nitsm83` interface design notes, upstream notices, machine-checked validator, and Phase-0 seed.

## 4. Quickstart & Full-Stack Verification

Run the entire 7-gate build (`check_nitgb_plan.py` + `phase0-seed/verify_seed.sh`, freestanding static `nitgb-core` `-O0`/`-O2` + `nitgb`, 5 unit suites + `NITPICK-TYPE-080` capability-token privacy & I/O checks, 6 Trophy Cartridges, `-O0 == opt -O2` byte-identical `.asm` across all 6 cartridges, `NIKOS` single-call hook harness check, and all 4 `PyBoy 2.9.1` / `nitdmg` / assembler oracles):

```bash
bash scripts/ci_full_stack.sh
```

Or compile the standalone `./nitgb` CLI binary and invoke it directly:

```bash
# npkrt.o may sit next to npkc, in ../lib/nitpick/, or in a source build's build/ directory.
NPKRT_O="${NPKRT_O:-$(dirname "$(command -v npkc)")/npkrt.o}"
if [ ! -f "$NPKRT_O" ]; then
  NPKRT_O="$(dirname "$(command -v npkc)")/../lib/nitpick/npkrt.o"
fi

npkc --extra-picky=no-wildx driver/nitgb.npk -o /tmp/nitgb.ll
opt -O2 /tmp/nitgb.ll -o /tmp/nitgb.bc
llc -O2 -filetype=obj -relocation-model=static /tmp/nitgb.bc -o /tmp/nitgb.o
ld.lld -static /tmp/nitgb.o "$NPKRT_O" -o ./nitgb

./nitgb build examples/06_carbon_core_npk/nitgb.toml -o carbon-core-npk.gb --emit-asm carbon-core-npk.asm
./nitgb check --nikos examples/06_carbon_core_npk/nitgb.toml
./nitgb verify-asm carbon-core-npk.asm
```

## 5. Known Limitations

Where `nitgb` v1.0 cannot lower or statically bound a construct soundly on Sharp SM83, it refuses compilation with an error rather than silently emitting truncated or different code. Known limitations:

1. **16-bit SM83 arithmetic (`i8`/`i16` native; subset of `i32`/`i64` ops accepted when proven 16-bit, wide mul/div/rem/shifts/loads/stores unconditionally refused):** Cartridge gameplay math and state fields should use `bool`, `uint8`, `int8`, `uint16`, and `int16`. `i32`/`i64` `add`, `sub`, bitwise (`and`/`or`/`xor`), `icmp`, `select`, `phi`, `switch`, `getelementptr`, `call`, `ret`, `@llvm.{u,s}{min,max}`, and `@llvm.{u,s}{add,sub}.with.overflow` operations generated by `npkc` (such as bounded loop counters, `0..65535` `and` bitmasks, and array indexing) are accepted when `ll_validate` proves their inputs and results stay within `[-32768, 32767]` (signed) or `[0, 65535]` (unsigned). By contrast, `> 16`-bit (`i32`/`i64`) `mul`, `udiv`/`sdiv`, `urem`/`srem`, shifts (`shl`/`lshr`/`ashr`), `store`s, and non-truncated `load`s are **unconditionally refused** with `NITGB-LOWER-002` (`2002`) even if their values would fit in 16 bits (for example, an `int32` or `uint32` field in `GameState` cannot be stored), as are odd integer widths (`i24`, `i128`), SIMD vectors (`<N x T>`), and floating-point instructions.
2. **A failed runtime check stops the cartridge in `f_nitgb_trap` with its error code:** Every check that `npkc` leaves in the program (8/16-bit integer overflow, array bounds, `limit<...>`, `decreases`, a `pick` with no matching arm, division by zero) is kept live through narrowing, and `nitgb.toml` has no setting to turn it off. A check is elided only when `ll_validate.npk` proves it cannot fail (32/64-bit additions and subtractions proven to stay within 16 bits). When a check fails, it loads its error code into `A` and jumps to the shared 9-byte `ROM0` routine `f_nitgb_trap`, which executes `di`, stores the code in `h_trap_code` (`$FF8B`, aliased to `h_bcall_arg_a`), sets `rBGP = $FF` (black background), and loops forever at `.l_trap_hold`. Sprites stay visible, any active sound continues, and there is no text screen. The stored code is the compiler's trap number minus `4096` (`1` division by zero, `2` division overflow, `3` out of bounds, `6` `pick` without a match, `14` integer overflow, `15` `limit`, `19` shift range, `21` cast range, `23` `decreases`), or `255` for any other constant argument. A function whose entry block unconditionally traps or passes a non-constant argument to `@npk_trap` is refused with `NITGB-LOWER-002`, and any 32/64-bit value deciding a guard must be proven to fit in 16 bits like any other live value.
3. **`never fails` error-status elision & single-field value wrappers (`NITGB-LOWER-002`):** SM83 functions elide Nitpick's `{ RetTy, i32 }` / `{ i32 }` error-status tuple slot (`AbiLoc.ElidedStatusZero`); `ll_validate` proves every reachable status slot is `0` and refuses any function that writes, returns, or inspects a non-zero or unproven error status (or reads an overflow bit that does not come straight from its `@llvm.*.with.overflow` intrinsic) with `2002`. Passing or returning multi-field structs by value (rather than via `Struct->` pointers) or multi-index `extractvalue`/`insertvalue` paths is also refused with `2002` (1-field scalar capability-token wrappers such as `LcdOffToken` and `uint8`-backed `HBlankToken` are supported).
4. **Flat `i8`/`i16`/`i64` ROM constant tables, zero-initialized mutable globals & same-bank `ROMX` constant visibility (`NITGB-LOWER-002` / `NITGB-VERIFY-006`):** Module-level `fixed` (`constant`) tables must be flat `uint8`/`int8` (`i8`), `uint16`/`int16` (`i16`), or `comptime`-packed `int64` (`i64`) scalars or 1-D arrays; constant tables of `bool` (`i1`), structs, or nested arrays—as well as mutable module globals with non-zero initializers—are refused with `2002` (store mutable game state in `GameState` and initialize it in `on_init`). Any constant placed in `ROMX, BANK[N]` (`N > 0`, via `romx_b<N>_*`) may only be read directly by `MainRoot` functions assigned to that exact same `bank == N` (escaping a banked constant pointer or reading it from `ROM0`, an ISR root, or another `ROMX` bank is refused with `2002` pre-link and `1006` in the post-link `--sym` audit; keep shared lookup tables in `ROM0`).
5. **Acyclic call graph, no heap, no `ptr` in structs/globals, and at most one dynamic index per `getelementptr` (`stride` `1..32,767` B):** Direct or mutual recursion (`NITGB-LOWER-001` / `2001`), indirect calls, heap allocation, structs/`alloca`s/globals containing `ptr` fields (`2002`), and GEPs with two runtime indices or stride `>= 32,768` B (`2002`) are rejected on SM83. When invoking `nitgb-core` standalone on post-`opt` `.ll` whose `%GameState` definition was stripped by `opt`, pass `--raw-ll <pre-opt.ll>` (`nitgb build` and `nitgb check` pass `--raw-ll` automatically).
6. **ISR WCET loop scope (`NITGB-VERIFY-002` / `003`) & `--nikos` single-call hook harness:** Under `strict_wcet = true` (default), `wcet_cfg.npk` bounds acyclic ISR control flow plus `nitgb-core`'s fixed-trip shift, multiply, divide, and GEP-stride loops (`8` or `16` trips, multiplied across nested loops and calls). VBlank, Timer, and Serial/Joypad totals include the `20` T DMG IRQ dispatch; STAT's `80` T budget is the post-Mode-0 window, which starts after the HBlank wait that absorbs dispatch. STAT spans are computed over the full CFG by monotone fixed-point DP (never stopping early on large branching ISRs, and failing closed if a cycle prevents convergence), so a wait inside a helper and a wait that a branch can skip still contribute to the same `80` T window. A failed runtime check never returns from the handler, so its `ld a, <code>` + `jp f_nitgb_trap` exit is excluded from handler return cost while the compare and branch ahead of it count. General user loops anywhere inside `on_vblank`, `on_stat`, or `on_timer` are rejected (`1002` / `1003`). `nitgb check --nikos` runs `ikos-analyzer` on one call of each defined hook (`on_init`, `on_update`, `on_vblank`, `on_stat`, `on_timer`, `on_serial`, `on_joypad`) from zeroed `GameState` with constant-stubbed hardware reads (`sdk/hw.npk` returns `255u8` from `nitgb_hw_mmio_read` and `0u8` from `nitgb_hw_vram_read`). Because the cartridge keeps the same runtime checks as the analyzed IR, a "safe" result covers the cartridge within that single-call scope. Cross-frame invariants and asynchronous interrupt interleavings are checked by `NITGB-VERIFY-007` (disjoint static frame symbols) and `tests/oracles/oracle_preemption_fuzz.py` (`3,600`-frame headless `PyBoy` soak).
7. **Original monochrome `DMG-01` hardware scope & library-mode `sdk/sim.npk`:** `nitgb` v1.0 targets `DMG-01` (`ROM_ONLY <= 2` banks; `MBC1 <= 128` banks excluding `$20/$40/$60` bank-register holes, or `<= 32` banks when `sram_banks == 4`; `MBC3 <= 128` banks without RTC register wrappers; `MBC5 <= 512` banks; no CGB double-speed, VRAM bank 1, or color palette extensions). `sdk/sim.npk` is provided as a Nitpick host-testing library (used by `tests/unit/test_sdk_tokens.npk`); a standalone `nitgb sim` CLI subcommand is planned for a future release.
8. **`SourceMapV1` spans are function-level:** `npkc` emits no `!dbg` line info today, so each function or ISR instruction maps to its function's `.npk` file and declaration line/column rather than the individual statement; runtime `crt0`, vector, header, and OAM DMA rows map to the cartridge entry `.npk` file at `1:1` under their active section names. A function whose file `nitgb` can't find through the entry file's `use`/`mod:` graph maps to `<module>.npk:1:1`.

## 6. License, Credits & Provenance

- **License:** `nitgb` is licensed under the **Apache License, Version 2.0** (`Apache-2.0`; see the repository's root `LICENSE` file and `NOTICE`).
- **`lib/{nhash,nproc,nsys}.npk`:** Bundled unmodified and verified byte-for-byte against the Nitpick standard library (`alternative-intelligence-cp/nitpick`, `https://github.com/alternative-intelligence-cp/nitpick`, commit `2ab8d2c4`, Apache License 2.0; see `NOTICE`).
- **Hardware constant naming (`sdk/`):** MMIO register and flag names (`R_LCDC`, `LCDCF_ON`, `IEF_VBLANK`, `PADF_A`, `OAMF_XFLIP`, etc.) follow the `gbdev` community `hardware.inc` convention (CC0 1.0 public domain).
- **Redrawn bitmap font (`sdk/font8x8.npk`):** Redrawn 64-glyph 7x7 single-stroke geometric ASCII font (`bits 7..1`, `rows 0..6`, with `bit 0 == 0` and `row 7 == 0` verified on every glyph by `tests/unit/test_sdk_tokens.npk`).
