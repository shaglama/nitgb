# 00 — Architecture, Pipeline & Nitpick Stress Matrix (`nitgb`)

**Project:** `nitgb` (*The Pure-Nitpick DMG Game Boy SDK, Hardware Verifier & `nitsm83` Lowerer*)
**Target Assembler:** `nitsm83` (Duet's pure-Nitpick SM83 assembler/linker) & RGBDS (`1.0.4` verified) dual-compatibility
**Automated CI Emulation:** Headless `PyBoy 2.9.1` DMG emulation (emitting standard 32 KiB / 64 KiB DMG `.gb` ROMs)
**Compiler Discipline:** 100% `--extra-picky=no-wildx` Nitpick (`.npk`), LLVM `20.1.8`, `NIKOS v2.5.2` (`ikos-analyzer` + `ikos-report`)

---

## 1. Mission: The 100% Pure-Nitpick Cartridge Vertical Stack

`nitgb` closes the Game Boy (`DMG-01`) cartridge development loop so a game's logic, 2bpp tile/font/sprite assets, PPU/APU/DMA drivers, SM83 instruction selector, static WCET/ISR hardware verifier, and CLI build pipeline are authored and verified **100% in Nitpick**:

```
                       game.npk  +  libnitgb (sdk/*.npk)
                       /                               \
     [Path A: Host Unit & Simulator Tests]        [Path B: DMG Cartridge ROM Target]
     npkc --extra-picky=no-wildx                  npkc --extra-picky=no-wildx
     llc + ld.lld + npkrt.o (x86_64 ELF)               |
          |                                            v
          v                                       opt (LLVM 20.1.8 SM83 Pinned Pipeline)
     ./test_sdk_tokens                            --passes="function(sroa,
     - DmgSimState shadow PPU/APU/OAM               instcombine<no-verify-fixpoint>,
     - HostFuzzRng deterministic input stream       early-cse,instcombine<no-verify-fixpoint>,
                                                    simplifycfg),dce"
                                                       |
                                                       +---> [Optional --nikos]
                                                       |     ikos-analyzer + ikos-report
                                                       v
                                                  nitgb-core (pure deterministic .ll -> .asm filter)
                                                  - Freestanding subset & 16-bit interval validator
                                                  - 5-Root disjoint static-frame UNION allocator
                                                  - NitGbABI v1 + SM83 isel + phi de-SSA + jr/jp relax
                                                  - nitgb-verify (ISR AF clobber, VBlank <= 4560T WCET,
                                                    Stat <= 80T HBlank, ROM0 vector/header/logo purity)
                                                       |
                                                       v
                                                  nitsm83 --sym (via lib/nproc.npk proc_spawn + proc_wait)
                                                  [or rgbasm + rgblink -d -p 0 -n + rgbfix -f hg]
                                                       |
                                                       v
                                                  Post-link --sym cross-bank call & k_* constant audit
                                                       |
                                                       v
                                                  game.gb  --->  Headless PyBoy DMG emulation
```

---

## 2. Two-Binary Split (`nitgb-core` vs `nitgb` Driver)

Following Nitpick Decision `D-206`, `nitgb` separates pure compilation/verification from OS process orchestration:

### 2.1 `nitgb-core` (`src/nitgb_core.npk`)
- **Pure deterministic filter**: reads canonicalized post-`opt` LLVM `20.1.8` `.ll` + `--raw-ll <raw.ll>` (for pre-`opt` struct type definitions; warns loudly on stderr if omitted) + `nitgb.toml` cartridge config, runs SM83 lowering and `nitgb-verify`, and writes deterministic dual-assembler-compatible `.asm` + JSON verification/source-map reports (`nitgb-contracts.schema.json`).
- **Zero subprocesses, zero filesystem crawling, zero ambient clock reads**: identical source inputs always emit byte-identical `.asm` at both `-O0` and `opt -O2`.
- **Exit codes**:
  - `0`: `.asm` emitted and all `nitgb-verify` static hardware checks passed.
  - `1`: Source `.npk` / `.ll` / hardware verification error (e.g., `NITGB-VERIFY-001` unsaved ISR `AF`, `NITGB-VERIFY-002` VBlank WCET `> 4,560` T-cycles, `NITGB-LOWER-001` recursion, `NITGB-LOWER-002` unsupported or out-of-range IR construct).
  - `2`: Invalid CLI invocation or malformed `nitgb.toml`.
  - `3`: Output file write failure only.

### 2.2 `nitgb` CLI Driver (`driver/nitgb.npk`)
- Built on Nitpick's standard process & syscall modules (`lib/nproc.npk`, `lib/nsys.npk`, `lib/nhash.npk` — invoking `proc_spawn = Proc(Path:exe, ProcArgs->:argv, ProcArgs->:env)` with `argv[0]` first and `await proc_wait(move(pr), Duration) -> ProcExit`, checking `wx.exited` before `wx.status` and handling `EProcDeadline`).
- Creates an exclusive mode-`0700` temporary working directory under `$TMPDIR` / `/tmp` (`getrandom` + `mkdir`) for intermediate `.ll`, `.bc`, `.o`, `.sym`, and `.db` artifacts and cleans up every file and directory via `defer` on exit.
- Ships **zero** Nintendo logo bytes anywhere in source or binaries; default `$0104..$0133` is 48 `$00` bytes (`NITGB-VERIFY-005`).
- **Implemented CLI subcommands**:
  - `nitgb build [<dir|nitgb.toml>] [-o <rom.gb>] [--emit-asm <out.asm>] [--report-dir <dir>] [--assembler auto|nitsm83|rgbds] [--boot-logo-file <48b.bin>] [--nikos]`:
    1. Reads `nitgb.toml` (`title`, `mbc = "rom_only" | "mbc1" | "mbc3" | "mbc5"`, `rom_banks`, `sram_banks`, `strict_wcet`).
    2. Invokes `npkc <entry.npk> --extra-picky=no-wildx -o <tmpdir>/raw.ll`.
    3. Runs LLVM `20.1.8` `opt` with the pinned SM83 pass pipeline (Section 3).
    4. Runs `compile_ll_with_raw_to_sm83` in-process to lower SM83 `.asm`, verify `NITGB-VERIFY-001`..`007`, and optionally write `wcet_report.json`, `isr_audit.json`, `frame_map.json`, `source_map.json`, and `diagnostics.json` to `--report-dir` (exiting `3` on any report write error).
    5. When `--nikos` is requested, builds a closed single-call hook harness sized to the cartridge's real `GameState` (`[<game_state_bytes> x i8]`) invoking one call of each defined entry hook (`on_init`, `on_update`, `on_vblank`, `on_stat`, `on_timer`, `on_serial`, `on_joypad`) from zeroed state with constant-stubbed hardware reads (`sdk/hw.npk` returns `255u8` from `nitgb_hw_mmio_read` and `0u8` from `nitgb_hw_vram_read`), emits bitcode `.bc`, and runs `ikos-analyzer` + `ikos-report`, failing if any unsafe check or warning is reported.
    6. Spawns **`nitsm83`** (`--sym <tmpdir>/cart.sym --dmg [--tiny] --cartridge <type> --pad 0 --title <TITLE>`) or **`RGBDS`** (`rgbasm` + `rgblink -d [-t] -p 0 -n <tmpdir>/cart.sym` + `rgbfix -f hg -p 0 -t <TITLE> -m <CART_HEX>`, querying `rgbasm --version` for the `RomChecksumsV1.assembler` tag), remapping located `FILE:LINE:COLUMN` diagnostics back to the originating `.npk` file via `SourceMapV1` while passing unlocated/continuation/summary lines through verbatim. Line/column stay `1:1` unless the LLVM IR carries `!dbg` metadata.
    7. Parses `<tmpdir>/cart.sym` (`BANK:ADDR NAME`) and runs the post-link `--sym` cross-bank direct-call and `k_*` banked-constant access audit (`NITGB-VERIFY-006`).
    8. Optionally applies `--boot-logo-file <48b.bin>` from a user-supplied file on disk, verifies the final `.gb` binary header, and writes `rom_checksums.json`.
  - `nitgb check [<dir|nitgb.toml>] [--emit-asm <out.asm>] [--report-dir <dir>] [--nikos]`:
    Runs Stages 1–5 (`npkc`, `opt`, SM83 lowering, `nitgb-verify`, and optional `NIKOS` single-call hook harness check) without invoking an assembler or writing a `.gb` ROM.
  - `nitgb verify-asm <file.asm>`:
    Runs `nitgb`'s standalone 9-rule `nitsm83`/RGBDS reserved-word prefix, single-dot label, and numeric-`db` syntax auditor on a cartridge's `.asm` listing (as `--emit-asm` writes it), and the checks of `NITGB-VERIFY-004` and `005` that need only its text: each fixed `ROM0` section, the boot clears, the DMA `ASSERT`, pinned HRAM frames and the zero-logo. A file that isn't a whole cartridge is refused. `SourceMapV1` remaps assembler `FILE:LINE:COLUMN` diagnostics to the originating `.npk` file; line/column stay `1:1` unless the LLVM IR carries `!dbg` metadata.
  - `nitgb --help` / `nitgb --version`.
  - *(Planned future subcommand: `nitgb sim` turnkey CLI wrapper around `sdk/sim.npk`; in v1.0, `sdk/sim.npk` is exercised directly as a Nitpick library by `tests/unit/test_sdk_tokens.npk`.)*

---

## 3. Pinned LLVM 20.1.8 `opt` Canonicalization Pipeline

`nitgb` pins an explicit scalar canonicalization pipeline rather than generic `opt -O2` because four standard `-O2` passes conflict with an 8-bit freestanding SM83 backend:
1. `inline` + `ipsccp` fold or delete `libnitgb` hardware intrinsic stubs (`nitgb_hw_mmio_read`, `nitgb_hw_mmio_write`, `nitgb_hw_oam_dma`) whose bodies are pure host placeholders prior to SM83 instruction selection.
2. `LoopUnroll` expands bounded loops (`while (i < 16)`), inflating `32 KiB` `ROM0` code size.
3. `LoopVectorize` and `SLPVectorizer` rewrite byte-array copies into `<8 x i8>` / `<16 x i8>` SIMD vector instructions that have no SM83 counterpart.
4. Bare `instcombine` inside a custom `--passes=...` pipeline asserts on multi-stage fixpoint checks unless `<no-verify-fixpoint>` is specified.

**Normative `nitgb` `opt` invocation (identical in `driver/pipeline.npk` and `scripts/ci_full_stack.sh`):**
```sh
opt --passes="function(sroa,instcombine<no-verify-fixpoint>,early-cse,instcombine<no-verify-fixpoint>,simplifycfg),dce" \
    -S raw.ll -o opt.ll
```
*(When `--nikos` generates bitcode `.bc` for `ikos-analyzer`, `lower-switch` is appended inside `function(...)`. `scripts/lower_select_for_nikos.py` then expands `select` and `freeze` because NIKOS v2.5.2 rejects those instructions.)*

Properties of this pipeline on `npkc --extra-picky=no-wildx` output:
- Preserves every `@npk.hw.nitgb_hw_*` MMIO/PPU/APU/DMA intrinsic call in exact program order (because `ipsccp` and function inlining are omitted).
- Promotes `alloca` struct/scalar temporaries into scalar SSA registers with `phi` nodes and structured `getelementptr` operations.
- Leaves `@npk_trap` / `@npk_chain_reset` assertion blocks intact in `raw.ll` for `--nikos` (`ikos-analyzer`), which checks the single-call hook harness over `raw.ll`, and for SM83 lowering, which keeps every non-proven check (including live 8/16-bit overflow bits): a failed check loads its error code into `A` and jumps to the shared `ROM0` routine `f_nitgb_trap`. Because the analyzed IR and the cartridge share the same runtime checks, a "safe" result covers the cartridge within the single-call scope.

---

## 4. Phase-0 Contract Freeze & Frozen Port Catalog (`PORT-01`..`PORT-14`)

No worker in Stages 1–5 may alter a signature in `src/contracts/*.npk` without re-passing `check_nitgb_plan.py` and `phase0-seed/verify_seed.sh`.

| Port ID | Producer Track | Consumer Track(s) | Contract Artifact / Module | Frozen Data Shape |
| :--- | :--- | :--- | :--- | :--- |
| `PORT-01` | Track A (Core/Handles) | All Tracks (`B..H`) | `src/contracts/handles.npk` | `SymId`, `BlockId`, `SectionId`, `VRegId`, `TileId`, `BankId`, `SourceLoc` |
| `PORT-02` | Track B (`libnitgb` HW/PPU) | Game code, Track G (Sim) | `sdk/hw.npk`, `sdk/ppu.npk`, `sdk/oam.npk` | `LcdOffToken`, `VBlankToken`, `HBlankToken`, `PaletteGuard`, `OamEntry` |
| `PORT-03` | Track B (`libnitgb` APU/IO) | Game code, Track G (Sim) | `sdk/apu.npk`, `sdk/joypad.npk`, `sdk/timer.npk`, `sdk/bcd.npk` | `Ch3WaveLock`, `JoyState`, `TacClock`, `Bcd6`, `audio_silence_all` |
| `PORT-04` | Track B (`libnitgb` Assets) | Game code, Track E (Emitter) | `sdk/gfx.npk`, `sdk/cart.npk` | `comptime` `row_lo_i64`/`row_hi_i64`, `macro:tile_8x8`, `ui_fits_20`, `CartHeader` |
| `PORT-05` | Track C (LLVM IR Reader) | Track D (ABI/Coloring) | `src/ir/ll_reader.npk` | `LlModule`, `LlFn`, `LlBlock`, `LlInstr`, `LlGlobal` (interval-validated `i16` IR) |
| `PORT-06` | Track D (Call-Graph & Roots) | Track D (Frames), Track F (Verify) | `src/abi/callgraph.npk` | 5-root DAG (`RootKind`), per-root helper clones, recursion rejection |
| `PORT-07` | Track D (Static-Frame Overlay) | Track E (ISel & ASM Emitter) | `src/abi/frame_alloc.npk` | Disjoint 5-root `HRAM` (`$FF8E..$FFFE`, `113` B) & `WRAM0` `UNION`/`NEXTU`/`ENDU` trees |
| `PORT-08` | Track D (`NitGbABI v1`) | Track E (ISel) | `src/contracts/abi_nitgb.npk` | `AbiLoc` (`RegA`, `RegE`, `RegD`, `RegDE`, `RegBC`, `RegHL`, `FoldedRootState`, `ElidedStatusZero`) |
| `PORT-09` | Track E (SM83 MIR & De-SSA) | Track E (Relax), Track F (Verify) | `src/codegen/sm83_mir.npk` | `Sm83Fn`, `Sm83Item` (exact byte size, T-cycles, reg/flag clobber masks) |
| `PORT-10` | Track E (CRT0 & MBC Trampoline) | Track E (ASM Out), Track F (Verify) | `src/codegen/crt0_trampoline.npk` | Fixed `$0000–$0067` vectors, `$0100–$014F` zero-logo header, inline RAM zero, `<=10B` `ASSERT` `$FF80` DMA, 28B/48B `f_nitgb_bcall` |
| `PORT-11` | Track F (`nitgb-verify`) | Track H (Driver & JSON Schema) | `src/verify/hw_verifier.npk` | `IsrClobberAuditV1`, `WcetReportV1` (`VBlank <= 4560T`, `Stat <= 80T`), preemption/vector/logo checks |
| `PORT-12` | Track E (`nitsm83` Emitter) | Track H (Driver & `nitsm83`) | `src/codegen/asm_emitter.npk` | 9-rule dual-assembler `.asm` text + `SourceMapV1` (`asm_line -> SourceLoc`) |
| `PORT-13` | Track H (`nitgb` CLI Driver) | End User, CI Oracles | `driver/nitgb.npk` | `lib/nproc.npk` (`Proc`/`ProcExit`) pipeline (`npkc -> opt -> nitgb-core -> nitsm83`), stderr remapper, `--sym` bank audit |
| `PORT-14` | Track G (Host Sim & Oracles) | CI & Trophy Cartridges | `sdk/sim.npk`, `tests/oracles/*` | `DmgSimState` host simulator, `nitsm83 == RGBDS` differential oracle, 6-rung ROM ladder |

---

## 5. Nitpick Language & Verifier Stress Matrix

Building `nitgb` and its reference DMG games exercises Nitpick's safety-critical features in ways distinct from hosted server/compiler workloads:

1. **`Rules<T>` + `limit<...>` Domain Refinements**: Enforces sub-byte/bounded game invariants (`hp <= 5`, `vis_col < 20`, `oam_idx < 40`) in Nitpick's type and contract system while the `--nikos` single-call hook harness (`-d=var-pack-dbm-congruence`, sized to the real `GameState` byte layout) checks buffer bounds, division by zero, and nullity across one call of each cartridge hook from zeroed state with constant-stubbed hardware reads (`sdk/hw.npk` returns `255u8` from `nitgb_hw_mmio_read` and `0u8` from `nitgb_hw_vram_read`).
2. **`hidden`-Field Scoped Capability Tokens**: Uses Nitpick module privacy (`hidden`, `NITPICK-TYPE-080`) and mutable borrows (`@`) to enforce temporal PPU/APU hardware state-machine rules (`VBlankToken`, `LcdOffToken`, `HBlankToken`, `Ch3WaveLock`) at typecheck time.
3. **`comptime func:` Metaprogramming**: Exercises compile-time bounded loops (`while ... decreases`), bitplanes, and `assert_static` folding across 2bpp tiles and 20-column UI layout checks.
4. **Async Subprocess Supervision (`lib/nproc.npk`)**: Exercises `proc_spawn = Proc(Path, ProcArgs->, ProcArgs->)`, `pidfd` reaping, nonblocking `stdout`/`stderr` dual-pipe draining via `await proc_wait(move Proc, Duration) -> ProcExit` (checking `exited` before `status`), `EProcDeadline`, and exhaustive `failsafe` error reachability (`REACH-002`).
