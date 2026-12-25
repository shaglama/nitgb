# Phase-0 Seed Dispatch Brief — `nitgb` (`nitdmg-sdk`)

**Status:** Frozen Phase-0 Contracts & End-to-End Live Seed (`2026-12-24`, Rev 1.2)
**Author:** Gemini 4 Carbon

## 1. Purpose of `phase0-seed/`

This directory freezes the core Nitpick (`--extra-picky=no-wildx`) type, capability-token, ABI, static-verifier, and `nitsm83` emitter/diagnostic contracts before multi-agent parallel execution on Stages 1–5 (`WP-01`..`WP-47`).

Every module inside `src/contracts/` is **live-compiled and executed** against `npkc`, LLVM `20.1.8` (`opt`, `llc`, `ld.lld`), `NIKOS` (`ikos-analyzer` + `ikos-report`), `lib/nproc.npk` (`proc_spawn = Proc(Path:exe, ProcArgs->:argv, ProcArgs->:env)` + `await proc_wait(move Proc:p, Duration:within) -> ProcExit`), RGBDS `1.0.4` (`rgblink -d -t -p 0` + `rgbfix -f hg -p 0 -t 'NITGB SEED' -m 0x00` matching `nitsm83 --dmg --tiny --cartridge rom_only --pad 0 --title 'NITGB SEED'`), and headless `PyBoy 2.9.1`.

## 2. Frozen Contract Files (`src/contracts/`)

| File | Module | Ports Anchored | Verified Guarantees |
| :--- | :--- | :--- | :--- |
| `src/contracts/handles.npk` | `mod:handles` | `PORT-01`, `PORT-13` | `SymId`, `BlockId`, `SectionId`, `VRegId`, `TileId`, `BankId`, `SourceLoc` (`r_nonneg_id`, `r_rom_bank`, `r_line_no`, `r_col_no`) |
| `src/contracts/dmg_hw.npk` | `mod:dmg_hw` | `PORT-02`, `PORT-03`, `PORT-04`, `PORT-14` | `DMG_VBLANK_TCYCLES` (`4560`), `DMG_OAM_DMA_TCYCLES` (`648`), `DMG_HBLANK_SAFE_TCYCLES` (`80`), `hidden`-field `LcdOffToken` / `VBlankToken` / `Ch3WaveLock`, `DmgSimState`, `comptime` `ui_fits_20`, scalar `comptime` 2bpp `row_lo_i64` / `row_hi_i64` |
| `src/contracts/sm83_ir.npk` | `mod:sm83_ir` | `PORT-06`, `PORT-09`, `PORT-11` | 5-root preemption enum `RootKind` (`MainRoot`, `VBlankRoot`, `StatRoot`, `TimerRoot`, `SerialJoyRoot`), `CLOB_A..CLOB_L` + `CLOB_F`, `verify_isr_contract`, monotonic `can_use_jr` (`[-128, +127]` from `src + 2`) |
| `src/contracts/abi_nitgb.npk` | `mod:abi_nitgb` | `PORT-07`, `PORT-08`, `PORT-10` | `NitGbABI v1` `classify_param` / `classify_return` (folding singleton `GameState->` and stripping `never fails` `{ RetTy, i32 }` status word), `needs_bank_trampoline`, `hram_roots_fit` (`<= 113` B in `$FF8E..$FFFE`) |
| `src/contracts/diag_catalog.npk` | `mod:diag_catalog` | `PORT-12`, `PORT-13` | `NitGbDiagCode` (`1001..3001`), `has_safe_nitsm83_prefix` (`f_`, `k_`, `v_`, `h_`, `.l_`), `parse_nitsm83_diag_line` (`FILE:LINE:COLUMN: error\|warning: TEXT`, returning `matched: false` for bare `error: TEXT`, space-indented continuations, and summary lines so the driver passes them through verbatim) |

## 3. Mandatory Nitpick Coding Rules Discovered Live

1. **Always pass absolute root paths to `npkc`**: `npkc /abs/path/to/root.npk -o /abs/path/out.ll --extra-picky=no-wildx` (relative paths can fail with exit `2` without diagnostics).
2. **`enum` & `struct` semicolons**: Every `enum` variant and every `struct` field in Nitpick terminates with `;` (never `,`).
3. **Vacant-value `Rules<T>` (D-308 / `TYPE-077`)**: Any `Rules<T>` attached via `limit<Rule>` to a struct field MUST hold on the type's zero/vacant value (`0`), e.g. `$ >= 0i32, $ < 20i32`.
4. **Explicit `pass NIL;` & `drop f();` (`FLOW-001`, `TYPE-039`, `D-163`)**: Every `NIL`-returning function must end with `pass NIL;`. Call `never fails` `NIL` functions in statement position with `drop f(...);`, and value-returning `never fails` functions with `raw f(...)`.
5. **No C `? :` ternary (`PARSE-011`) and no uninitialized copy-only `$$m` (`ASSIGN-001`, `DEF-345`)**: Use `if (...) { ... } else { ... }`, and explicitly initialize any non-dropping aggregate before taking `$$m`.
6. **Module-level `comptime` initializers (`TYPE-004`, `TYPE-009`, `TYPE-035`)**: `comptime func:` cannot mutate local arrays or execute narrowing `=>! uint8` inside the `comptime` body, and module-level `fixed` initializers accept pure `comptime(...)` calls without outer runtime casts (`fixed int64[N]` at module scope or `comptime(...) =>! uint8` inside function initializers / generated tables).
7. **Subprocess driver rules (`lib/nproc.npk`)**: `async func:main = int32(cstring[]:argv)` must declare `cstring[]` parameter (`TYPE-083`), push `argv[0]` (executable name) first into `ProcArgs`, call `proc_spawn(exe_path, @argv, @env) -> Proc`, pass `move(pr)` and an explicit `Duration` deadline into `await proc_wait(move(pr), within) -> ProcExit`, test `wx.exited` **before** reading `wx.status` (children ended by a signal have no exit status), read captured `wx.out` / `wx.err`, and list `EProcArgs`, `EProcSpawn`, `EProcDeadline`, `EProcWait` explicitly in `func:failsafe = int32(Error:e)` (`REACH-002`).

## 4. Live Verification Gate (`bash verify_seed.sh`)

- **Gate 1 (`npkc` + obligations)**: `0` warnings/errors, obligation rows and reach summary emitted cleanly.
- **Gate 2 (`-O0` native execution)**: `18/18` contract self-tests PASS; emits `219` lines of dual-assembler (`nitsm83` + `RGBDS 1.0.4`) SM83 assembly (including inline `di` boot clearing of `$C000..$DFFF` and `$FF8A..$FFFE` before `ld sp, v_stack_top` or any `call`/`push`, and `ASSERT (h_oam_dma_end - h_oam_dma) <= 10`).
- **Gate 3 (`opt -O2` + `llc -O2` differential check)**: `cmp -s` byte-identical `seed_cart_O0.asm == seed_cart_O2.asm`.
- **Gate 4 (SM83 canonical `opt` pass pipeline)**: `--passes="function(sroa,instcombine<no-verify-fixpoint>,early-cse,instcombine<no-verify-fixpoint>,simplifycfg),dce"` succeeds cleanly.
- **Gate 5 (`lib/nproc.npk` assembler + headless `PyBoy` DMG emulation)**: Assembles `32,768`-byte `seed_cart.gb` (48 `$00` bytes at `$0104-$0133`), ticks `220` DMG frames, and asserts `VBlankISR` + `TimerISR` ticks, HRAM `$FF80` OAM DMA sprite transfer, `$FF8A` HRAM boot-clear, `rBGP=$E4`, `rOBP0=$E0`, and `rNR30.7=0`.
- **Gate 6 (`NIKOS` soundness gate)**: `ikos-analyzer` (`-d=var-pack-dbm-congruence -a=boa -a=dbz -a=nullity -a=prover`) + `ikos-report` proves `run_contract_selftests` SAFE (`0` definite unsafe checks, `0` warnings).
