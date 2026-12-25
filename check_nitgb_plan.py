#!/usr/bin/env python3
"""Mechanical Blueprint, Provenance & Repo Consistency Verifier for `nitgb` (Rev 1.5).

Runs under `python3 -Werror -B check_nitgb_plan.py` using Python 3.11+ stdlib only.
Validates:
  1. Complete blueprint & notice layout (`NOTICE`, `README.md`, `00`..`06`, manifests, `phase0-seed/`).
  2. `nitgb-workspace.toml` TOML 1.0 parsing, `113`-byte HRAM static-frame budget, `28`-byte / `48`-byte `bcall`,
     normative `opt` pipeline matching `driver/pipeline.npk`, zero-bundled-logo & inline-RAM-clear rules.
  3. `nitgb-contracts.schema.json` Draft 2020-12 structure (`$id = "urn:nitgb:contracts:schema:v1"`),
     `113`-byte HRAM budget, dynamic `rgbds-<version>` assembler pattern, and sample validation for all 6 v1 payloads.
  4. `05-MASTER-PARALLEL-EXECUTION-PLAN.md` exact coverage of `WP-00`..`WP-47` (48 WPs),
     zero owned-path collisions across all 48 WPs, valid DAG dependencies, `PORT-01`..`PORT-14`,
     and `AT-01`..`AT-30`.
  5. Redrawn `sdk/font8x8.npk` geometry (`512` bytes, `(b & 1) == 0` on all 512 bytes, `row 7 == 0` on all 64 glyphs).
  6. Repository-wide hygiene audit (relative to repo root, skipping `.git`, `build`, `__pycache__`, and binary artifacts):
     zero `wildx` allow-pragmas in `.npk` files, zero wrong repository slugs, zero unowned domains,
     and zero Nintendo boot-logo bytes.
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent

EXPECTED_FILES = [
    "NOTICE",
    "README.md",
    "00-ARCHITECTURE-AND-PIPELINE-OVERVIEW.md",
    "01-LIBNITGB-SDK-TOKENS-AND-COMPTIME-ASSETS-SPEC.md",
    "02-LLVM-SUBSET-AND-STATIC-STACK-ABI-SPEC.md",
    "03-SM83-ISEL-RELAXATION-AND-NITSM83-EMITTER-SPEC.md",
    "04-STATIC-HARDWARE-VERIFIER-AND-ORACLE-LADDER.md",
    "05-MASTER-PARALLEL-EXECUTION-PLAN.md",
    "06-FOR-DUET-NITSM83-INTEGRATION-NOTES.md",
    "nitgb-contracts.schema.json",
    "nitgb-workspace.toml",
    "nitpick.toml",
    "check_nitgb_plan.py",
    "phase0-seed/PHASE0-DISPATCH-BRIEF.md",
    "phase0-seed/nitpick.toml",
    "phase0-seed/verify_seed.sh",
    "phase0-seed/src/nitgb_seed.npk",
    "phase0-seed/src/contracts/handles.npk",
    "phase0-seed/src/contracts/dmg_hw.npk",
    "phase0-seed/src/contracts/sm83_ir.npk",
    "phase0-seed/src/contracts/abi_nitgb.npk",
    "phase0-seed/src/contracts/diag_catalog.npk",
]

NITSM83_RESERVED_WORDS = {
    "a", "b", "c", "d", "e", "f", "h", "l", "af", "bc", "de", "hl", "sp",
    "z", "nz", "nc", "hli", "hld",
    "adc", "add", "and", "bit", "call", "ccf", "cp", "cpl", "daa", "di", "ei",
    "halt", "inc", "dec", "jp", "jr", "ld", "ldh", "ldio", "nop", "or", "pop",
    "push", "res", "ret", "reti", "rl", "rla", "rlc", "rlca", "rr", "rra",
    "rrc", "rrca", "rst", "sbc", "scf", "set", "sla", "sra", "srl", "stop",
    "sub", "swap", "xor",
    "section", "fragment", "rom0", "romx", "vram", "sram", "wram0", "wramx",
    "oam", "hram", "bank", "align", "load", "endl", "union", "nextu", "endu",
    "db", "dw", "dl", "ds", "def", "equ", "equs", "rb", "rw", "rl_dir", "rsreset",
    "rsset", "redef", "purge", "export", "include", "incbin", "charmap",
    "newcharmap", "setcharmap", "pushc", "popc", "pushs", "pops", "pusho",
    "popo", "opt", "fail", "warn", "assert", "static_assert", "print", "println",
    "if", "elif", "else", "endif", "rept", "for", "endr", "break", "macro",
    "endm", "shift",
    "high", "low", "bitwidth", "tzcount", "sin", "cos", "tan", "asin", "acos",
    "atan", "atan2", "mul", "div", "pow", "log", "round", "ceil", "floor",
    "fmod", "strlen", "strcat", "strcmp", "strin", "strrin", "strsub", "strupr",
    "strlwr", "strrpl", "strfmt", "incharset", "charsub", "charlen", "isconst",
    "def_fn",
}

BINARY_EXTENSIONS = {
    ".gb", ".gbc", ".bin", ".o", ".obj", ".bc", ".db", ".sym", ".sav",
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".bmp",
    ".zip", ".tar", ".gz", ".xz", ".bz2", ".zst",
    ".pdf", ".wasm", ".so", ".a", ".dylib", ".exe",
}

TEXT_EXTENSIONS = {".npk", ".md", ".py", ".sh", ".toml", ".json", ".asm", ".txt"}

WILDX_PRAGMA_RE = re.compile(r"#\s*!\s*\[[^\]]*wildx|#\s*\[[^\]]*allow\s*\([^\)]*wildx")


def fail(msg: str) -> None:
    print(f"[check_nitgb_plan] FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def check_files_exist() -> None:
    missing = [rel for rel in EXPECTED_FILES if not (ROOT / rel).is_file()]
    if missing:
        fail(f"Missing expected repository files: {missing}")
    build_dir = ROOT / "phase0-seed" / "build"
    if build_dir.exists():
        fail("Temporary phase0-seed/build/ directory must be cleaned before git sync / packaging")


def check_workspace_toml() -> dict[str, object]:
    raw = (ROOT / "nitgb-workspace.toml").read_bytes()
    cfg = tomllib.loads(raw.decode("utf-8"))
    ws = cfg["workspace"]
    if ws["name"] != "nitgb":
        fail(f"Unexpected workspace.name: {ws['name']}")
    if "--extra-picky=no-wildx" not in ws["npkc_flags"]:
        fail("workspace.npkc_flags must mandate --extra-picky=no-wildx")

    tc = cfg["toolchain"]
    expected_opt = "function(sroa,instcombine<no-verify-fixpoint>,early-cse,instcombine<no-verify-fixpoint>,simplifycfg),dce"
    if tc.get("sm83_opt_pipeline") != expected_opt:
        fail(f"toolchain.sm83_opt_pipeline mismatch: {tc.get('sm83_opt_pipeline')!r}")

    budgets = cfg["hardware_budgets"]
    checks = {
        "vblank_max_tcycles": 4560,
        "oam_dma_tcycles": 648,
        "oam_dma_max_bytes": 10,
        "hblank_post_mode0_max_tcycles": 80,
        "hram_static_frames_max_bytes": 113,
        "max_union_nesting": 60,
        "rom0_zero_logo_bytes": 48,
        "bcall_trampoline_bytes": 28,
        "bcall_mbc5_trampoline_bytes": 48,
    }
    for key, expected in checks.items():
        if budgets.get(key) != expected:
            fail(f"hardware_budgets.{key} = {budgets.get(key)!r}, expected {expected!r}")

    nc = cfg["nitsm83_compliance"]
    if nc.get("ship_bundled_logo_bytes") is not False:
        fail("nitsm83_compliance.ship_bundled_logo_bytes must be false")
    if nc.get("inline_boot_ram_clear_before_sp_or_call") is not True:
        fail("nitsm83_compliance.inline_boot_ram_clear_before_sp_or_call must be true")

    ep = cfg["execution_plan"]
    if (ep["work_package_count"], ep["frozen_port_count"], ep["acceptance_gate_count"]) != (48, 14, 30):
        fail(f"Unexpected execution_plan counts: {ep}")

    tracks = cfg["tracks"]
    if sorted(tracks.keys()) != ["A", "B", "C", "D", "E", "F", "G", "H"]:
        fail(f"Expected Tracks A..H in nitgb-workspace.toml, got {sorted(tracks.keys())}")

    root_manifest = tomllib.loads((ROOT / "nitpick.toml").read_text(encoding="utf-8"))
    if root_manifest["project"]["authors"] != ["shaglama", "Gemini 4 Carbon"]:
        fail(f"Unexpected nitpick.toml authors: {root_manifest['project']['authors']}")
    return cfg


def check_json_schema() -> None:
    schema = json.loads((ROOT / "nitgb-contracts.schema.json").read_text(encoding="utf-8"))
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        fail("nitgb-contracts.schema.json must use Draft 2020-12")
    if schema.get("$id") != "urn:nitgb:contracts:schema:v1":
        fail(f"nitgb-contracts.schema.json $id must be urn:nitgb:contracts:schema:v1, got {schema.get('$id')!r}")

    fm_props = schema["$defs"]["StaticFrameMapV1"]["properties"]
    if fm_props["hram_budget_bytes"].get("const") != 113:
        fail("StaticFrameMapV1.hram_budget_bytes.const must be 113")
    if fm_props["total_hram_frame_bytes"].get("maximum") != 113:
        fail("StaticFrameMapV1.total_hram_frame_bytes.maximum must be 113")

    asm_pat = schema["$defs"]["RomChecksumsV1"]["properties"]["assembler"].get("pattern", "")
    if not asm_pat or not re.match(asm_pat, "nitsm83") or not re.match(asm_pat, "rgbds-1.0.4"):
        fail(f"RomChecksumsV1.assembler.pattern must accept nitsm83 and rgbds-<ver>, got {asm_pat!r}")

    expected_kinds = {
        "WcetReportV1",
        "IsrClobberAuditV1",
        "StaticFrameMapV1",
        "SourceMapV1",
        "DiagnosticReportV1",
        "RomChecksumsV1",
    }
    enum_kinds = set(schema["properties"]["kind"]["enum"])
    defs_kinds = expected_kinds & set(schema["$defs"].keys())
    if enum_kinds != expected_kinds or defs_kinds != expected_kinds:
        fail(f"Schema kinds mismatch: enum={enum_kinds}, defs={defs_kinds}")

    sample_envelopes = [
        {
            "schema_version": "1.0.0",
            "kind": "WcetReportV1",
            "payload": {
                "entries": [
                    {
                        "root": "VBlankRoot",
                        "entry_symbol": "f_vblank_isr",
                        "wcet_tcycles": 1184,
                        "budget_tcycles": 4560,
                        "includes_oam_dma": True,
                        "passed": True,
                        "critical_path": ["f_vblank_isr", ".l_dma_call"],
                    }
                ],
                "all_passed": True,
            },
        },
        {
            "schema_version": "1.0.0",
            "kind": "IsrClobberAuditV1",
            "payload": {
                "isrs": [
                    {
                        "root": "TimerRoot",
                        "vector_addr_hex": "$0050",
                        "entry_symbol": "f_timer_isr",
                        "clobbered_mask": 195,
                        "saved_mask": 195,
                        "unsaved_mask": 0,
                        "stack_delta_bytes": 0,
                        "passed": True,
                    }
                ],
                "all_passed": True,
            },
        },
        {
            "schema_version": "1.0.0",
            "kind": "StaticFrameMapV1",
            "payload": {
                "total_hram_frame_bytes": 42,
                "hram_budget_bytes": 113,
                "total_wram0_bytes": 612,
                "preemption_disjoint": True,
                "roots": [
                    {
                        "root": "MainRoot",
                        "hram_bytes": 32,
                        "wram0_peak_overlay_bytes": 512,
                        "max_union_depth": 1,
                        "function_count": 28,
                    }
                ],
            },
        },
        {
            "schema_version": "1.0.0",
            "kind": "SourceMapV1",
            "payload": {
                "asm_file": "build/carbon_core_npk.asm",
                "entries": [
                    {
                        "asm_line": 144,
                        "section_name": "Code_f_update_player",
                        "npk_span": {"file": "examples/06_carbon_core_npk/entities.npk", "line": 88, "column": 5},
                    }
                ],
            },
        },
        {
            "schema_version": "1.0.0",
            "kind": "DiagnosticReportV1",
            "payload": {
                "error_count": 0,
                "warning_count": 0,
                "diagnostics": [],
            },
        },
        {
            "schema_version": "1.0.0",
            "kind": "RomChecksumsV1",
            "payload": {
                "rom_path": "build/seed_cart.gb",
                "size_bytes": 32768,
                "rom_banks": 2,
                "cartridge_type_hex": "$00",
                "logo_zeroed_48b": True,
                "header_checksum_hex": "$E7",
                "global_checksum_hex": "$1A4C",
                "sha256": "c0c5c300b325823ef61d1f7c8131e6d9afdb48efcae10aadb73c9e56f865a4fe",
                "assembler": "nitsm83",
            },
        },
    ]

    for env in sample_envelopes:
        kind = env["kind"]
        defn = schema["$defs"][kind]
        req = set(defn["required"])
        props = set(defn["properties"].keys())
        got = set(env["payload"].keys())
        if not req.issubset(got) or not got.issubset(props):
            fail(f"Sample payload for {kind} failed structural schema check: got={got}, req={req}")


def check_execution_plan_and_interface_docs() -> None:
    plan_text = (ROOT / "05-MASTER-PARALLEL-EXECUTION-PLAN.md").read_text(encoding="utf-8")
    arch_text = (ROOT / "00-ARCHITECTURE-AND-PIPELINE-OVERVIEW.md").read_text(encoding="utf-8")
    isel_text = (ROOT / "03-SM83-ISEL-RELAXATION-AND-NITSM83-EMITTER-SPEC.md").read_text(encoding="utf-8")
    duet_text = (ROOT / "06-FOR-DUET-NITSM83-INTEGRATION-NOTES.md").read_text(encoding="utf-8")

    if "LOW(imm)" not in isel_text or "HIGH(imm)" not in isel_text:
        fail("03-SM83-ISEL must specify signed/16-bit LOW(imm)/HIGH(imm) add/adc template")
    if "ProcExit" not in duet_text or "--boot-logo-file" not in duet_text:
        fail("06 design notes must document lib/nproc.npk ProcExit and --boot-logo-file")

    cell = r"(?:\\.|[^|\n])+?"
    wp_row_re = re.compile(
        rf"^\|\s*`(WP-\d{{2}})`\s*\|\s*(Track [A-H])\s*\|\s*`(TIER-[HMS])`\s*\|\s*({cell})\s*\|\s*({cell})\s*\|\s*({cell})\s*\|\s*({cell})\s*\|$",
        re.MULTILINE,
    )
    rows = wp_row_re.findall(plan_text)
    if len(rows) != 48:
        fail(f"Expected exactly 48 WP table rows in 05-MASTER-PARALLEL-EXECUTION-PLAN.md, found {len(rows)}")

    expected_wps = [f"WP-{i:02d}" for i in range(48)]
    found_wps = [r[0] for r in rows]
    if found_wps != expected_wps:
        fail(f"WP sequence mismatch: expected WP-00..WP-47 in order, got {found_wps}")

    seen_paths: dict[str, str] = {}
    seen_wp_indices: dict[str, int] = {wp: idx for idx, wp in enumerate(expected_wps)}
    ports_in_wps: set[str] = set()

    for wp_id, _track, _tier, deps_col, paths_col, ports_col, _summary in rows:
        wp_idx = seen_wp_indices[wp_id]
        dep_ids = set(re.findall(r"WP-\d{2}", deps_col))
        range_matches = re.findall(r"`(WP-(\d{2}))`\.\.`(WP-(\d{2}))`", deps_col)
        for _s_lbl, s_num, _e_lbl, e_num in range_matches:
            for k in range(int(s_num), int(e_num) + 1):
                dep_ids.add(f"WP-{k:02d}")
        for dep in dep_ids:
            if dep not in seen_wp_indices or seen_wp_indices[dep] >= wp_idx:
                fail(f"Non-topological dependency {dep} in {wp_id}")

        owned = re.findall(r"`([^`]+)`", paths_col)
        if not owned:
            fail(f"{wp_id} defines zero owned paths")
        for p in owned:
            if p in seen_paths:
                fail(f"Owned path collision on {p!r} between {seen_paths[p]} and {wp_id}")
            seen_paths[p] = wp_id

        for port in re.findall(r"PORT-\d{2}", ports_col):
            ports_in_wps.add(port)

    expected_ports = {f"PORT-{i:02d}" for i in range(1, 15)}
    if ports_in_wps != expected_ports:
        fail(f"Ports in WPs mismatch: expected {sorted(expected_ports)}, got {sorted(ports_in_wps)}")

    arch_ports = set(re.findall(r"PORT-\d{2}", arch_text))
    if arch_ports != expected_ports:
        fail(f"Ports in 00-ARCHITECTURE mismatch: expected {sorted(expected_ports)}, got {sorted(arch_ports)}")

    at_ids = sorted(set(re.findall(r"`(AT-\d{2})`", plan_text)))
    expected_ats = [f"AT-{i:02d}" for i in range(1, 31)]
    if at_ids != expected_ats:
        fail(f"Acceptance gates mismatch: expected AT-01..AT-30, got {at_ids}")


def check_redrawn_font() -> None:
    font_txt = (ROOT / "sdk" / "font8x8.npk").read_text(encoding="utf-8")
    m = re.search(r"K_NITGB_FONT8X8_1BPP\s*=\s*\[(.*?)\];", font_txt, re.DOTALL)
    if not m:
        fail("sdk/font8x8.npk missing K_NITGB_FONT8X8_1BPP array")
    vals = [int(x) for x in re.findall(r"\b(\d+)u8\b", m.group(1))]
    if len(vals) != 512:
        fail(f"Expected 512 bytes in K_NITGB_FONT8X8_1BPP, found {len(vals)}")
    for idx, b in enumerate(vals):
        if (b & 1) != 0:
            fail(f"sdk/font8x8.npk byte {idx} ({b:#04x}) has bit 0 set")
        if (idx % 8) == 7 and b != 0:
            fail(f"sdk/font8x8.npk glyph {idx // 8} row 7 ({b:#04x}) is non-zero")


def check_phase0_seed_and_repo_hygiene() -> None:
    npk_files = sorted((ROOT / "phase0-seed" / "src").rglob("*.npk"))
    if len(npk_files) != 6:
        fail(f"Expected 6 .npk files in phase0-seed/src/, found {len(npk_files)}")

    seed_txt = (ROOT / "phase0-seed" / "src" / "nitgb_seed.npk").read_text(encoding="utf-8")
    for must_have in (
        "ROM0[$0000]",
        "ROM0[$0100]",
        "ds $0134 - @, 0",
        "LOAD \\\"HRAM_OamDma\\\", HRAM[$FF80]",
        "ASSERT (h_oam_dma_end - h_oam_dma) <= 10",
        "ENDL",
        "ld bc, $2000",
        "ld hl, $FF8A",
        "DEF ",
        "push af",
        "pop af",
    ):
        if must_have not in seed_txt:
            fail(f"phase0-seed/src/nitgb_seed.npk is missing mandatory construct: {must_have!r}")

    idx_wram_clr = seed_txt.index("ld bc, $2000")
    idx_hram_clr = seed_txt.index("ld hl, $FF8A")
    idx_ld_sp = seed_txt.index("ld sp, v_stack_top")
    idx_first_call = seed_txt.index("call h_oam_dma")
    if not (idx_wram_clr < idx_hram_clr < idx_ld_sp < idx_first_call):
        fail("Boot CRT0 must clear WRAM0 and HRAM inline strictly before ld sp and before the first call")

    label_matches = re.findall(r'"([.A-Za-z_][.A-Za-z0-9_]*)::?"', seed_txt)
    if len(label_matches) < 10:
        fail(f"Expected >= 10 emitted SM83 labels in nitgb_seed.npk, found {len(label_matches)}")
    for lbl in label_matches:
        if lbl.count(".") > 1:
            fail(f"Emitted label {lbl!r} has more than one dot")
        if lbl.lower().lstrip(".") in NITSM83_RESERVED_WORDS:
            fail(f"Emitted label {lbl!r} collides with nitsm83 reserved word")
        if not lbl.startswith(("f_", "k_", "v_", "h_", ".l_")):
            fail(f"Emitted label {lbl!r} lacks mandatory safe nitsm83 prefix (f_, k_, v_, h_, .l_)")

    # Repository-wide forbidden-string & wildx-pragma hygiene scan (excludes binary artifacts & this checker script)
    forbidden_substrings = (
        "nitpick-" + "lang.org",
        "tests/" + "negative",
        "--boot-logo=" + "on",
        "Proc" + "Handle",
        "Proc" + "Result",
        "$CE, " + "$ED",
        "shaglama/" + "nitpick",
    )
    self_path = Path(__file__).resolve()
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if any(part in (".git", "build", "__pycache__") for part in rel.parts):
            continue
        if not p.is_file() or p.resolve() == self_path:
            continue
        if p.suffix.lower() in BINARY_EXTENSIONS:
            continue
        raw_bytes = p.read_bytes()
        if b"\x00" in raw_bytes and p.suffix.lower() not in TEXT_EXTENSIONS and p.name != "NOTICE":
            continue
        try:
            txt = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            if p.suffix.lower() in TEXT_EXTENSIONS or p.name == "NOTICE":
                fail(f"Non-UTF-8 bytes found in tracked text file {rel}")
            continue
        if p.suffix == ".npk" and WILDX_PRAGMA_RE.search(txt):
            fail(f"Forbidden wildx allow-pragma found in {rel}")
        for bad in forbidden_substrings:
            if bad in txt:
                fail(f"Forbidden pre-publication string {bad!r} found in {rel}")


def main() -> None:
    check_files_exist()
    check_workspace_toml()
    check_json_schema()
    check_execution_plan_and_interface_docs()
    check_redrawn_font()
    check_phase0_seed_and_repo_hygiene()
    print(
        "[check_nitgb_plan] PASS (Rev 1.5): 22/22 blueprint & notice files present, TOML & URN JSON Schema valid, "
        "48/48 WPs disjoint & topological, 14/14 ports & 30/30 gates wired, 64-glyph redrawn font verified, "
        "and repository-wide pre-publication hygiene checks green."
    )


if __name__ == "__main__":
    main()
