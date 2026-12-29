# 03 — Sharp SM83 Instruction Selection, De-SSA, Branch Relaxation & `nitsm83` Emitter

**Scope:** Track E (`PORT-09`, `PORT-10`, `PORT-12`)
**Files Owned:** `src/codegen/sm83_mir.npk`, `src/codegen/isel_alu_mem.npk`, `src/codegen/isel_cmp_branch.npk`, `src/codegen/isel_intrinsic_rt.npk`, `src/codegen/phi_elim.npk`, `src/codegen/reg_coalesce.npk`, `src/codegen/branch_relax.npk`, `src/codegen/crt0_trampoline.npk`, `src/codegen/asm_emitter.npk`

---

## 1. Verified SM83 Instruction Selection Catalog

The multi-byte and signed comparison sequences below are verified at two complementary levels by `tests/oracles/oracle_isel_exhaustive.py`:
1. **Python SM83 opcode-level model verification**: exhaustively checks all `65,536` `i8 × i8` pairs (`xor $80; cp` signed comparison and `rlca; sbc a, a` sign-extension) plus `19,968` multi-high-byte `(i16, delta)` pairs (`{$00, $01, $7F, $80, $FE, $FF} × 0..255 × 13` signed boundary deltas).
2. **Live headless `PyBoy 2.9.1` SM83 emulation (`tests/oracles/isel_harness.npk`)**: asserts that the emitted `isel_harness.asm` contains all 9 `REQUIRED_ASM_PATTERNS` (`rlca`, `sbc a, a`, `adc a, $FF`, `sbc a, d`, `xor $80`, `.l_divpc_`, `.l_d16pbc_`, `cpl`, `sub b` — prevented from constant-folding or algebraic cancellation by threading a runtime `R_SCY` `^ rt_z16` barrier through every intermediate value) and executes `9,216` live 16-bit page-crossing round-trips plus `>255` `i16 -> i64` widening (`300`, `-300`) and runtime-unfolded signed 8-bit and 16-bit `sdiv`, `srem`, `icmp`, `sext`, and `sub` checks.

### 1.1 Core 8-Bit & 16-Bit Arithmetic, Bitwise & Cast Templates

| LLVM IR Operation | Exact SM83 Lowering (`A` for `i8`, `HL` / `DE` for `i16`) | Bytes | T-Cycles | Carry / Flag Hazard Prevention Rule |
| :--- | :--- | :---: | :---: | :--- |
| `add i8 %a, %b` | `add a, c` (or `add a, $XX`) | 1–2 | 4–8 | Sets `Z, H, C`, `N=0` |
| `sub i8 %a, %b` | `sub c` (or `sub $XX`) | 1–2 | 4–8 | Sets `Z, H, C`, `N=1` |
| `and/or/xor i8` | `and c` / `or c` / `xor c` | 1–2 | 4–8 | Clears `C=0, N=0` |
| `add i16 %hl, %de` | `add hl, de` | 1 | 8 | `add hl, rr` does NOT modify `Z`; sets `C, H, N=0` |
| `add i16 %hl, imm16` *(signed or 16-bit const)* | `ld a, l; add a, LOW(imm); ld l, a; ld a, h; adc a, HIGH(imm); ld h, a` | 8 | 32 | Required for signed/16-bit constants (`imm = -1` -> `LOW=$FF, HIGH=$FF` so `$0105 + (-1) == $0104`, never `$0204`) |
| `add i16 %hl, zext(%u8)` *(unsigned `0..255` only)* | `ld a, l; add a, c; ld l, a; ld a, h; adc a, $00; ld h, a` | 7 | 28 | Strictly for zero-extended `u8` (`HIGH == 0`); never used for signed offsets |
| `sext i8 %a to i16` | `ld l, a; rlca; sbc a, a; ld h, a` | 4 | 16 | Computed strictly before any subsequent 16-bit `add` so `rlca`/`sbc` never clobbers low-byte Carry |
| `sub i16 %hl, %de` | `ld a, l; sub e; ld l, a; ld a, h; sbc a, d; ld h, a` | 6 | 24 | Unbroken low-to-high borrow chain with zero intervening flag-mutating ops |
| `and/or/xor i16` | `ld a, l; <op> e; ld l, a; ld a, h; <op> d; ld h, a` | 6 | 24 | Clobbers `A` |
| `trunc i16 %hl to i8` | `ld a, l` | 1 | 4 | Preserves flags |
| `zext i8 %a to i16` | `ld l, a; ld h, $00` | 3 | 12 | Preserves flags |

### 1.2 All 10 `icmp` Predicates on `i8` and `i16` (Without Z80 `S` or `P/V` Flags)
Unlike Zilog Z80, Sharp SM83 **has no Sign (`S`) or Parity/Overflow (`P/V`) flags** (`F` contains only `Z, N, H, C` in bits `7..4`, with bits `3..0` hardwired to `0`). `nitgb-core` uses the order-isomorphic `$80` sign-bit bias (`s + 128 == s ^ $80`), mapping signed `[-128, +127]` monotonically onto unsigned `[0, 255]`:

1. **Unsigned `i8` (`lhs` in `A`, `rhs` in `C`)**:
   - `cp c` $\rightarrow$ `Z = (lhs == rhs)`, `C = (lhs <u rhs)`.
2. **Signed `i8`**:
   - Flip sign bit `xor $80` on both operands before `cp`, yielding exact `Z = (lhs == rhs)` and `C = (lhs <s rhs)`.
3. **Unsigned `i16` (`HL` vs `DE`)**:
   - Compare high bytes (`ld a, h; cp d; jr nz, .l_cmp`), falling through on equal high bytes to `ld a, l; cp e`.
4. **Signed `i16` (`HL` vs `DE`)**:
   - Bias only the high bytes by `$80` (`d ^ $80` vs `h ^ $80`); when high bytes are equal, compare unsigned low bytes `l` vs `e`.
5. **All 10 Predicates (`eq, ne, ult, ule, ugt, uge, slt, sle, sgt, sge`)**:
   - Materialized cleanly from `(Z, C)` (swapping `(lhs, rhs)` for `ugt`/`ule`/`sgt`/`sle` so a single carry test suffices).

### 1.3 Shifts, Multiply, GEP Strides, Unsigned & Signed Divide/Remainder, Min/Max, `select` & `switch`
- **Constant & Variable Shifts (`isel_intrinsic_rt.npk`)**:
  - 8-bit `shl` (`add a, a`), `lshr` (`srl a`), `ashr` (`sra a`), and 16-bit `shl` (`add hl, hl`), `lshr` (`srl h; rr l`), `ashr` (`sra h; rr l`), with bounded `.l_sh8_*` / `.l_sh16_*` loop fallback for dynamic shift counts.
- **Multiply, GEP Element Strides, Unsigned `UDiv`/`URem` & Signed `SDiv`/`SRem` (`isel_intrinsic_rt.npk`, `isel_alu_mem.npk`)**:
  - `Mul`: inline 8-bit shift-and-add (`B * C -> A`, `.l_mull_*`, `8` trips) and 16-bit shift-and-add (`DE * BC -> HL`, `.l_m16l_*`, `16` trips).
  - `Gep` dynamic array stride: inline shifts for strides `1, 2, 4, 8, 16`, 8-bit shift-and-add (`.l_gepmul_*`, `8` trips) for other strides `3..255`, and 16-bit shift-and-add (`ld bc, $<stride_u16>`, `.l_gepm16_*`, `16` trips) for large element strides `256..32,767` (strides outside `1..32,767` fail closed with `2002`).
  - `UDiv` / `URem`: inline 8-bit (`.l_divl_*`) and 16-bit (`.l_d16l_*`) restoring binary long division with explicit zero-divisor guard (`div-by-0 -> 0`).
  - `SDiv` / `SRem`: true two's-complement signed 8-bit and 16-bit division and remainder (truncating quotient toward zero with remainder taking the sign of the dividend): inspects operand sign bits (`bit 7`), negates negative operands to unsigned magnitudes (`cpl; inc a` for 8-bit, two's-complement 16-bit negation for `BC`/`DE`, handling `INT8_MIN = -128` and `INT16_MIN = -32768` naturally in unsigned magnitude width), runs unsigned restoring division, and negates the quotient (`sign_a ^ sign_b`) or remainder (`sign_a`).
- **`@llvm.umin`/`umax`/`smin`/`smax`, `select` & `switch`**:
  - Min/max and `select` lower via `isel_icmp_or_select` + conditional `jr`; `switch` lowers to sequential 8-bit/16-bit arm comparisons with incoming `phi` edge copies on every arm and default edge.

---

## 2. Critical-Edge Splitting, Parallel-Copy De-SSA & Fixed-Point `jr`/`jp` Relaxation

### 2.1 Critical-Edge Splitting & Parallel-Copy `phi` Resolution (`src/codegen/phi_elim.npk`)
1. On conditional branches (`CondBr`) whose `true` target has incoming `phi` copies, `phi_elim.npk` emits a dedicated `.l_pedge_<id>:` trampoline label so edge copies execute only along the taken edge.
2. Simultaneous `phi` copies `(dst_1 <- src_1, ..., dst_k <- src_k)` are scheduled topologically:
   - Any pending copy whose `dst_ssa` is not read by another pending copy executes immediately.
   - Any remaining cycle (`(a, b) = (b, a)`) is broken by saving `copies[cyc].dst_ssa` into the root's reserved 2-byte HRAM slot `h_phi_tmp_r<0..4>`, executing `copies[cyc]`, and materializing dependent readers from `h_phi_tmp_r<0..4>`.

### 2.2 Monotonic Fixed-Point `jr` vs `jp` Relaxation (`src/codegen/branch_relax.npk`)
Because `nitsm83` treats an out-of-range `jr` as an assembly error rather than silently rewriting instructions:
1. Every function lives in its own `SECTION "Code_<mangled>", ROM0` (or `ROMX, BANK[k]`), giving intra-function branches exact section-relative byte offsets.
2. Intra-function branches start as 2-byte `jr` instructions.
3. `relax_branches_monotone` recomputes exact byte offsets and promotes any `jr` with `disp = tgt_off - (src_off + 2)` outside `[-128, +127]` to a 3-byte `jp`, repeating until a complete pass makes **zero** promotions (never demoting `jp` back to `jr`).

---

## 3. Nine-Rule Dual-Assembler Compliance (`nitsm83` + `RGBDS 1.0.4`)

`src/codegen/asm_emitter.npk` and `src/codegen/crt0_trampoline.npk` enforce all 9 `nitsm83` / `RGBDS 1.0.4` assembly dialect rules by construction:

1. **Colons & one label per line**: Exported labels `f_fn::`, file-local labels `v_slot:`, basic-block labels `.l_bb:` (`.l_*` is never the first label in a `SECTION`, and no label ever contains more than one `.`).
2. **Collision-free reserved-word prefix shield**: Every symbol begins with `f_` (code), `k_` (ROM constant), `v_` (`WRAM0`), `h_` (`HRAM`), or `.l_` (local BB), using prefix-free escaping (`_` $\to$ `_u`, `.` $\to$ `__`, `-` $\to$ `_m`, `$` $\to$ `_d`) and joining function-local frame slots with `_L` (`v_<fn>_L<local>`, `h_<fn>_L<local>`) so distinct Nitpick/LLVM identifiers (`a.b` vs `a__b`, or local `%ux` in `@f` vs global `@f_x`) never collide and none of the ~150 case-insensitive `nitsm83`/RGBDS reserved words can ever appear bare.
3. **Numeric `db` tables & valueless RAM `ds`**: ROM constants emit numeric `db $XX, ...` lines (zero string literals in `db`), while `WRAM0`/`HRAM` reservations emit valueless `ds N`.
4. **Bracket discipline & full `ldh` addresses**: `[hl]`, `[hl+]`, `[de]` for memory; `(...)` strictly for arithmetic; full 16-bit `ldh [$FF40], a` and `ldh [c], a`.
5. **`LOW(...)` and `HIGH(...)`**: Used whenever a 16-bit symbol feeds an 8-bit immediate (`ld a, HIGH(v_shadow_oam)`).
6. **One globally unique `SECTION` per function and per ROM constant table**: Enables deterministic bank packing across `ROM0` and `ROMX`.
7. **Fixed `ROM0` Vector & Header Reservations**: `crt0` reserves every byte of `$0000..$0067` (`Vec_Rst0`..`Vec_Joypad`) and `$0100..$014F` (`Cart_Header` with `ds 48, $00` at `$0104..$0133`).
8. **Inline Boot RAM Zeroing & `ASSERT`-Checked `LOAD` HRAM Copy**: Under `di` and **strictly inline before `ld sp, v_stack_top` or any `call` or `push`**, `f_nitgb_boot` zeroes all `WRAM0` (`$C000..$DFFF`, `$2000` B) and runtime `HRAM` (`$FF8A..$FFFE`, `117` B), initializes `ld sp, v_stack_top`, latches `h_cur_rom_bank = 1` (and `$3000 = 0` on `MBC5`), and copies `LOAD "HRAM_OamDma", HRAM[$FF80] ... ASSERT (h_oam_dma_end - h_oam_dma) <= 10 ... ENDL`.
9. **Bounded `UNION` nesting & `SourceMapV1` tracking**: Topological-depth `WRAM0` `UNION` blocks have flat nesting depth `1` (well below the 64-level assembler limit), and every emitted instruction—including `crt0`, vector, header, and OAM DMA rows—records its 1-based `.asm` line -> `.npk` span in `SourceMapV1`. Function and ISR rows map to the function's `.npk` file and declaration line/column until `npkc` emits `!dbg` line info; runtime `crt0`/vector/header/DMA rows map to the cartridge entry `.npk` file at `1:1` under their active section names.
