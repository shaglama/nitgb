#!/usr/bin/env bash
# scripts/ci_full_stack.sh — End-to-End Build, Soundness, Determinism & Emulation Verification Gate (WP-47)
# Part of nitgb v1.0 (Pure-Nitpick DMG Game Boy SDK & nitsm83 Lowerer)
# Made with Gemini 4 Carbon

set -euo pipefail
unset BASH_ENV

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

ulimit -n 1024 2>/dev/null || true

NPKC="${NPKC:-${NITGB_NPKC:-$(command -v npkc || true)}}"
if [[ -z "$NPKC" && -n "${NITPICK_ROOT:-}" && -x "${NITPICK_ROOT}/build/npkc" ]]; then
    NPKC="${NITPICK_ROOT}/build/npkc"
fi
if [[ -z "$NPKC" || ! -x "$NPKC" ]]; then
    echo "error: npkc not found on PATH (set NPKC or add npkc to PATH)" >&2
    exit 2
fi

NPK_BIN_DIR="$(cd "$(dirname "$NPKC")" && pwd)"
if [[ -z "${NPKRT_O:-}" ]]; then
    if [[ -f "$NPK_BIN_DIR/npkrt.o" ]]; then
        NPKRT_O="$NPK_BIN_DIR/npkrt.o"
    elif [[ -f "$NPK_BIN_DIR/../lib/nitpick/npkrt.o" ]]; then
        NPKRT_O="$(cd "$NPK_BIN_DIR/../lib/nitpick" && pwd)/npkrt.o"
    elif [[ -n "${NITPICK_ROOT:-}" && -f "${NITPICK_ROOT}/build/npkrt.o" ]]; then
        NPKRT_O="${NITPICK_ROOT}/build/npkrt.o"
    else
        echo "error: npkrt.o not found next to npkc, in ../lib/nitpick, or in NITPICK_ROOT/build (set NPKRT_O=/path/to/npkrt.o)" >&2
        exit 2
    fi
fi

find_llvm_tool() {
    local primary="$1"
    local fallback="$2"
    if command -v "$primary" >/dev/null 2>&1; then
        command -v "$primary"
    elif command -v "$fallback" >/dev/null 2>&1; then
        command -v "$fallback"
    fi
}

OPT="${OPT:-${NITGB_OPT:-$(find_llvm_tool opt opt-20)}}"
LLC="${LLC:-${NITGB_LLC:-$(find_llvm_tool llc llc-20)}}"
LLD="${LLD:-${NITGB_LLD:-$(find_llvm_tool ld.lld ld.lld-20)}}"
for tool_var in OPT LLC LLD; do
    tool_val="${!tool_var}"
    if [[ -z "$tool_val" || ! -x "$tool_val" ]]; then
        echo "error: required LLVM 20.1.8 tool ($tool_var) not found on PATH" >&2
        exit 2
    fi
done

NITSM83="${NITSM83:-${NITGB_NITSM83:-$(command -v nitsm83 || true)}}"
RGBASM="${RGBASM:-${NITGB_RGBASM:-$(command -v rgbasm || true)}}"
RGBLINK="${RGBLINK:-${NITGB_RGBLINK:-$(command -v rgblink || true)}}"
RGBFIX="${RGBFIX:-${NITGB_RGBFIX:-$(command -v rgbfix || true)}}"

IKOS_ANALYZER="${IKOS_ANALYZER:-${IKOS:-${NITGB_IKOS:-$(command -v ikos-analyzer || true)}}}"
# An analyzer that doesn't start (a missing shared library, say) counts as none.
NIKOS_MISSING=""
if [[ -z "$IKOS_ANALYZER" || ! -x "$IKOS_ANALYZER" ]]; then
    NIKOS_MISSING="ikos-analyzer not found on PATH (or IKOS_ANALYZER)"
elif ! "$IKOS_ANALYZER" --version >/dev/null 2>&1; then
    NIKOS_MISSING="$IKOS_ANALYZER doesn't start"
fi
if [[ -z "$NIKOS_MISSING" ]]; then
    IKOS_REPORT="${IKOS_REPORT:-${NITGB_IKOS_REPORT:-$(dirname "$IKOS_ANALYZER")/ikos-report}}"
    if [[ ! -x "$IKOS_REPORT" ]]; then
        IKOS_REPORT="$(command -v ikos-report || true)"
    fi
else
    IKOS_REPORT="${IKOS_REPORT:-${NITGB_IKOS_REPORT:-$(command -v ikos-report || true)}}"
fi

export NPKC NPKRT_O OPT LLC LLD NITSM83 RGBASM RGBLINK RGBFIX IKOS_ANALYZER IKOS_REPORT

WORK_TMP="$(mktemp -d "${TMPDIR:-/tmp}/nitgb_ci_XXXXXX")"
trap 'rm -rf "$WORK_TMP" "$REPO_ROOT/phase0-seed/build"' EXIT

assert_err_contains() {
    local err_file="$1"
    local needle="$2"
    local context_desc="$3"
    if ! grep -Fq "$needle" "$err_file"; then
        echo "error: $context_desc: expected diagnostic substring '$needle' in $err_file, got:" >&2
        cat "$err_file" >&2
        exit 1
    fi
}

CARTS=(
    01_hello_dmg
    02_joypad_sprites
    03_dual_lyc_hud
    04_chiptune_apu
    05_mbc5_banked_world
    06_carbon_core_npk
)

echo "[1/7] Verifying architecture plan & phase0-seed baseline..."
python3 -Werror -B check_nitgb_plan.py
bash --norc --noprofile "$REPO_ROOT/phase0-seed/verify_seed.sh"
rm -rf "$REPO_ROOT/phase0-seed/build"

echo "[2/7] Compiling freestanding static nitgb-core (-O0 & -O2) and nitgb CLI (--extra-picky=no-wildx)..."
"$NPKC" --extra-picky=no-wildx src/nitgb_core.npk -o "$WORK_TMP/nitgb_core.ll"
"$LLC" -O0 -filetype=obj -relocation-model=static "$WORK_TMP/nitgb_core.ll" -o "$WORK_TMP/nitgb_core_O0.o"
"$LLD" -static "$WORK_TMP/nitgb_core_O0.o" "$NPKRT_O" -o "$WORK_TMP/nitgb-core-O0"

"$OPT" -O2 "$WORK_TMP/nitgb_core.ll" -o "$WORK_TMP/nitgb_core_O2.bc"
"$LLC" -O2 -filetype=obj -relocation-model=static "$WORK_TMP/nitgb_core_O2.bc" -o "$WORK_TMP/nitgb_core_O2.o"
"$LLD" -static "$WORK_TMP/nitgb_core_O2.o" "$NPKRT_O" -o "$WORK_TMP/nitgb-core"

"$NPKC" --extra-picky=no-wildx driver/nitgb.npk -o "$WORK_TMP/nitgb.ll"
"$OPT" -O2 "$WORK_TMP/nitgb.ll" -o "$WORK_TMP/nitgb.bc"
"$LLC" -O2 -filetype=obj -relocation-model=static "$WORK_TMP/nitgb.bc" -o "$WORK_TMP/nitgb.o"
"$LLD" -static "$WORK_TMP/nitgb.o" "$NPKRT_O" -o "$WORK_TMP/nitgb"

export NITGB_BIN="$WORK_TMP/nitgb"
export PATH="$WORK_TMP:$PATH"

echo "[3/7] Running all 5 pure-Nitpick unit test suites (tests/unit/*.npk) & negative token/I/O checks..."
for ut in tests/unit/test_*.npk; do
    bn="$(basename "$ut" .npk)"
    "$NPKC" --extra-picky=no-wildx "$ut" -o "$WORK_TMP/$bn.ll"
    "$LLC" -O0 -filetype=obj -relocation-model=static "$WORK_TMP/$bn.ll" -o "$WORK_TMP/$bn.o"
    "$LLD" -static "$WORK_TMP/$bn.o" "$NPKRT_O" -o "$WORK_TMP/$bn"
    "$WORK_TMP/$bn"
done

# Capability-token privacy gate (AT-05 & AT-06 / B1):
#   0. sdk/ppu.npk must expose zero public VBlankToken mint helpers.
#   1. Positive control receiving legitimate LcdOffToken-> / VBlankToken-> / Ch3WaveLock MUST compile.
#   2. Forging LcdOffToken{ active: true }, VBlankToken{ budget_rem: 4560i32 }, or Ch3WaveLock{ dac_off: true }
#      with their real hidden field names & types outside sdk/ MUST fail with NITPICK-TYPE-080 (hidden field privacy)!
if grep -q "ppu_mint_vblank_token" "$REPO_ROOT/sdk/ppu.npk"; then
    echo "error: AT-06 violation: sdk/ppu.npk must not export a public VBlankToken mint function!" >&2
    exit 1
fi

mkdir -p "$WORK_TMP/neg_tok"
ln -s "$REPO_ROOT/sdk" "$WORK_TMP/neg_tok/sdk"

cat > "$WORK_TMP/neg_tok/pos_tokens.npk" << 'EOF'
mod:pos_tokens;
use "./sdk/lib.npk".*;
pub struct:S = { uint8:x; };
pub func:on_init = NIL(LcdOffToken->:lcd, S->:_~s) never fails {
    drop ppu_bg_put_lcdoff(lcd, 0i32, 0i32, 0u8);
    pass NIL;
};
pub func:on_vblank = NIL(VBlankToken->:vbl, S->:_~s) never fails {
    drop oam_flush_dma(vbl);
    pass NIL;
};
pub func:on_update = NIL(S->:_~s) never fails {
    Ch3WaveLock:lk = raw apu_lock_wave_ram();
    drop apu_put_wave_byte(@lk, 0i32, 255u8);
    drop apu_unlock_wave_ram(move(lk));
    pass NIL;
};
func:main = int32(cstring[]:_~argv) { exit 0i32; };
func:failsafe = int32(Error:e) {
    pick (e) {
        (OutOfBounds) { exit 84i32; }, (IntOverflow) { exit 83i32; },
        (DivByZero) { exit 86i32; }, (DivOverflow) { exit 87i32; },
        (ShiftRange) { exit 85i32; }, (LimitViolated) { exit 81i32; },
        (DecreasesViolated) { exit 99i32; }, (HeapOom) { exit 92i32; },
        (HeapBadRequest) { exit 91i32; }, (StackExhausted) { exit 97i32; },
        (MachineFault) { exit 98i32; }, (Unreachable) { exit 95i32; },
        (WildLeak) { exit 96i32; }, (DriverLeak) { exit 94i32; },
        (*) { exit 99i32; }
    }
    exit 9i32;
};
EOF
"$NPKC" --extra-picky=no-wildx "$WORK_TMP/neg_tok/pos_tokens.npk" -o "$WORK_TMP/neg_tok/pos_tokens.ll"

cat > "$WORK_TMP/neg_tok/forge_lcdoff.npk" << 'EOF'
mod:forge_lcdoff;
use "./sdk/lib.npk".*;
func:bad = NIL() never fails {
    LcdOffToken:t = LcdOffToken{ active: true };
    drop ppu_bg_put_lcdoff(@t, 0i32, 0i32, 0u8);
    pass NIL;
};
func:main = int32(cstring[]:_~argv) { exit 0i32; };
func:failsafe = int32(Error:e) {
    pick (e) {
        (OutOfBounds) { exit 84i32; }, (IntOverflow) { exit 83i32; },
        (DivByZero) { exit 86i32; }, (DivOverflow) { exit 87i32; },
        (ShiftRange) { exit 85i32; }, (LimitViolated) { exit 81i32; },
        (DecreasesViolated) { exit 99i32; }, (HeapOom) { exit 92i32; },
        (HeapBadRequest) { exit 91i32; }, (StackExhausted) { exit 97i32; },
        (MachineFault) { exit 98i32; }, (Unreachable) { exit 95i32; },
        (WildLeak) { exit 96i32; }, (DriverLeak) { exit 94i32; },
        (*) { exit 99i32; }
    }
    exit 9i32;
};
EOF
if "$NPKC" --extra-picky=no-wildx "$WORK_TMP/neg_tok/forge_lcdoff.npk" -o "$WORK_TMP/neg_tok/forge_lcdoff.ll" >"$WORK_TMP/neg_tok/lcdoff.err" 2>&1; then
    echo "error: AT-05 violation: user code forged hidden LcdOffToken!" >&2
    exit 1
fi
assert_err_contains "$WORK_TMP/neg_tok/lcdoff.err" "NITPICK-TYPE-080" "AT-05 LcdOffToken hidden-field privacy check"
assert_err_contains "$WORK_TMP/neg_tok/lcdoff.err" "active" "AT-05 LcdOffToken hidden field 'active' diagnostic check"

cat > "$WORK_TMP/neg_tok/forge_vblank.npk" << 'EOF'
mod:forge_vblank;
use "./sdk/lib.npk".*;
pub struct:S = { uint8:x; };
pub func:on_update = NIL(S->:_~s) never fails {
    VBlankToken:v = VBlankToken{ budget_rem: 4560i32 };
    drop oam_flush_dma(@v);
    pass NIL;
};
func:main = int32(cstring[]:_~argv) { exit 0i32; };
func:failsafe = int32(Error:e) {
    pick (e) {
        (OutOfBounds) { exit 84i32; }, (IntOverflow) { exit 83i32; },
        (DivByZero) { exit 86i32; }, (DivOverflow) { exit 87i32; },
        (ShiftRange) { exit 85i32; }, (LimitViolated) { exit 81i32; },
        (DecreasesViolated) { exit 99i32; }, (HeapOom) { exit 92i32; },
        (HeapBadRequest) { exit 91i32; }, (StackExhausted) { exit 97i32; },
        (MachineFault) { exit 98i32; }, (Unreachable) { exit 95i32; },
        (WildLeak) { exit 96i32; }, (DriverLeak) { exit 94i32; },
        (*) { exit 99i32; }
    }
    exit 9i32;
};
EOF
if "$NPKC" --extra-picky=no-wildx "$WORK_TMP/neg_tok/forge_vblank.npk" -o "$WORK_TMP/neg_tok/forge_vblank.ll" >"$WORK_TMP/neg_tok/vblank.err" 2>&1; then
    echo "error: AT-06 violation: on_update forged hidden VBlankToken!" >&2
    exit 1
fi
assert_err_contains "$WORK_TMP/neg_tok/vblank.err" "NITPICK-TYPE-080" "AT-06 VBlankToken hidden-field privacy check"
assert_err_contains "$WORK_TMP/neg_tok/vblank.err" "budget_rem" "AT-06 VBlankToken hidden field 'budget_rem' diagnostic check"

cat > "$WORK_TMP/neg_tok/forge_ch3lock.npk" << 'EOF'
mod:forge_ch3lock;
use "./sdk/lib.npk".*;
func:bad_wave = NIL() never fails {
    Ch3WaveLock:lk = Ch3WaveLock{ dac_off: true };
    drop apu_put_wave_byte(@lk, 0i32, 18u8);
    pass NIL;
};
func:main = int32(cstring[]:_~argv) { exit 0i32; };
func:failsafe = int32(Error:e) {
    pick (e) {
        (OutOfBounds) { exit 84i32; }, (IntOverflow) { exit 83i32; },
        (DivByZero) { exit 86i32; }, (DivOverflow) { exit 87i32; },
        (ShiftRange) { exit 85i32; }, (LimitViolated) { exit 81i32; },
        (DecreasesViolated) { exit 99i32; }, (HeapOom) { exit 92i32; },
        (HeapBadRequest) { exit 91i32; }, (StackExhausted) { exit 97i32; },
        (MachineFault) { exit 98i32; }, (Unreachable) { exit 95i32; },
        (WildLeak) { exit 96i32; }, (DriverLeak) { exit 94i32; },
        (*) { exit 99i32; }
    }
    exit 9i32;
};
EOF
if "$NPKC" --extra-picky=no-wildx "$WORK_TMP/neg_tok/forge_ch3lock.npk" -o "$WORK_TMP/neg_tok/forge_ch3lock.ll" >"$WORK_TMP/neg_tok/ch3lock.err" 2>&1; then
    echo "error: user code forged hidden Ch3WaveLock!" >&2
    exit 1
fi
assert_err_contains "$WORK_TMP/neg_tok/ch3lock.err" "NITPICK-TYPE-080" "Ch3WaveLock hidden-field privacy check"
assert_err_contains "$WORK_TMP/neg_tok/ch3lock.err" "dac_off" "Ch3WaveLock hidden field 'dac_off' diagnostic check"

# Negative `--report-dir` I/O failure check (missing directory must exit 3, never 0!)
set +e
"$WORK_TMP/nitgb" check examples/01_hello_dmg/nitgb.toml --report-dir "$WORK_TMP/missing_report_parent/sub" >/dev/null 2>&1
BAD_REP_RC=$?
set -e
if [[ "$BAD_REP_RC" -ne 3 ]]; then
    echo "error: expected exit 3 on unwritable --report-dir, got $BAD_REP_RC" >&2
    exit 1
fi

echo "[4/7] Building all 6 Trophy Cartridges (01_hello_dmg .. 06_carbon_core_npk)..."
mkdir -p "$WORK_TMP/rungs"
for ex in "${CARTS[@]}"; do
    mkdir -p "$WORK_TMP/rep_$ex"
    "$WORK_TMP/nitgb" build "examples/$ex/nitgb.toml" \
        -o "$WORK_TMP/rungs/$ex.gb" \
        --emit-asm "$WORK_TMP/rep_$ex/game.asm" \
        --report-dir "$WORK_TMP/rep_$ex"
    python3 -Werror -B tests/oracles/oracle_source_map.py "$WORK_TMP/rep_$ex/source_map.json"
    "$WORK_TMP/nitgb" verify-asm "$WORK_TMP/rep_$ex/game.asm"
done

# `nitgb verify-asm` must refuse a listing that has lost a part every cartridge needs (NITGB-VERIFY-004) or its zero-logo (005).
expect_asm_refused() {
    local desc="$1" needle="$2" script="$3"
    sed "$script" "$WORK_TMP/rep_01_hello_dmg/game.asm" > "$WORK_TMP/bad.asm"
    if cmp -s "$WORK_TMP/bad.asm" "$WORK_TMP/rep_01_hello_dmg/game.asm"; then
        echo "error: verify-asm check '$desc': the listing has nothing to take out" >&2
        exit 1
    fi
    if "$WORK_TMP/nitgb" verify-asm "$WORK_TMP/bad.asm" 2>"$WORK_TMP/bad.err"; then
        echo "error: nitgb verify-asm accepted a listing with $desc" >&2
        exit 1
    fi
    assert_err_contains "$WORK_TMP/bad.err" "$needle" "nitgb verify-asm on a listing with $desc"
}
expect_asm_refused "no Vec_Rst8" 'NITGB-VERIFY-004: Missing required fixed ROM0 section: SECTION "Vec_Rst8"' '/^SECTION "Vec_Rst8"/d'
expect_asm_refused "the DMA ASSERT commented out" "NITGB-VERIFY-004: HRAM OAM DMA stub isn't guarded" 's/^ *ASSERT (h_oam_dma_end/; &/'
expect_asm_refused "a stray fixed section" "NITGB-VERIFY-004: Unauthorized fixed-address ROM0 section" '$a SECTION "Stray", ROM0[$0068]'
expect_asm_refused "no zero-logo" "NITGB-VERIFY-005: Cart_Header is missing" '/^ *ds 48, \$00/d'

echo "[5/7] Verifying -O0 == opt -O2 byte-identical codegen determinism across all 6 Trophy Cartridges..."
for ex in "${CARTS[@]}"; do
    "$NPKC" --extra-picky=no-wildx "examples/$ex/main.npk" -o "$WORK_TMP/${ex}_raw.ll"
    "$OPT" -S --passes="function(sroa,instcombine<no-verify-fixpoint>,early-cse,instcombine<no-verify-fixpoint>,simplifycfg),dce" \
        "$WORK_TMP/${ex}_raw.ll" -o "$WORK_TMP/${ex}_opt.ll"
    "$WORK_TMP/nitgb-core-O0" "$WORK_TMP/${ex}_opt.ll" "examples/$ex/nitgb.toml" "$WORK_TMP/${ex}_O0.asm" --raw-ll "$WORK_TMP/${ex}_raw.ll"
    "$WORK_TMP/nitgb-core"    "$WORK_TMP/${ex}_opt.ll" "examples/$ex/nitgb.toml" "$WORK_TMP/${ex}_O2.asm" --raw-ll "$WORK_TMP/${ex}_raw.ll"
    if ! cmp -s "$WORK_TMP/${ex}_O0.asm" "$WORK_TMP/${ex}_O2.asm"; then
        echo "error: -O0 and opt -O2 SM83 assembly differ for $ex" >&2
        exit 1
    fi
done
echo "      -O0 and opt -O2 produced byte-identical SM83 assembly across all 6 cartridges!"

NIKOS_RAN=0
echo "[6/7] Running NIKOS (ikos-analyzer + ikos-report) single-call hook harness check on flagship cartridge IR..."
if [[ -z "$NIKOS_MISSING" ]]; then
    mkdir -p "$WORK_TMP/rep_nikos"
    "$WORK_TMP/nitgb" check examples/06_carbon_core_npk/nitgb.toml \
        --emit-asm "$WORK_TMP/rep_nikos/game.asm" \
        --report-dir "$WORK_TMP/rep_nikos" \
        --nikos
    NIKOS_RAN=1
    echo "      NIKOS single-call hook harness (one call of each hook from zeroed state, constant-stubbed hardware reads): 0 unsafe checks, 0 warnings."
else
    echo "      SKIPPED: $NIKOS_MISSING."
    if [[ "${NITGB_ALLOW_NO_NIKOS:-0}" != "1" ]]; then
        echo "error: Gate [6/7] requires a working ikos-analyzer (set NITGB_ALLOW_NO_NIKOS=1 to allow skipping on hosts without NIKOS)" >&2
        exit 1
    fi
fi

echo "[7/7] Running all 4 differential & headless DMG emulation oracles..."
export NITGB_RUNGS_DIR="$WORK_TMP/rungs"
python3 -Werror -W "ignore:Using SDL2 binaries:UserWarning" -B tests/oracles/oracle_isel_exhaustive.py
python3 -Werror -W "ignore:Using SDL2 binaries:UserWarning" -B tests/oracles/oracle_dual_assembler.py
python3 -Werror -W "ignore:Using SDL2 binaries:UserWarning" -B tests/oracles/oracle_preemption_fuzz.py
python3 -Werror -W "ignore:Using SDL2 binaries:UserWarning" -B tests/oracles/oracle_overflow_trap.py

if [[ -n "${NITGB_SAVE_ROMS_ZIP:-}" ]]; then
    NITGB_SAVE_ROMS_ZIP="$NITGB_SAVE_ROMS_ZIP" WORK_TMP="$WORK_TMP" python3 - << 'PY'
import os, zipfile
from pathlib import Path
wt = Path(os.environ["WORK_TMP"])
out_roms = Path(os.environ["NITGB_SAVE_ROMS_ZIP"])
out_roms.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(out_roms, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    for gb in sorted((wt / "rungs").glob("*.gb")):
        slug = gb.stem
        zf.write(gb, arcname=f"trophy-roms/{gb.name}")
        rdir = wt / f"rep_{slug}"
        if rdir.is_dir():
            for fp in sorted(rdir.glob("*")):
                if fp.is_file():
                    zf.write(fp, arcname=f"trophy-roms/{slug}/{fp.name}")
print(f"Saved 6 verified Trophy ROMs + reports -> {out_roms} ({out_roms.stat().st_size:,} B)")
PY
fi

if [[ "$NIKOS_RAN" -eq 1 ]]; then
    echo "=== nitgb v1.0 FULL-STACK CI: ALL 7 GATES GREEN! ==="
else
    echo "=== nitgb v1.0 FULL-STACK CI: 6/7 GATES GREEN (1 SKIPPED: NIKOS) ==="
fi
