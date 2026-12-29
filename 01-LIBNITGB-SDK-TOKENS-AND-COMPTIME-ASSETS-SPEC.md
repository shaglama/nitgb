# 01 — `libnitgb` SDK, Hardware Capability Tokens & `comptime` Asset Pipeline

**Scope:** Track B (`PORT-02`, `PORT-03`, `PORT-04`)
**Files Owned:** `sdk/hw.npk`, `sdk/ppu.npk`, `sdk/oam.npk`, `sdk/apu.npk`, `sdk/joypad.npk`, `sdk/timer.npk`, `sdk/bcd.npk`, `sdk/gfx.npk`, `sdk/font8x8.npk`, `sdk/cart.npk`, `sdk/lib.npk`

---

## 1. Design Principle: Make DMG Hardware Footguns Uncompilable

Every class of hardware defect discovered during `CARBON CORE` v1.0 testing maps directly to a compile-time or build-time barrier in `libnitgb`:

| Real DMG Hardware Defect Class | `libnitgb` Compile-Time / Static Defense |
| :--- | :--- |
| Writing `$8000–$9FFF` VRAM during Mode 2/3 active scan (garbled tiles) | High-level `sdk/ppu.npk` and `sdk/gfx.npk` VRAM write APIs require `VBlankToken->` or `LcdOffToken->` (`hidden` fields; unforgeable outside `sdk/ppu.npk` — struct-literal construction outside `sdk/ppu.npk` fails with `NITPICK-TYPE-080`, and passing a wrong type fails with `NITPICK-TYPE-007`). Note that the low-level intrinsic `sdk/hw.npk::nitgb_hw_vram_write` is `pub` and re-exported by `sdk/lib.npk` for raw hardware access without a token. |
| VBlank handler exceeding `4,560` T-cycles (`10 × 456` T) and spilling into `LY=0` Mode 2/3 | `VBlankToken` tracks `tcycles_left` in `src/contracts/dmg_hw.npk` (used by `sdk/sim.npk`; `sdk/ppu.npk`'s `VBlankToken` carries a static `budget_rem` field that is not decremented at runtime), AND `nitgb-verify` computes a conservative worst-case T-cycle bound `<= 4,560` (`NITGB-VERIFY-002`) over acyclic ISR paths and `nitgb-core`'s fixed-trip `8x`/`16x` codegen micro-loops, rejecting general user loops under `strict_wcet`. |
| Writing `$FF30–$FF3F` Wave RAM while `rNR30.7 == 1`, or hanging CH3 bass on track stop | `apu_put_wave_byte` requires `Ch3WaveLock->` (`hidden bool:dac_off;`, `NITPICK-TYPE-080`) minted only by `apu_lock_wave_ram` (which zeroes `rNR30` first); `audio_silence_all` zeroes `rNR30`, `rNR12`, `rNR22`, `rNR32`, `rNR42`. |
| Diagnostic/sub-screen changing `rOBP0` (`$D0`) and leaving gameplay sprites washed out | `PaletteGuard` (`ppu_push_palettes` / `ppu_pop_palettes`, plus `ppu_restore_default_palettes`) restores canonical `rBGP`/`rOBP0`/`rOBP1` on screen transition. |
| Off-screen UI string clipping on 20-tile (`0..19`) LCD (`PAD:` starting at col 6 + 15 cols = col 20) | `limit<r_vis_col>` (`0..19`), `limit<r_vis_row>` (`0..17`), and `assert_static(comptime(ui_fits_20(col, len)))`. |
| Accidental Nintendo boot logo bytes in `$0104–$0133` | `crt0` emits `ds 48, $00` (48 zero bytes), `NITGB-VERIFY-005` rejects non-zero header logo bytes, and `nitsm83` never writes a built-in logo. |

---

## 2. `libnitgb` Module Specification

### 2.1 `sdk/hw.npk` — Register Map & Timing Constants
Defines typed `uint16` MMIO addresses (`$FF00..$FFFF`), `gbdev` `hardware.inc`-compatible bit flags (`LCDCF_*`, `IEF_*`, `PADF_*`, `OAMF_*`, CC0 public domain), and intrinsic hooks lowered inline by `nitgb-core`:
- **Joypad / Serial / Timer / IRQ:** `R_P1 = 0xFF00u16`, `R_SB = 0xFF01u16`, `R_SC = 0xFF02u16`, `R_DIV = 0xFF04u16`, `R_TIMA = 0xFF05u16`, `R_TMA = 0xFF06u16`, `R_TAC = 0xFF07u16`, `R_IF = 0xFF0Fu16`, `R_IE = 0xFFFFu16`.
- **APU (`$FF10–$FF3F`):** `R_NR10..R_NR14`, `R_NR21..R_NR24`, `R_NR30..R_NR34`, `R_NR41..R_NR44`, `R_NR50..R_NR52`, `R_WAVE_RAM = 0xFF30u16`.
- **PPU (`$FF40–$FF4B`):** `R_LCDC = 0xFF40u16`, `R_STAT = 0xFF41u16`, `R_SCY = 0xFF42u16`, `R_SCX = 0xFF43u16`, `R_LY = 0xFF44u16`, `R_LYC = 0xFF45u16`, `R_DMA = 0xFF46u16`, `R_BGP = 0xFF47u16`, `R_OBP0 = 0xFF48u16`, `R_OBP1 = 0xFF49u16`, `R_WY = 0xFF4Au16`, `R_WX = 0xFF4Bu16`.
- **Low-level intrinsic signatures** (preserved across `opt` because function inlining and `ipsccp` are omitted in the SM83 pass pipeline):
  - `pub func:nitgb_hw_mmio_write = NIL(uint16:reg, uint8:val) never fails` $\rightarrow$ `ld a, <val>; ldh [$FF00 + offset], a`.
  - `pub func:nitgb_hw_mmio_read = uint8(uint16:reg) never fails` $\rightarrow$ `ldh a, [$FF00 + offset]`.
  - `pub func:nitgb_hw_halt = NIL() never fails` $\rightarrow$ `halt; nop` (2B, 8T, avoiding the DMG `IME=0` `HALT` bug via trailing `nop`).

### 2.2 `sdk/ppu.npk` — Capability-Gated VRAM, Tilemaps, Palettes & `STAT LYC` Splits
- **Refinement Rules:**
  - `pub Rules<int32>:r_vis_col = { $ >= 0i32, $ < 20i32 };`
  - `pub Rules<int32>:r_vis_row = { $ >= 0i32, $ < 18i32 };`
  - `pub Rules<int32>:r_bg_col  = { $ >= 0i32, $ < 32i32 };`
  - `pub Rules<int32>:r_bg_row  = { $ >= 0i32, $ < 32i32 };`
- **Capability Tokens (`hidden` internals — zero public mint bypasses):**
  - `pub struct:LcdOffToken = { hidden bool:active; };` — passed to `on_init(LcdOffToken->:lcd, GameState->:s)` after `crt0` safely disables the LCD (checking `rLCDC.7` first so bare-`$0100` emulators never hang waiting for `rLY >= 144`), or minted by `ppu_disable_lcd()` after waiting for VBlank (`rLY >= 144`) and clearing `rLCDC.7`.
  - `pub struct:VBlankToken = { hidden int32:budget_rem; };` — passed exclusively to `on_vblank(VBlankToken->:vbl, GameState->:s)` by the compiler-emitted `$0040` `VBlankISR` wrapper (`sdk/ppu.npk` exposes **no** public `VBlankToken` constructor or mint helper).
  - `pub struct:HBlankToken = { hidden uint8:budget_rem; };` — Mode-0 HBlank capability token minted only by `ppu_wait_and_mint_hblank()` after polling `(rSTAT & $03) == 0` (`<= 80` T-cycles post-wait budget).
  - `pub struct:PaletteGuard = { hidden uint8:active; };` — minted by `ppu_push_palettes(bgp, obp0, obp1)` and consumed by `ppu_pop_palettes(move PaletteGuard)` (or reset directly via `ppu_restore_default_palettes()`) to restore canonical `rBGP = $E4`, `rOBP0 = $E0`, `rOBP1 = $C0` on sub-screen exit.

### 2.3 `sdk/oam.npk` — Page-Aligned Shadow OAM & HRAM `$FF80` DMA
- Reserves `SECTION "WRAM_ShadowOAM", WRAM0[$C000]` (`160` bytes, `LOW($C000) == $00` required by DMG `rDMA` high-byte transfer).
- Game logic stages sprites during `on_update` via `oam_clear_all()`, `oam_put_8x8(slot, x, y, tile, attr)`, and `oam_put_pair16(left_slot, x, y, left_tile, right_tile, attr)` (automatically swapping `left_tile` and `right_tile` whenever `OAMF_XFLIP` is set).
- Hardware transfer `oam_flush_dma(VBlankToken->:vbl)` invokes `call h_oam_dma` in HRAM `$FF80` (`10` bytes copied at boot from `LOAD "HRAM_OamDma", HRAM[$FF80]`, costing `648` T-cycles).

### 2.4 `sdk/apu.npk` — 4-Channel Chiptune & `Ch3WaveLock`
- Provides typed trigger helpers for `CH1` (Pulse+Sweep), `CH2` (Pulse), `CH3` (32-sample 4-bit Wave RAM), and `CH4` (LFSR Noise).
- **`apu_lock_wave_ram()` / `apu_put_wave_byte(...)` / `apu_unlock_wave_ram(...)`**: clears `rNR30 = $00` (`$FF1A`), mints `Ch3WaveLock`, writes `$FF30..$FF3F`, and re-enables `rNR30 = $80`.
- **`audio_silence_all()`**: unconditionally writes `$00` to `rNR30` (disabling CH3 DAC), `rNR32`, `rNR12`, `rNR22`, and `rNR42`.

### 2.5 `sdk/joypad.npk`, `sdk/timer.npk`, `sdk/bcd.npk`, `sdk/cart.npk`
- **`joy_poll_hw()` & `joy_update(JoyState->:j, held)`**: DMG two-nibble matrix read (`$20` D-pad, `$10` buttons, `$30` deselect), computing `held`, `pressed`, `released`, and the one-way catwalk `jet_armed` button-release latch (`joy_try_catwalk_drop`).
- **`timer_configure(TacClock:hz, uint8:tma)`**: configures `rTMA`, `rTIMA`, and `rTAC`.
- **`Bcd6` (`sdk/bcd.npk`)**: 6-digit decimal score arithmetic for HUD rendering without runtime division. Cartridge code on SM83 should use pointer-based `bcd6_reset` / `bcd6_add` (and `joy_reset` / `joy_update` for `JoyState`); value-passing/returning helpers `bcd6_zero`, `bcd6_add_small`, `joy_init`, and `joy_step` are host-test only (refused on SM83 because multi-field structs by value are rejected with `NITGB-LOWER-002`).
- **`sdk/cart.npk`**: Cartridge mapper metadata (`ROM_ONLY`, `MBC1`, `MBC3`, `MBC5`) and ROM bank validation rules.

---

## 3. Pure-Nitpick `comptime` 2bpp Graphics & Redrawn Font (`sdk/gfx.npk`, `sdk/font8x8.npk`)

### 3.1 `npkc` `comptime` Invariants
`sdk/gfx.npk` is structured around three Nitpick frontend invariants:
1. **`NITPICK-TYPE-035`**: Module-level `fixed` initializers accept literals, struct/array constants, enum tags, or direct `comptime(...)` calls—never runtime calls or outer cast expressions wrapping `comptime(...)`.
2. **`NITPICK-TYPE-004`**: `comptime func:` evaluates scalar (`int64`, `int32`, `uint32`, `bool`) control flow (`if`, `while ... decreases`), shifts, and bitwise ops, not array parameters, local array mutations, or narrowing `=>! uint8` casts inside the `comptime` body.
3. **Nitpick Decision Log `D-357`**: A `comptime func:` is emitted nowhere in `.ll` or ROM—it consumes **0 bytes** of the 32 KiB DMG cartridge.

### 3.2 Canonical 2bpp Encoding Idiom & Redrawn 7x7 Geometric Font
Pixels in an 8-pixel row are packed as a base-4 16-bit integer via `comptime func:pack_px8(p0..p7)` taking 8 shade values `0..3`, with `row_lo_i64` and `row_hi_i64` computing the low and high bitplane bytes in `0..255`:

```npk
pub comptime func:pack_px8 = int64(
    int64:p7, int64:p6, int64:p5, int64:p4,
    int64:p3, int64:p2, int64:p1, int64:p0
) {
    pass (((p7 & 3i64) << 14i64) | ((p6 & 3i64) << 12i64) |
          ((p5 & 3i64) << 10i64) | ((p4 & 3i64) << 8i64)  |
          ((p3 & 3i64) << 6i64)  | ((p2 & 3i64) << 4i64)  |
          ((p1 & 3i64) << 2i64)  | (p0 & 3i64));
};
```
`sdk/font8x8.npk` ships a redrawn 64-glyph (`0x20` `' '` .. `0x5F` `'_'`, `512` bytes) single-stroke 7x7 geometric uppercase ASCII font (including full 7x7 diagonal `%`, `/`, and `\`) on columns `bits 7..1` and `rows 0..6`, with `bit 0 == 0` and `row 7 == 0` enforced across all 64 glyphs by `tests/unit/test_sdk_tokens.npk`.
