# 02 — Accepted LLVM 20.1.8 IR Subset, 5-Root Static-Stack Allocator & `NitGbABI v1`

**Scope:** Tracks C & D (`PORT-05`, `PORT-06`, `PORT-07`, `PORT-08`)
**Files Owned:** `src/ir/ll_lexer.npk`, `src/ir/ll_globals.npk`, `src/ir/ll_reader.npk`, `src/ir/ll_narrow.npk`, `src/ir/ll_validate.npk`, `src/abi/callgraph.npk`, `src/abi/root_clone.npk`, `src/abi/frame_alloc.npk`, `src/abi/abi_lower.npk`, `src/abi/bank_plan.npk`

---

## 1. Freestanding Nitpick Game Profile & Accepted LLVM 20.1.8 IR Grammar

### 1.1 Accepted `.npk` Game Subset
A `nitgb` cartridge is a `--extra-picky=no-wildx` Nitpick program obeying five freestanding constraints enforced by `src/ir/ll_validate.npk`, `src/abi/callgraph.npk`, `src/abi/frame_alloc.npk`, `src/abi/bank_plan.npk`, and `src/codegen/asm_emitter.npk` (`NITGB-LOWER-001`, `NITGB-LOWER-002`):
1. **8-bit & 16-bit SM83 integer & aggregate types**: `bool` (`i1`/`i8`), `uint8`/`int8` (`i8`), `uint16`/`int16` (`i16`), fixed-size structs (`struct:Foo` without embedded `ptr` fields; passed/mutated by pointer `Foo->`, with value aggregates limited to 1-field scalar capability-token wrappers), `enum:` tags, fixed-size arrays (`T[N]`), and top-level/argument borrowed pointers (`T->`, `fixed T[]`). Odd integer bit-widths (`i24`, `i33`, `i48`, `i128`, etc.), multi-field struct SSA values, and SIMD vector types (`<N x T>`) fail closed with `NITGB-LOWER-002` (`code: 2002`).
2. **Pre-narrowing interval-proven 16-bit soundness on `i32`/`i64` operations**: Before `ll_narrow.npk` runs, `src/ir/ll_validate.npk` inspects every function reachable from a cartridge hook (`on_init`, `on_update`, `on_vblank`, `on_stat`, `on_timer`, `on_serial`, `on_joypad`). Any `> 16`-bit (`i32`/`i64`) `mul`, `udiv`, `sdiv`, `urem`, `srem`, `shl`, `lshr`, `ashr`, `@llvm.{u,s}mul.with.overflow.i{32,64}`, `store` of `> 16` bits, `load` of `> 16` bits (unless immediately truncated to `i8`/`i16`), or unparseable/out-of-range constant (`insertvalue`, `switch` arms, binary/call/return operands) is unconditionally refused with `NITGB-LOWER-002` (`2002`). Every remaining live `i32`/`i64` instruction (`add`, `sub`, `and`/`or`/`xor`, `icmp`, `select`, `phi`, `switch`, `getelementptr`, `call`, `ret`, `@llvm.{u,s}{min,max}.i{32,64}`, `@llvm.{u,s}{add,sub}.with.overflow.i{32,64}`) must be proven by `ll_validate.npk`'s interprocedural fixed-point call-DAG (`m.fns.count + 2` passes) + dominated single-latch loop-induction interval analysis (including `and %x, K` for `0 <= K <= 65535` yielding `[0, K]`) to have inputs and result within `[-32768, 32767]` (signed ops / `icmp s*`) or `[0, 65535]` (unsigned ops / `icmp u*`, or a common 16-bit signed/unsigned domain for `icmp eq`/`ne`); unproven `> 16`-bit operations are refused with `2002`.
3. **Zero dynamic heap, floats, `ptr`-in-struct, non-zero mutable globals, or unresolved external calls on the SM83 path**: Heap allocations (`@npk_alloc`, `@calloc`, `@malloc`, etc.), floating-point types/instructions, structs/`alloca`s/globals embedding `ptr` (`x86_64` ABI pointer size `8` vs SM83 16-bit addresses), non-zero mutable global initializers, non-flat (`i1`, struct, or nested-array) ROM constant tables, ABI-altering parameter attributes (`byval`, `sret`, `inalloca`), unbound SSA `%reg` references, indirect function-pointer calls, and any unresolved external function call reachable from a cartridge hook fail compilation immediately with `NITGB-LOWER-002` (`code: 2002`).
4. **Acyclic per-root call graph**: Direct or mutual recursion in SM83 cartridge functions is rejected at compile time with `NITGB-LOWER-001` (`code: 2001`), enabling static-stack frame allocation.
5. **Single-call hook harness check + runtime checks**: `nitgb check --nikos` runs `ikos-analyzer` (`-d=var-pack-dbm-congruence -a=boa -a=dbz -a=nullity -a=prover`) on a closed harness sized to `[<game_state_bytes> x i8]` invoking one call of each defined hook from zeroed state with constant-stubbed hardware reads (`sdk/hw.npk` returns `255u8` from `nitgb_hw_mmio_read` and `0u8` from `nitgb_hw_vram_read`). That IR contains the runtime checks, and so does the cartridge, so a "safe" result covers the cartridge within the single-call scope. (An earlier `nitgb` deleted the checks after this analysis, and then "safe" said nothing about the cartridge.)
   - `src/ir/ll_narrow.npk` lowers the result and the overflow bit of 8/16-bit `@llvm.{u,s}{add,sub,mul}.with.overflow.*` to ordinary instructions. For 32/64-bit additions and subtractions, `ll_validate.npk` has proven that they stay within 16 bits, so the bit is `0` and the branch on it is left out. Wider multiplications are refused with `2002`.
   - A block that calls `@npk_trap(i32 <constant>)` is lowered like any other. The call becomes `ld a, <code>` + `jp f_nitgb_trap` (5 bytes), and nothing after it in the block is emitted. A non-constant argument is refused with `2002`, and so is a function whose entry block always traps.
   - `f_nitgb_trap` (`ROM0`, 9 bytes, in every cartridge) runs `di`, stores the code in `h_trap_code`, sets `rBGP` to `$FF`, and loops forever.

### 1.2 Post-`opt` LLVM 20.1.8 Grammar Handled by `src/ir/`
- **Module Globals, Exact Struct Layout & General Multi-Index GEP Walking (`ll_lexer.npk`, `ll_globals.npk`, `ll_reader.npk`):** Referenced flat `i8`/`i16`/`i64` constant arrays and scalar constants emit into `ROM0` or `ROMX, BANK[k]` as numeric `db $XX, ...` tables (with `ROMX, BANK[N]` constants for `N > 0` restricted strictly to `MainRoot` readers in the exact same `bank == N`, refusing cross-bank/ROM0/ISR reads or escaping pointers with `2002` pre-link and `1006` post-link `--sym`); referenced zero-initialized mutable globals emit into `WRAM0` as `ds N` (refusing non-zero mutable initializers with `2002`). Named `%<Struct> = type { ... }` definitions compute exact `x86_64` DataLayout field offsets and byte sizes (`ptr` sized/aligned at `8` B and rejected if reachable on SM83). `parse_gep_instr` walks all GEP indices step by step through nested `[N x T]`, `%NamedStruct`, and `{ ... }` types, accumulating constant offsets plus at most one runtime array index with stride `1..32,767` B (refusing variable struct indices, OOB struct fields, trailing indices past a scalar, or `>= 2` runtime indices with `2002`).
- **Function Signatures & Verified-Zero `{ RetTy, i32 }` Status Elision (`ll_reader.npk`, `ll_validate.npk`, `ll_narrow.npk`, `abi_lower.npk`):**
  - `npkc` emits functions as `define { <RetTy>, i32 } @"npk.<mod>.<fn>"(...)` (or `define { i32 }` for `NIL`), with balanced parameter-parenthesis scanning stripping benign LLVM attributes (`noundef`, `nonnull`, `dereferenceable(N)`, `align(N)`, `captures(none)`).
  - `ll_validate.npk` proves interprocedurally that every reachable `{ <RetTy>, i32 }` index-`1` and `{ i32 }` index-`0` status slot is `[0, 0]` (refusing any non-zero or unproven error-status write, return, or read, as well as any live overflow bit that is not read straight from its `@llvm.*.with.overflow` intrinsic, with `2002`), after which `ll_narrow.npk` and `abi_lower.npk` strip the zero status slot (`AbiLoc.ElidedStatusZero`) so SM83 functions return their payload directly in `A` (`1` B) or `HL` (`2` B).
- **16-Bit Narrowing & Identity Cast Folding (`ll_narrow.npk`):**
  - After `ll_validate.npk` proves every live `> 16`-bit operation fits in 16 bits, `ll_narrow.npk` narrows validated `i64`/`i32` values to `i16` while keeping 8-bit operations in `i8`.
  - Any `zext`, `sext`, or `trunc` whose source and destination both narrow to `16` bits (for example, `zext i16 %x to i64` or `sext i16 %x to i64`) converts directly to a 16-bit `LlOp.Move`, preserving both the high and low bytes in `HL`.
- **Accepted Instruction & Intrinsic Vocabulary (8-bit & 16-bit):**
  - Binary ALU & Div/Rem (`i8`/`i16`): `add`, `sub`, `mul`, `udiv`, `sdiv` (two's-complement signed, truncating toward zero), `urem`, `srem` (two's-complement signed, remainder sign matching dividend), `and`, `or`, `xor`, `shl`, `lshr`, `ashr`.
  - Comparisons & Casts: `icmp` (`eq, ne, ult, ule, ugt, uge, slt, sle, sgt, sge`), `zext`, `sext`, `trunc`.
  - Aggregates & Memory: `alloca` (static frame slot), `load`, `store`, `getelementptr`, single-index `extractvalue`, single-index `insertvalue`.
  - Control Flow & SSA: `br` (unconditional & `i1` conditional), `switch`, `ret`, `unreachable`, `phi`, `select`.
  - Builtin Intrinsics: `@llvm.{u,s}{min,max}.i{8,16}`, `@llvm.{u,s}{add,sub,mul}.with.overflow.i{8,16}`, `@llvm.assume`, `@llvm.lifetime.*`, and `@npk.hw.nitgb_hw_*`.

---

## 2. Five-Root Call-Graph Partition & Static-Stack `UNION` Frame Allocator

### 2.1 Why SM83 Demands Static Call-Graph Frames Over `SP` Stack Frames
Sharp SM83 has **no** Z80 `IX`/`IY` indexed addressing (`ld a, [ix+d]` does not exist) and cannot index directly off `SP`; reading a stack local requires `ld hl, sp+offset; ld a, [hl]` (`3` bytes, `20` T-cycles, clobbering `HL` and `F`). By contrast:
- An `HRAM` static local (`$FF8E..$FFFE`) accesses in **1 instruction (`ldh a, [h_slot]`: `2` bytes, `12` T-cycles, flags untouched)**.
- A `WRAM0` static local (`$C000..$DFFF`) accesses in **1 instruction (`ld a, [v_slot]`: `3` bytes, `16` T-cycles, `HL` and flags untouched)**.
- Function-local slot symbols join the escaped function name and escaped SSA name with `_L` (`h_<fn>_L<local>`, `v_<fn>_L<local>`; uppercase `L` never occurs as an escape tag after `_`), guaranteeing a local `%ux` in `@f` (`v_f_Lux`) can never collide with a module global `@f_x` (`v_f_ux`).

### 2.2 Five Preemption-Disjoint Call-Graph Roots
`src/abi/callgraph.npk` partitions all reachable functions from the cartridge entry hooks into **5 roots**:
1. `MainRoot` (`f_nitgb_boot` $\rightarrow$ `on_init` $\rightarrow$ `on_update`)
2. `VBlankRoot` (`$0040` $\rightarrow$ `on_vblank`)
3. `StatRoot` (`$0048` $\rightarrow$ `on_stat`)
4. `TimerRoot` (`$0050` $\rightarrow$ `on_timer`)
5. `SerialJoyRoot` (`$0058` / `$0060` $\rightarrow$ `on_serial` / `on_joypad`)

**Preemption Frame Non-Interference (`verify_frame_preemption_disjoint`, `NITGB-VERIFY-007`):**
Because hardware interrupts (`$0040..$0060`) asynchronously preempt `MainRoot` at any instruction boundary when `IME = 1`, `MainRoot` and every ISR root receive **strictly disjoint** `HRAM` and `WRAM0` scratch regions. Any helper reachable from more than one root is cloned per root (`root_clone.npk`, e.g. `util__r_vbl`), and `hw_verifier.npk` verifies directly from `FramePlan` that no two functions in different roots (or at different active DAG depths within the same root) share any non-folded frame slot symbol (`NITGB-VERIFY-007`, `code: 1007`).

### 2.3 Exact Static-Frame Coloring & `UNION` / `NEXTU` / `ENDU` Emission
- **HRAM Map (`$FF80..$FFFE`, 127 bytes):**
  - `$FF80..$FF89` (`10` B): `h_oam_dma` (`LOAD "HRAM_OamDma", HRAM[$FF80] ... ENDL`, guarded by `ASSERT (h_oam_dma_end - h_oam_dma) <= 10`).
  - `$FF8A..$FF8D` (`4` B, `HRAM[$FF8A]`):
    - `$FF8A`: `h_cur_rom_bank` (active `ROMX` bank low-8-bit shadow, initialized to `1` at boot).
    - `$FF8B`: `h_bcall_arg_a` (stashes incoming `RegA` parameter across `f_nitgb_bcall` bank switch). After a failed check the same byte is `h_trap_code`, the error code that `f_nitgb_trap` stores: the routine never returns, so no bank call needs the byte again.
    - `$FF8C`: `h_bcall_ret_a` (stashes 8-bit return `A` across `f_nitgb_bcall` bank restore).
    - `$FF8D`: `h_vblank_done` (set by `f_nitgb_isr_vblank` to wake the main frame `halt` loop).
  - `$FF8E..$FFFE` (`113` B, `HRAM_SCRATCH_CAP = 113`): partitioned across the 5 roots (`MainRoot <= 64` B, `VBlankRoot <= 20` B, `StatRoot <= 8` B, `TimerRoot <= 6` B, `SerialJoyRoot <= 6` B), holding each root's 2-byte `h_phi_tmp_r<0..4>` `phi` cycle-breaker plus hot leaf scalar SSA locals.
- **WRAM0 Map (`$C000..$DFFF`, 8,192 bytes):**
  - `$C000..$C09F` (`160` B): `v_shadow_oam` (page-aligned for `rDMA`).
  - `$C100..`: Singleton `v_game_state` struct (sized to the exact ABI byte size of the root state struct; if `--raw-ll` is omitted and no struct definition is present, any dynamic indexing or escaping of the root state pointer into `call`, `phi`, `select`, `store`, or `ret` fails closed with `2002`) + 1-byte `v_cur_rom_bank_hi` (`MBC5` `$3000` 9th bank-bit shadow), followed by disjoint per-root topological-depth `UNION ... NEXTU ... ENDU` `WRAM0` frame sections (flat 1-level `UNION` per `(root, dag_depth)` section, well below the 64-level assembler limit; unbound SSA `%reg` references have no fallback scratch slot and fail closed with `2002`).
  - `$DF00..$DFFF` (`256` B): Dedicated hardware call/ISR return-address stack (`v_stack_bottom` .. `v_stack_top`).

---

## 3. `NitGbABI v1` Register Calling Convention & Banked MBC Trampoline

### 3.1 Parameter & Return Register Assignment
| Data Shape | Parameter Passing | Return Register |
| :--- | :--- | :--- |
| Root `GameState->` (`ddep == 0`) | **Folded (`AbiLoc.FoldedRootState`)** — constant GEPs `ptr %s + K` fold symbolically to `[v_game_state + K]` | — |
| Status `i32` tuple slot | — | **Elided (`AbiLoc.ElidedStatusZero`)** |
| `bool`, `u8`, `i8` (`1` B) | Ord `0` $\rightarrow$ `A`; Ord `1` $\rightarrow$ `E`; Ord `2` $\rightarrow$ `D`; Ord `>= 3` $\rightarrow$ callee static param slot | `A` |
| `u16`, `i16`, non-root `ptr` (`2` B) | Ord `0` $\rightarrow$ `DE`; Ord `1` $\rightarrow$ `BC`; Ord `>= 2` $\rightarrow$ callee static param slot | `HL` |

### 3.2 Mapper Bank Limits & ISR-Safe `ROM0` Banked Call Trampoline (`f_nitgb_bcall`)
- **Enforced per-mapper `rom_banks` ceilings (`src/core/manifest.npk`, `src/abi/bank_plan.npk`):**
  - `rom_only`: `rom_banks == 2` (`32 KiB` `--tiny`).
  - `mbc1`: `rom_banks <= 128` (`<= 32` when `sram_banks == 4`, since `$4000` lines are shared between RAM bank select and upper ROM bank bits); explicit or auto-placed `ROMX` banks `$20` (`32`), `$40` (`64`), and `$60` (`96`) are rejected/skipped (`2002`).
  - `mbc3`: `rom_banks <= 128`.
  - `mbc5`: `rom_banks <= 512` (9-bit bank number: low 8 bits in `$2000`, bit 8 in `$3000`).
- **8-bit `MBC1`/`MBC3` trampoline (`28` bytes in fixed `ROM0`):** Caller loads `ld b, $<bank_u8>; ld hl, f_<callee>_bentry` and calls `f_nitgb_bcall`, which pushes `[h_cur_rom_bank]`, updates `[h_cur_rom_bank]` before latching `$2000` (plus `$4000` bits `5..6` when `MBC1` uses `> 32` banks), invokes `f_nitgb_jp_hl`, and restores `[h_cur_rom_bank]` + `$2000` before returning.
- **9-bit `MBC5` trampoline (`48` bytes in fixed `ROM0`):** Caller loads full 16-bit bank index `ld bc, $<bank_u16>; ld hl, f_<callee>_bentry` (`C = low 8 bits`, `B = bit 8` in `0..1`; `DE` is already copied into callee static param slots in the bank-agnostic `f_<callee>` prologue or unused before `f_nitgb_bcall`) and calls `f_nitgb_bcall`:

```asm
SECTION "ROM0_BankTrampoline", ROM0
f_nitgb_bcall::
    ldh [h_bcall_arg_a], a      ; 2B — save A if live
    ldh a, [h_cur_rom_bank]     ; 2B — read caller's low 8-bit ROMX bank
    ld d, a                     ; 1B — D = caller low bank byte
    ld a, [v_cur_rom_bank_hi]   ; 3B — read caller's 9th bank bit
    ld e, a                     ; 1B — E = caller high bank bit
    push de                     ; 1B — push caller 9-bit bank (D=lo, E=hi)
    ld a, c                     ; 1B — A = target bank low 8 bits
    ldh [h_cur_rom_bank], a     ; 2B — update low shadow BEFORE $2000 latch
    ld [$2000], a               ; 3B — latch MBC5 low 8 bank bits
    ld a, b                     ; 1B — A = target bank bit 8 (0 or 1)
    ld [v_cur_rom_bank_hi], a   ; 3B — update high shadow BEFORE $3000 latch
    ld [$3000], a               ; 3B — latch MBC5 9th bank bit
    ldh a, [h_bcall_arg_a]      ; 2B — restore incoming A
    call f_nitgb_jp_hl          ; 3B — invoke post-prologue f_<callee>_bentry
    ldh [h_bcall_ret_a], a      ; 2B — preserve 8-bit return value A
    pop de                      ; 1B — pop caller 9-bit bank (D=lo, E=hi)
    ld a, d                     ; 1B
    ldh [h_cur_rom_bank], a     ; 2B
    ld [$2000], a               ; 3B — restore MBC5 $2000
    ld a, e                     ; 1B
    ld [v_cur_rom_bank_hi], a   ; 3B
    ld [$3000], a               ; 3B — restore MBC5 $3000
    ldh a, [h_bcall_ret_a]      ; 2B — restore 8-bit return A (HL intact for 16-bit returns)
    ret                         ; 1B
f_nitgb_jp_hl::
    jp hl                       ; 1B  (Total = 48 bytes)
```
