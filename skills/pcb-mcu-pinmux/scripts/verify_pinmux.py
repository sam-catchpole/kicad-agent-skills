#!/usr/bin/env python3
"""Deterministic MCU pin-mux verifier against pinouts.csv, mcu-capabilities.json, and sheet-plan.json."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

HW_REQUIRED_TYPES = {
    "I2C_SDA",
    "I2C_SCL",
    "SPI_SCK",
    "SPI_MOSI",
    "SPI_MISO",
    "UART_TX",
    "UART_RX",
    "PWM",
    "ADC",
    "DAC",
    "CAN_TX",
    "CAN_RX",
    "I2S",
    "USB",
    "ETH",
    "SDIO",
}
MATRIX_ROUTABLE_TYPES = {"I2C_SDA", "I2C_SCL", "SPI_SCK", "SPI_MOSI", "SPI_MISO", "UART_TX", "UART_RX", "PWM", "CAN_TX", "CAN_RX", "I2S"}
NON_EDGE_SIDES = {"BGA", "CENTER", "INNER"}
OPPOSITE_SIDE = {
    "LEFT": "RIGHT",
    "RIGHT": "LEFT",
    "TOP": "BOTTOM",
    "BOTTOM": "TOP",
}
PERIPH_PATTERNS = {
    "I2C_SDA": re.compile(r"^(FMP)?I2C\d+_SDA$", re.I),
    "I2C_SCL": re.compile(r"^(FMP)?I2C\d+_SCL$", re.I),
    "SPI_SCK": re.compile(r"^(Q|O)?SPI\d+_(SCK|CLK)$", re.I),
    "SPI_MOSI": re.compile(r"^(Q|O)?SPI\d+_(TX|MOSI|IO\d)$", re.I),
    "SPI_MISO": re.compile(r"^(Q|O)?SPI\d+_(RX|MISO|IO\d)$", re.I),
    "UART_TX": re.compile(r"^(U(S)?ART|LPUART)\d+_TX$", re.I),
    "UART_RX": re.compile(r"^(U(S)?ART|LPUART)\d+_RX$", re.I),
    "PWM": re.compile(r"^(PWM|TIM\d+_CH\d+N?|LEDC|MCPWM)", re.I),
    "ADC": re.compile(r"^ADC\d*(_IN[NP]?\d+|_CH\d+)?$", re.I),
    "DAC": re.compile(r"^DAC\d*(_OUT\d+)?$", re.I),
    "CAN_TX": re.compile(r"^(FD)?CAN\d+_TX$", re.I),
    "CAN_RX": re.compile(r"^(FD)?CAN\d+_RX$", re.I),
    "I2S": re.compile(r"^I2S\d*_", re.I),
    "USB": re.compile(r"^USB", re.I),
    "ETH": re.compile(r"^(ETH|RMII)", re.I),
    "SDIO": re.compile(r"^SD(IO|MMC)", re.I),
}
INSTANCE_RE = re.compile(r"^((?:FMP)?I2C\d+|(?:Q|O)?SPI\d+|(?:U(?:S)?ART|LPUART)\d+|(?:FD)?CAN\d+)_", re.I)


def _norm_pin(val: Any) -> str:
    return str(val).strip()


def _matches_periph(func: str, ptype: str) -> bool:
    pat = PERIPH_PATTERNS.get(ptype)
    return bool(pat and pat.match(func))


def load_pinouts_csv(pinouts_path: Path) -> list[dict[str, str]]:
    with pinouts_path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _resolve_mcu_pinout_rows(
    pinouts_rows: list[dict[str, str]], mcu_mpn: str, pinouts_path: Path | None = None
) -> dict[str, dict[str, str]]:
    target = mcu_mpn.strip().lower()
    accepted = {target}
    if pinouts_path is not None:
        ic_summary = pinouts_path.parent / "ic_summary.csv"
        if ic_summary.exists():
            with ic_summary.open("r", encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    mpn = (row.get("mpn") or "").strip().lower()
                    aliases = [a.strip().lower() for a in (row.get("aliases") or "").split("|") if a.strip()]
                    if target == mpn or target in aliases:
                        accepted.add(mpn)
                        accepted.update(aliases)
    matched: dict[str, dict[str, str]] = {}
    for row in pinouts_rows:
        if (row.get("mpn") or "").strip().lower() in accepted:
            matched[_norm_pin(row.get("pin", ""))] = row
    return matched


def verify_pinmux(
    pinmux: dict[str, Any],
    caps: dict[str, Any],
    pinouts_rows: list[dict[str, str]] | None = None,
    pinouts_path: Path | None = None,
    sheet_plan: dict[str, Any] | None = None,
    mcu_sheet_id: str | None = None,
    strict_sides: bool = False,
) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []

    def add(severity: str, code: str, message: str, subject: str = "") -> None:
        item: dict[str, Any] = {"severity": severity, "code": code, "message": message}
        if subject:
            item["subject"] = subject
        findings.append(item)

    mcu_mpn = str(pinmux.get("mcu_mpn", ""))
    cap_pins: dict[str, dict[str, Any]] = {_norm_pin(p["pin"]): p for p in caps.get("pins", [])}

    # 1. Datasheet grounding (pinouts.csv)
    ds_pins: dict[str, dict[str, str]] = {}
    if pinouts_rows is not None:
        ds_pins = _resolve_mcu_pinout_rows(pinouts_rows, mcu_mpn, pinouts_path)
        if not ds_pins:
            add("FAIL", "MCU_NOT_IN_PINOUTS", f"MCU '{mcu_mpn}' not found in pinouts.csv. Run pcb-datasheet-ingest first.", mcu_mpn)
        else:
            for pid, cp in cap_pins.items():
                if pid not in ds_pins:
                    add("FAIL", "PIN_NOT_IN_DATASHEET", f"Pin {pid} ({cp['name']}) is not present in pinouts.csv for {mcu_mpn}.", pid)
                else:
                    ds_name = (ds_pins[pid].get("name") or "").strip()
                    if ds_name and ds_name.lower() != str(cp["name"]).strip().lower():
                        add("FAIL", "PIN_NAME_MISMATCH", f"Pin {pid} name '{cp['name']}' != datasheet '{ds_name}'.", pid)

    # 2. Reserved system pins & duplicate checks
    assignments = pinmux.get("assignments") or []
    reserved_entries = pinmux.get("reserved_system_pins") or []
    reserved_ids = {_norm_pin(r.get("pin", "")) for r in reserved_entries}
    assigned_pin_counts: dict[str, int] = {}
    assigned_net_counts: dict[str, int] = {}

    for a in assignments:
        pid = _norm_pin(a.get("pin", ""))
        net = str(a.get("net", "")).strip()
        assigned_pin_counts[pid] = assigned_pin_counts.get(pid, 0) + 1
        assigned_net_counts[net] = assigned_net_counts.get(net, 0) + 1

    for pid, cnt in assigned_pin_counts.items():
        if cnt > 1:
            add("FAIL", "DUPLICATE_PIN_ASSIGNMENT", f"Pin {pid} is assigned to {cnt} nets.", pid)
    for net, cnt in assigned_net_counts.items():
        if cnt > 1:
            matching = [a for a in assignments if str(a.get("net", "")).strip() == net]
            if matching and all(a.get("allow_shared_net") and str(a.get("notes", "")).strip() for a in matching):
                add("WARN", "SHARED_NET_OVERRIDE", f"Net '{net}' intentionally shared across {cnt} pins.", net)
            else:
                add("FAIL", "DUPLICATE_NET_ASSIGNMENT", f"Net '{net}' is assigned to {cnt} pins.", net)

    has_gpio_matrix = bool(caps.get("has_gpio_matrix"))

    used_pins = set(assigned_pin_counts) | reserved_ids
    free_pins = [p for pid, p in cap_pins.items() if pid not in used_pins and not p.get("is_reserved") and p.get("domain") in ("gpio", "analog")]

    for pid, cp in cap_pins.items():
        if cp.get("is_reserved") and cp.get("domain") == "system" and pid not in reserved_ids and pid not in assigned_pin_counts:
            add("FAIL", "MISSING_SYSTEM_PIN", f"Mandatory system pin {pid} ({cp['name']}) is neither reserved nor assigned.", pid)

    # 3. Per-assignment checks
    bus_instances: dict[str, set[str]] = {}
    side_aligned = 0

    for a in assignments:
        pid = _norm_pin(a.get("pin", ""))
        net = str(a.get("net", "")).strip()
        ptype = str(a.get("peripheral_type", ""))
        hw_func = str(a.get("hw_function", "")).strip()
        pref_side = str(a.get("preferred_side", ""))
        act_side = str(a.get("actual_side", ""))
        sig_v = a.get("signal_max_v", 0.0)
        notes = str(a.get("notes", "")).strip()

        if pid not in cap_pins:
            add("FAIL", "UNKNOWN_PIN", f"Net '{net}' references pin {pid} not present in mcu-capabilities.json.", net)
            continue

        cp = cap_pins[pid]
        if ds_pins and pid in ds_pins:
            ds_name = (ds_pins[pid].get("name") or "").strip()
            if ds_name and ds_name.lower() != str(a.get("pin_name", "")).strip().lower():
                add("FAIL", "PIN_NAME_MISMATCH", f"Assignment '{net}' pin {pid} name '{a.get('pin_name')}' != datasheet '{ds_name}'.", net)

        if (cp.get("domain") in ("power", "ground") or cp.get("is_reserved")) and ptype not in ("SYSTEM", "SWD", "CLOCK", "USB"):
            add("FAIL", "RESERVED_PIN_CONFLICT", f"Net '{net}' assigned to reserved/{cp.get('domain')} pin {pid} ({cp['name']}).", net)

        if cp.get("is_strapping") and not notes:
            add("WARN", "STRAPPING_PIN_WARNING", f"Net '{net}' uses strapping pin {pid} ({cp['name']}) without boot-state notes.", net)

        alts = [str(x) for x in cp.get("alt_functions", [])]
        if hw_func and hw_func.upper() == "GPIO_MATRIX" and has_gpio_matrix and ptype in MATRIX_ROUTABLE_TYPES and cp.get("domain") == "gpio":
            pass
        elif hw_func and hw_func.upper() not in ("GPIO", "PIO") and hw_func not in alts:
            add("FAIL", "INVALID_HW_FUNCTION", f"Net '{net}' requests '{hw_func}' on pin {pid} ({cp['name']}), available: {alts}.", net)

        if ptype == "ADC" and not any(_matches_periph(f, "ADC") for f in alts):
            add("FAIL", "NON_ADC_PIN", f"ADC net '{net}' assigned to non-ADC pin {pid} ({cp['name']}).", net)

        if ptype in HW_REQUIRED_TYPES and (not hw_func or hw_func.upper() in ("GPIO", "PIO")):
            free_compat = [fp for fp in free_pins if any(_matches_periph(f, ptype) for f in fp.get("alt_functions", []))]
            if free_compat:
                if a.get("allow_pio_override") and notes:
                    add("WARN", "PIO_OVERRIDE_USED", f"Net '{net}' ({ptype}) overrides hardware peripheral using {hw_func or 'GPIO'}: {notes}", net)
                else:
                    cand = ", ".join(f"{fp['pin']}({fp['name']})" for fp in free_compat[:3])
                    add("FAIL", "HW_PERIPHERAL_BYPASSED", f"Net '{net}' ({ptype}) uses {hw_func or 'GPIO'} while hardware pins are free: {cand}.", net)

        bus_group = str(a.get("bus_group", "")).strip()
        if bus_group and hw_func:
            m = INSTANCE_RE.match(hw_func)
            if m:
                bus_instances.setdefault(bus_group, set()).add(m.group(1).upper())

        # Abs-max check (stricter of capabilities and pinouts.csv)
        abs_max = float(cp.get("abs_max_v", 999.0))
        if ds_pins and pid in ds_pins:
            raw_ds_v = (ds_pins[pid].get("abs_max_v") or "").strip()
            if raw_ds_v:
                try:
                    abs_max = min(abs_max, float(raw_ds_v))
                except ValueError:
                    pass
        if isinstance(sig_v, (int, float)) and sig_v > abs_max:
            add("FAIL", "ABS_MAX_EXCEEDED", f"Net '{net}' ({sig_v} V) exceeds pin {pid} ({cp['name']}) abs_max_v ({abs_max} V).", net)

        # Physical side checks
        if act_side != cp["side"]:
            add("FAIL", "SIDE_MISMATCH", f"Net '{net}' claims actual_side='{act_side}', but pin {pid} ({cp['name']}) is on '{cp['side']}'.", net)
        if act_side == pref_side or act_side in NON_EDGE_SIDES or pref_side in NON_EDGE_SIDES:
            side_aligned += 1
        elif OPPOSITE_SIDE.get(pref_side) == act_side:
            same_side_free = [
                fp for fp in free_pins
                if fp["side"] == pref_side and (ptype not in HW_REQUIRED_TYPES or any(_matches_periph(f, ptype) for f in fp.get("alt_functions", [])))
            ]
            if same_side_free:
                sev = "FAIL" if strict_sides else "WARN"
                add(sev, "CROSS_PACKAGE_ROUTING", f"Net '{net}' ({pref_side} -> {act_side}) crosses package while compatible pin(s) are free on {pref_side}.", net)

    for bg, insts in bus_instances.items():
        if len(insts) > 1:
            add("FAIL", "BUS_INSTANCE_MISMATCH", f"Bus group '{bg}' mixes hardware instances: {sorted(insts)}.", bg)

    # 4. Completeness checks
    for sig in pinmux.get("unassigned_signals") or []:
        add("FAIL", "UNASSIGNED_SIGNAL", f"Signal '{sig}' remains unassigned.", str(sig))

    if sheet_plan is not None:
        target_sid = mcu_sheet_id
        if not target_sid:
            for sh in sheet_plan.get("sheets", []):
                if "mcu" in str(sh.get("id", "")).lower():
                    target_sid = str(sh["id"])
                    break
        if target_sid:
            assigned_nets = set(assigned_net_counts) | {str(n).strip() for n in (pinmux.get("non_mcu_nets") or [])}
            for net in sheet_plan.get("cross_sheet_nets", []):
                if net.get("kind") in ("power", "ground"):
                    continue
                src = str(net.get("source_sheet", ""))
                targets = [str(t) for t in net.get("target_sheets", [])]
                if src == target_sid or target_sid in targets:
                    nname = str(net.get("name", ""))
                    if nname and nname not in assigned_nets:
                        add("FAIL", "MISSING_SHEET_NET", f"Cross-sheet net '{nname}' on MCU sheet '{target_sid}' is missing from pinmux assignments.", nname)

    fail_count = sum(1 for f in findings if f["severity"] == "FAIL")
    warn_count = sum(1 for f in findings if f["severity"] == "WARN")
    align_pct = round(100.0 * side_aligned / len(assignments), 1) if assignments else 100.0

    return {
        "status": "PASS" if fail_count == 0 else "FAIL",
        "fail_count": fail_count,
        "warn_count": warn_count,
        "mcu_mpn": mcu_mpn,
        "assigned_count": len(assignments),
        "side_alignment_pct": align_pct,
        "findings": findings,
    }


def render_markdown(pinmux: dict[str, Any], caps: dict[str, Any], report: dict[str, Any]) -> str:
    lines = [
        f"# MCU Pin-Mux — {pinmux.get('mcu_mpn', 'Unknown')} ({pinmux.get('package', '')})",
        "",
        f"- **Validation status:** `{report['status']}` (`{report['fail_count']}` FAIL, `{report['warn_count']}` WARN)",
        f"- **Assigned signals:** `{report['assigned_count']}` | **Side alignment:** `{report['side_alignment_pct']}%`",
        "",
        "## 1. Reserved System Pins",
        "",
        "| Pin | Name | Role |",
        "| :---: | :--- | :--- |",
    ]
    for r in pinmux.get("reserved_system_pins", []):
        lines.append(f"| {r.get('pin')} | `{r.get('pin_name')}` | {r.get('role')} |")

    lines.extend(["", "## 2. Assignments Grouped by Physical Side", ""])
    for side in ("LEFT", "BOTTOM", "RIGHT", "TOP", "EP", "BGA"):
        rows = [a for a in pinmux.get("assignments", []) if a.get("actual_side") == side]
        if not rows:
            continue
        lines.extend([
            f"### {side}",
            "",
            "| Pin | Name | Net | Type | HW Function | Bus | Pref Side | Max V |",
            "| :---: | :--- | :--- | :--- | :--- | :--- | :---: | :---: |",
        ])
        for a in rows:
            lines.append(
                f"| {a.get('pin')} | `{a.get('pin_name')}` | `{a.get('net')}` | `{a.get('peripheral_type')}` | `{a.get('hw_function')}` | `{a.get('bus_group', '—')}` | `{a.get('preferred_side')}` | {a.get('signal_max_v')} V |"
            )
        lines.append("")

    used = {_norm_pin(a.get("pin")) for a in pinmux.get("assignments", [])} | {_norm_pin(r.get("pin")) for r in pinmux.get("reserved_system_pins", [])}
    spares = [p for p in caps.get("pins", []) if _norm_pin(p["pin"]) not in used and not p.get("is_reserved")]
    if spares:
        lines.extend(["## 3. Unused / Spare Pins", ""])
        for p in spares:
            lines.append(f"- Pin `{p['pin']}` (`{p['name']}`, `{p['side']}`): `{', '.join(p.get('alt_functions', []))}`")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify MCU pinmux.json against pinouts.csv and mcu-capabilities.json.")
    parser.add_argument("--pinmux", required=True, type=Path)
    parser.add_argument("--capabilities", required=True, type=Path)
    parser.add_argument("--pinouts", type=Path, help="Path to components/_index/pinouts.csv")
    parser.add_argument("--sheet-plan", type=Path, help="Optional path to sheet-plan.json")
    parser.add_argument("--mcu-sheet-id", help="Optional MCU sheet id in sheet-plan.json")
    parser.add_argument("--strict-sides", action="store_true", help="Promote CROSS_PACKAGE_ROUTING warnings to FAIL")
    parser.add_argument("--emit-md", type=Path, help="Optional output path for PINMUX.md")
    parser.add_argument("--out-report", type=Path, help="Optional output path for pinmux-audit.json")
    args = parser.parse_args()

    pinmux = json.loads(args.pinmux.read_text(encoding="utf-8"))
    caps = json.loads(args.capabilities.read_text(encoding="utf-8"))
    pinouts_rows = load_pinouts_csv(args.pinouts) if args.pinouts else None
    sheet_plan = json.loads(args.sheet_plan.read_text(encoding="utf-8")) if args.sheet_plan else None

    report = verify_pinmux(
        pinmux, caps, pinouts_rows=pinouts_rows, pinouts_path=args.pinouts,
        sheet_plan=sheet_plan, mcu_sheet_id=args.mcu_sheet_id, strict_sides=args.strict_sides,
    )

    if args.out_report:
        args.out_report.parent.mkdir(parents=True, exist_ok=True)
        args.out_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.emit_md:
        args.emit_md.parent.mkdir(parents=True, exist_ok=True)
        args.emit_md.write_text(render_markdown(pinmux, caps, report), encoding="utf-8")

    print(json.dumps(report, indent=2))
    return 0 if report["fail_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
