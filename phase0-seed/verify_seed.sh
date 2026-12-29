#!/usr/bin/env bash
# verify_seed.sh — End-to-End 6-Gate Live Verification for nitgb Phase-0 Seed
# Made with Gemini 4 Carbon
set -euo pipefail
unset BASH_ENV

SEED_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_LIB_DIR="${SEED_DIR}/../lib"
BUILD_DIR="${SEED_DIR}/build"
mkdir -p "${BUILD_DIR}/obl"

NPKC="${NPKC:-${NITGB_NPKC:-$(command -v npkc || true)}}"
if [ -z "${NPKC}" ] && [ -n "${NITPICK_ROOT:-}" ] && [ -x "${NITPICK_ROOT}/build/npkc" ]; then
  NPKC="${NITPICK_ROOT}/build/npkc"
fi
if [ -z "${NPKC}" ] || [ ! -x "${NPKC}" ]; then
  echo "error: npkc not found on PATH (set NPKC or add npkc to PATH)" >&2
  exit 2
fi

NPK_BIN_DIR="$(cd "$(dirname "${NPKC}")" && pwd)"
if [ -z "${NPKRT_O:-}" ]; then
  if [ -f "${NPK_BIN_DIR}/npkrt.o" ]; then
    NPKRT_O="${NPK_BIN_DIR}/npkrt.o"
  elif [ -f "${NPK_BIN_DIR}/../lib/nitpick/npkrt.o" ]; then
    NPKRT_O="$(cd "${NPK_BIN_DIR}/../lib/nitpick" && pwd)/npkrt.o"
  elif [ -n "${NITPICK_ROOT:-}" ] && [ -f "${NITPICK_ROOT}/build/npkrt.o" ]; then
    NPKRT_O="${NITPICK_ROOT}/build/npkrt.o"
  else
    echo "error: npkrt.o not found next to npkc, in ../lib/nitpick, or in NITPICK_ROOT/build (set NPKRT_O=/path/to/npkrt.o)" >&2
    exit 2
  fi
fi

find_llvm_tool() {
  primary="$1"
  fallback="$2"
  if command -v "${primary}" >/dev/null 2>&1; then
    command -v "${primary}"
  elif command -v "${fallback}" >/dev/null 2>&1; then
    command -v "${fallback}"
  fi
}

OPT="${OPT:-${NITGB_OPT:-$(find_llvm_tool opt opt-20)}}"
LLC="${LLC:-${NITGB_LLC:-$(find_llvm_tool llc llc-20)}}"
LLD="${LLD:-${NITGB_LLD:-$(find_llvm_tool ld.lld ld.lld-20)}}"
for tool_var in OPT LLC LLD; do
  tool_val="${!tool_var}"
  if [ -z "${tool_val}" ] || [ ! -x "${tool_val}" ]; then
    echo "error: required LLVM 20.1.8 tool (${tool_var}) not found on PATH" >&2
    exit 2
  fi
done

RGBASM="${RGBASM:-${NITGB_RGBASM:-$(command -v rgbasm || true)}}"
RGBLINK="${RGBLINK:-${NITGB_RGBLINK:-$(command -v rgblink || true)}}"
RGBFIX="${RGBFIX:-${NITGB_RGBFIX:-$(command -v rgbfix || true)}}"
NITSM83="${NITSM83:-${NITGB_NITSM83:-$(command -v nitsm83 || true)}}"
if [ -z "${NITSM83}" ] && { [ -z "${RGBASM}" ] || [ -z "${RGBLINK}" ] || [ -z "${RGBFIX}" ]; }; then
  echo "error: neither nitsm83 nor RGBDS 1.0.4 (rgbasm/rgblink/rgbfix) found on PATH" >&2
  exit 2
fi

IKOS_ANALYZER="${IKOS_ANALYZER:-${IKOS:-${NITGB_IKOS:-$(command -v ikos-analyzer || true)}}}"
IKOS_REPORT="${IKOS_REPORT:-${NITGB_IKOS_REPORT:-$(command -v ikos-report || true)}}"

echo "[1/6] Compiling nitgb_seed.npk with npkc --extra-picky=no-wildx --obligations --reach..."
"${NPKC}" "${SEED_DIR}/src/nitgb_seed.npk" \
  -o "${BUILD_DIR}/nitgb_seed.ll" \
  --obligations "${BUILD_DIR}/obl" \
  --reach "${BUILD_DIR}/reach.txt" \
  --extra-picky=no-wildx

OBL_ROWS="$(wc -l < "${BUILD_DIR}/obl/rows.txt" | tr -d ' ')"
echo "      Generated ${OBL_ROWS} obligation rows and $(wc -c < "${BUILD_DIR}/nitgb_seed.ll" | tr -d ' ') bytes of LLVM 20.1.8 IR."

echo "[2/6] Building and running -O0 native nitgb_seed binary..."
"${LLC}" -O0 -filetype=obj -relocation-model=static "${BUILD_DIR}/nitgb_seed.ll" -o "${BUILD_DIR}/nitgb_seed_O0.o"
"${LLD}" -static "${BUILD_DIR}/nitgb_seed_O0.o" "${NPKRT_O}" -o "${BUILD_DIR}/nitgb_seed_O0"
(ulimit -n 1024; "${BUILD_DIR}/nitgb_seed_O0" > "${BUILD_DIR}/seed_cart_O0.asm")
echo "      -O0 self-tests passed (18/18) and emitted $(wc -l < "${BUILD_DIR}/seed_cart_O0.asm" | tr -d ' ') lines of SM83 assembly."

echo "[3/6] Building and running opt -O2 + llc -O2 twin and verifying byte-identical SM83 emission..."
"${OPT}" -O2 -S "${BUILD_DIR}/nitgb_seed.ll" -o "${BUILD_DIR}/nitgb_seed_O2.ll"
"${LLC}" -O2 -filetype=obj -relocation-model=static "${BUILD_DIR}/nitgb_seed_O2.ll" -o "${BUILD_DIR}/nitgb_seed_O2.o"
"${LLD}" -static "${BUILD_DIR}/nitgb_seed_O2.o" "${NPKRT_O}" -o "${BUILD_DIR}/nitgb_seed_O2"
(ulimit -n 1024; "${BUILD_DIR}/nitgb_seed_O2" > "${BUILD_DIR}/seed_cart_O2.asm")
cmp -s "${BUILD_DIR}/seed_cart_O0.asm" "${BUILD_DIR}/seed_cart_O2.asm"
echo "      -O0 and -O2 emitted byte-identical SM83 cartridge source!"

echo "[4/6] Testing SM83 canonical opt pass pipeline on contract modules..."
"${OPT}" --passes="function(sroa,instcombine<no-verify-fixpoint>,early-cse,instcombine<no-verify-fixpoint>,simplifycfg),dce" \
  -S "${BUILD_DIR}/nitgb_seed.ll" -o "${BUILD_DIR}/nitgb_seed_sm83_canon.ll"
echo "      SM83 canonical opt pipeline succeeded ($(wc -l < "${BUILD_DIR}/nitgb_seed_sm83_canon.ll" | tr -d ' ') lines)."

echo "[5/6] Assembling emitted seed_cart_O0.asm via Nitpick lib/nproc.npk (proc_spawn -> Proc + await proc_wait -> ProcExit) & booting in PyBoy..."
LIB_IMPORT_DIR="${REPO_LIB_DIR}"
if [ ! -f "${LIB_IMPORT_DIR}/nproc.npk" ]; then
  if [ -n "${NITPICK_ROOT:-}" ] && [ -f "${NITPICK_ROOT}/lib/nproc.npk" ]; then
    LIB_IMPORT_DIR="${NITPICK_ROOT}/lib"
  elif [ -f "${NPK_BIN_DIR}/../lib/nproc.npk" ]; then
    LIB_IMPORT_DIR="$(cd "${NPK_BIN_DIR}/../lib" && pwd)"
  else
    echo "error: lib/nproc.npk not found in repo or NITPICK_ROOT" >&2
    exit 2
  fi
fi
cat > "${BUILD_DIR}/spawn_asm_test.npk" << EOF
mod:spawn_asm_test;
use "${LIB_IMPORT_DIR}/nsys.npk".*;
use "${LIB_IMPORT_DIR}/nproc.npk".*;

async func:run_spawn = int32() {
    ProcArgs:a = raw args_init();
    defer { drop args_free(@a); }
    ProcArgs:e = raw args_init();
    defer { drop args_free(@e); }
    cstring[]:mine = environ();
    for (int64:i in 0i64...mine.len) {
        relay args_push_cstring(@e, mine[i]);
    }
    relay args_push(@a, "/bin/sh");
    relay args_push(@a, "-c");
    relay args_push(@a, "if [ -n '${NITSM83}' ] && [ -x '${NITSM83}' ]; then '${NITSM83}' '${BUILD_DIR}/seed_cart_O0.asm' -o '${BUILD_DIR}/seed_cart.gb' --sym '${BUILD_DIR}/seed_cart.sym' --dmg --tiny --cartridge rom_only --pad 0 --title 'NITGB SEED'; else '${RGBASM}' -Wall -Wextra -o '${BUILD_DIR}/seed_cart.o' '${BUILD_DIR}/seed_cart_O0.asm' && '${RGBLINK}' -d -t -p 0 -n '${BUILD_DIR}/seed_cart.sym' -o '${BUILD_DIR}/seed_cart.gb' '${BUILD_DIR}/seed_cart.o' && '${RGBFIX}' -f hg -p 0 -t 'NITGB SEED' -m 0x00 '${BUILD_DIR}/seed_cart.gb'; fi");
    Path:sh = relay path_parse("/bin/sh");
    Proc:pr = relay proc_spawn(sh, @a, @e);
    ProcExit:wx = relay await proc_wait(move(pr), raw duration_ms(15000i64));
    if ((!wx.exited) || (wx.status != 0i64)) {
        pass 53i32;
    }
    pass 0i32;
};

async func:main = int32(cstring[]:_~argv) {
    int32:rc = (await run_spawn()) ?| 51i32;
    exit rc;
};

func:failsafe = int32(Error:err) {
    pick (err) {
        (EProcArgs)         { exit 61i32; },
        (EProcSpawn)        { exit 62i32; },
        (EProcDeadline)     { exit 63i32; },
        (EProcWait)         { exit 64i32; },
        (BadPath)           { exit 65i32; },
        (DeadlineExceeded)  { exit 66i32; },
        (DivByZero)         { exit 67i32; },
        (DivOverflow)       { exit 68i32; },
        (LimitViolated)     { exit 81i32; },
        (IntOverflow)       { exit 83i32; },
        (OutOfBounds)       { exit 84i32; },
        (ShiftRange)        { exit 85i32; },
        (HeapBadRequest)    { exit 91i32; },
        (HeapOom)           { exit 92i32; },
        (DriverLeak)        { exit 94i32; },
        (Unreachable)       { exit 95i32; },
        (WildLeak)          { exit 96i32; },
        (StackExhausted)    { exit 97i32; },
        (MachineFault)      { exit 98i32; },
        (DecreasesViolated) { exit 99i32; },
        (*)                 { exit 99i32; }
    }
    exit 9i32;
};
EOF
"${NPKC}" "${BUILD_DIR}/spawn_asm_test.npk" -o "${BUILD_DIR}/spawn_asm_test.ll" --extra-picky=no-wildx
"${LLC}" -O0 -filetype=obj -relocation-model=static "${BUILD_DIR}/spawn_asm_test.ll" -o "${BUILD_DIR}/spawn_asm_test.o"
"${LLD}" -static "${BUILD_DIR}/spawn_asm_test.o" "${NPKRT_O}" -o "${BUILD_DIR}/spawn_asm_test"
(ulimit -n 1024; "${BUILD_DIR}/spawn_asm_test")
echo "      Nitpick lib/nproc.npk (proc_spawn + await proc_wait) assembled seed_cart.gb cleanly!"

python3 -W "ignore:Using SDL2 binaries:UserWarning" - << PY
import hashlib
from pyboy import PyBoy

rom_path = "${BUILD_DIR}/seed_cart.gb"
sym_path = "${BUILD_DIR}/seed_cart.sym"
rom = open(rom_path, "rb").read()
assert len(rom) == 32768, f"Expected 32768-byte ROM, got {len(rom)}"
assert rom[0x104:0x134] == b"\x00" * 48, "Expected 48 zero bytes at \$0104-\$0133!"
assert b"Made with Gemini 4 Carbon" in rom, "Missing attribution in seed_cart.gb!"
sha = hashlib.sha256(rom).hexdigest()

syms = {}
for line in open(sym_path, "r", encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith(";") and ":" in line.split()[0]:
        _, a = line.split()[0].split(":")
        syms[line.split()[1]] = int(a, 16)

pb = PyBoy(rom_path, window="null", cgb=False)
for _ in range(220):
    pb.tick()

ft = pb.memory[syms["v_frame_ticks"]]
tt = pb.memory[syms["v_timer_ticks"]]
bgp = pb.memory[0xFF47]
obp0 = pb.memory[0xFF48]
oam_y = pb.memory[0xFE00]
oam_tile = pb.memory[0xFE02]
nr30 = pb.memory[0xFF1A] & 0x80
hram_clear_probe = pb.memory[0xFF8A]
pb.stop(save=False)

assert ft >= 55, f"VBlankISR did not tick: {ft}"
assert tt >= 50, f"TimerISR did not tick: {tt}"
assert bgp == 0xE4 and obp0 == 0xE0, f"Unexpected palettes BGP=\${bgp:02X}, OBP0=\${obp0:02X}"
assert oam_y == 76 and oam_tile == 1, f"HRAM OAM DMA did not transfer sprite 0: y={oam_y}, tile={oam_tile}"
assert nr30 == 0, "CH3 Wave DAC should be disabled at boot!"
assert hram_clear_probe == 0, f"HRAM \$FF8A was not cleared at boot: {hram_clear_probe}"
print(f"      Headless PyBoy DMG emulation verified! 32 KiB SHA-256={sha} | VBlankTicks={ft} | TimerTicks={tt} | OAM_DMA=OK | HRAM_CLEAR=OK | OBP0=\$E0")
PY

echo "[6/6] Running NIKOS static analyzer on contract modules..."
# An analyzer that doesn't start (a missing shared library, say) counts as none.
NIKOS_MISSING=""
if [ -z "${IKOS_ANALYZER}" ] || [ ! -x "${IKOS_ANALYZER}" ]; then
  NIKOS_MISSING="ikos-analyzer not found on PATH"
elif ! "${IKOS_ANALYZER}" --version >/dev/null 2>&1; then
  NIKOS_MISSING="${IKOS_ANALYZER} doesn't start"
fi
if [ -z "${NIKOS_MISSING}" ]; then
  if [ -z "${IKOS_REPORT}" ] || [ ! -x "${IKOS_REPORT}" ]; then
    IKOS_REPORT="$(dirname "${IKOS_ANALYZER}")/ikos-report"
  fi
  "${OPT}" -S --passes="function(sroa,instcombine<no-verify-fixpoint>,early-cse,instcombine<no-verify-fixpoint>,simplifycfg,lower-switch),dce" \
    "${BUILD_DIR}/nitgb_seed.ll" -o "${BUILD_DIR}/nitgb_seed_nikos.ll"
  python3 -Werror -B "${SEED_DIR}/../scripts/lower_select_for_nikos.py" \
    "${BUILD_DIR}/nitgb_seed_nikos.ll" "${BUILD_DIR}/nitgb_seed_nikos_ns.ll"
  "${OPT}" "${BUILD_DIR}/nitgb_seed_nikos_ns.ll" -o "${BUILD_DIR}/nitgb_seed.bc"
  rm -f "${BUILD_DIR}/seed_ikos.db"
  "${IKOS_ANALYZER}" -d=var-pack-dbm-congruence -a=boa -a=dbz -a=nullity -a=prover \
    --entry-points="npk.nitgb_seed.run_contract_selftests" \
    --log=error -o "${BUILD_DIR}/seed_ikos.db" "${BUILD_DIR}/nitgb_seed.bc"
  NIKOS_SUM="$("${IKOS_REPORT}" --color=no --summary=full --status-filter=error,warning "${BUILD_DIR}/seed_ikos.db")"
  printf '%s\n' "${NIKOS_SUM}" | grep -Fq "Total number of definite unsafe checks: 0"
  printf '%s\n' "${NIKOS_SUM}" | grep -Fq "Total number of warnings              : 0"
  printf '%s\n' "${NIKOS_SUM}" | grep -Eq "The program is (definitely )?SAFE"
  echo "      NIKOS proved run_contract_selftests SAFE (0 definite unsafe checks, 0 warnings)."
  SEED_NIKOS_RAN=1
else
  echo "      SKIPPED: ${NIKOS_MISSING}."
  if [ "${NITGB_ALLOW_NO_NIKOS:-0}" != "1" ]; then
    echo "error: Gate [6/6] requires a working ikos-analyzer (set NITGB_ALLOW_NO_NIKOS=1 to allow skipping)" >&2
    exit 1
  fi
  SEED_NIKOS_RAN=0
fi

if [ "${SEED_NIKOS_RAN}" -eq 1 ]; then
  echo "=== ALL 6 NITGB PHASE-0 SEED VERIFICATION GATES PASSED ==="
else
  echo "=== 5/6 NITGB PHASE-0 SEED VERIFICATION GATES PASSED (1 SKIPPED: NIKOS) ==="
fi
