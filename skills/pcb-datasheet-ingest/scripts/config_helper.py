#!/usr/bin/env python3
"""Read, initialize, and update pcb-suite.config.json for PCB skills."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

TEMPLATE_PATH = (
    Path(__file__).resolve().parent.parent / "assets" / "pcb-suite.config.template.json"
)


def parse_value(raw: str) -> Any:
    """Parse JSON literals when possible, otherwise treat as a string."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def load_template() -> dict[str, Any]:
    with TEMPLATE_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage pcb-suite.config.json")
    parser.add_argument("--config", default="pcb-suite.config.json", help="Config file path")
    parser.add_argument(
        "--init",
        action="store_true",
        help="Create config file from template if it does not exist",
    )
    parser.add_argument(
        "--set",
        dest="updates",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Set a config key (VALUE parsed as JSON if valid, else string)",
    )
    args = parser.parse_args()

    cfg_path = Path(args.config)
    template = load_template()
    exists = cfg_path.exists()

    data: dict[str, Any] = {}
    if exists:
        with cfg_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    elif args.init or args.updates:
        data = dict(template)

    if args.updates:
        for item in args.updates:
            if "=" not in item:
                parser.error(f"Expected KEY=VALUE for --set, got: {item!r}")
            key, raw_val = item.split("=", 1)
            data[key.strip()] = parse_value(raw_val.strip())
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        with cfg_path.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        exists = True
    elif args.init and not exists:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        with cfg_path.open("w", encoding="utf-8") as fh:
            json.dump(template, fh, indent=2)
            fh.write("\n")
        data = dict(template)
        exists = True

    missing_keys = [k for k in template if k not in data]
    output = {
        "config_path": str(cfg_path),
        "exists": exists,
        "missing_keys": missing_keys,
        "config": data,
        "defaults": {k: template[k] for k in missing_keys},
    }
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
