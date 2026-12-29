#!/usr/bin/env python3
"""Expand LLVM `select` instructions into branches so NIKOS/IKOS can analyze the IR.

IKOS (NIKOS v2.5.2) rejects `select`. This rewrite is semantics-preserving and is
used only on the bitcode that `ikos-analyzer` reads.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SELECT_HEAD_RE = re.compile(
    r"^(?P<indent>\s*)(?P<dst>%[\w.]+)\s*=\s*select\s+i1\s+(?P<rest>.+)$"
)
LABEL_RE = re.compile(r"^(?P<label>[\w.]+):(?:\s*;.*)?$")
PHI_PRED_RE = re.compile(r"\[\s*(?P<val>.+?),\s*%(?P<pred>[\w.]+)\s*\]")


def split_top_commas(text: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch in "{[<(":
            depth += 1
        elif ch in "}]>)":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    if buf:
        parts.append("".join(buf).strip())
    return parts


def parse_typed_value(text: str) -> tuple[str, str]:
    text = text.strip()
    # Types may contain spaces (`{ i32, i32 }`); the value is the last top-level token.
    if text.startswith("{") or text.startswith("[") or text.startswith("<"):
        close = {"{": "}", "[": "]", "<": ">"}[text[0]]
        depth = 0
        for i, ch in enumerate(text):
            if ch == text[0]:
                depth += 1
            elif ch == close:
                depth -= 1
                if depth == 0:
                    return text[: i + 1].strip(), text[i + 1 :].strip()
        raise SystemExit(f"unparsed aggregate select operand: {text}")
    bits = text.split(None, 1)
    if len(bits) != 2:
        raise SystemExit(f"unparsed select operand: {text}")
    return bits[0], bits[1]


def parse_select(line: str) -> dict[str, str] | None:
    m = SELECT_HEAD_RE.match(line.rstrip("\n"))
    if not m:
        return None
    parts = split_top_commas(m.group("rest"))
    if len(parts) != 3:
        raise SystemExit(f"unexpected select arity: {line}")
    tty, tval = parse_typed_value(parts[1])
    fty, fval = parse_typed_value(parts[2])
    if tty != fty:
        raise SystemExit(f"select type mismatch: {line}")
    return {
        "dst": m.group("dst"),
        "cond": parts[0],
        "ty": tty,
        "tval": tval,
        "fval": fval,
    }


def split_functions(lines: list[str]) -> list[list[str]]:
    chunks: list[list[str]] = []
    cur: list[str] = []
    in_fn = False
    for line in lines:
        if line.startswith("define "):
            if cur:
                chunks.append(cur)
            cur = [line]
            in_fn = True
            continue
        if in_fn and line.startswith("}"):
            cur.append(line)
            chunks.append(cur)
            cur = []
            in_fn = False
            continue
        cur.append(line)
    if cur:
        chunks.append(cur)
    return chunks


def rewrite_function(fn_lines: list[str], seq_start: int) -> tuple[list[str], int]:
    if not fn_lines or not fn_lines[0].startswith("define "):
        return fn_lines, seq_start

    body = fn_lines[1:-1]
    blocks: list[tuple[str, list[str]]] = []
    cur_label = ""
    cur_body: list[str] = []
    saw_label = False
    for raw in body:
        stripped = raw.strip()
        m = LABEL_RE.match(stripped)
        if m and not stripped.startswith(";"):
            if saw_label or cur_body:
                blocks.append((cur_label, cur_body))
            cur_label = m.group("label")
            cur_body = []
            saw_label = True
            continue
        cur_body.append(raw)
    if saw_label or cur_body:
        blocks.append((cur_label, cur_body))

    rename: dict[str, str] = {}
    new_blocks: list[tuple[str, list[str]]] = []
    seq = seq_start
    for label, instrs in blocks:
        pending_label = label
        pending: list[str] = []
        last_join = label
        for instr in instrs:
            freeze = re.match(
                r"^(?P<indent>\s*)(?P<dst>%[\w.]+)\s*=\s*freeze\s+(?P<ty>\S+)\s+(?P<val>\S+)\s*$",
                instr.rstrip("\n"),
            )
            if freeze:
                ty = freeze.group("ty")
                val = freeze.group("val")
                dst = freeze.group("dst")
                if ty == "i1":
                    pending.append(f"  {dst} = or i1 {val}, false")
                elif ty.startswith("i"):
                    pending.append(f"  {dst} = add {ty} {val}, 0")
                else:
                    raise SystemExit(f"unsupported freeze for NIKOS rewrite: {instr}")
                continue
            parsed = parse_select(instr)
            if parsed is None:
                pending.append(instr)
                continue
            seq += 1
            t_lbl = f"nitgb_sel_t_{seq}"
            f_lbl = f"nitgb_sel_f_{seq}"
            j_lbl = f"nitgb_sel_j_{seq}"
            pending.append(f"  br i1 {parsed['cond']}, label %{t_lbl}, label %{f_lbl}")
            new_blocks.append((pending_label, pending))
            new_blocks.append((t_lbl, [f"  br label %{j_lbl}"]))
            new_blocks.append((f_lbl, [f"  br label %{j_lbl}"]))
            pending_label = j_lbl
            pending = [
                f"  {parsed['dst']} = phi {parsed['ty']} [ {parsed['tval']}, %{t_lbl} ], [ {parsed['fval']}, %{f_lbl} ]"
            ]
            last_join = j_lbl
        new_blocks.append((pending_label, pending))
        if label:
            rename[label] = last_join

    out = [fn_lines[0]]
    first = True
    for label, instrs in new_blocks:
        if label:
            out.append(f"{label}:")
        elif first:
            out.append("entry:")
        first = False
        for instr in instrs:
            if "phi " in instr:
                def repl(mm: re.Match[str]) -> str:
                    pred = mm.group("pred")
                    return f"[ {mm.group('val').strip()}, %{rename.get(pred, pred)} ]"

                instr = PHI_PRED_RE.sub(repl, instr)
            out.append(instr)
    out.append(fn_lines[-1])
    return out, seq


def rewrite_module(text: str) -> str:
    lines = text.splitlines()
    chunks = split_functions(lines)
    seq = 0
    out: list[str] = []
    for chunk in chunks:
        rewritten, seq = rewrite_function(chunk, seq)
        out.extend(rewritten)
    return "\n".join(out) + "\n"


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: lower_select_for_nikos.py <in.ll> <out.ll>", file=sys.stderr)
        return 2
    src = Path(sys.argv[1]).read_text(encoding="utf-8")
    Path(sys.argv[2]).write_text(rewrite_module(src), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
