"""Check one declared paired comparison from a fixed table and resampling plan.

The command reads three explicit local files and emits an aggregate JSON receipt.
It never runs an experiment. Python 3.10+ with the standard library is sufficient.
"""
from __future__ import annotations

import argparse
import csv
from decimal import Decimal
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys

VERSION = "1.0"
LIMITS = {"plan": 256 * 1024, "table": 16 * 1024 * 1024, "draws": 32 * 1024 * 1024}
FIELDS = {
    "version", "stage", "metric", "prefer", "pairs", "arms", "checkpoints",
    "left", "right", "contrast", "table_sha256", "draws_sha256", "resamples",
}
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,4})?")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def read_file(path: Path, kind: str) -> bytes:
    require(path.is_file(), f"{kind} must be a regular file")
    with path.open("rb") as f:
        data = f.read(LIMITS[kind] + 1)
    require(0 < len(data) <= LIMITS[kind], f"{kind} is empty or over the byte limit")
    return data


def unique_fields(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "Duplicate field in plan")
        result[k] = v
    return result


def check_plan(raw: bytes) -> dict:
    p = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    require(type(p) is dict and set(p) == FIELDS, "Missing or unexpected plan fields")
    require(type(p["version"]) is int and p["version"] == 1, "Expected plan version 1")
    require(p["stage"] in ("pilot", "confirmatory", "exploratory"), "Invalid stage")
    require(p["prefer"] in ("lower", "higher"), "Expected lower or higher")
    require(isinstance(p["metric"], str) and TOKEN.fullmatch(p["metric"]), "Invalid metric label")
    require(p["contrast"] in ("difference", "change_in_difference"), "Unknown contrast")
    for k, low, high in (("pairs", 2, 1000), ("arms", 2, 32), ("checkpoints", 1, 64)):
        seq = p[k]
        require(isinstance(seq, list) and low <= len(seq) <= high, f"Invalid {k} length")
        require(all(isinstance(x, str) and TOKEN.fullmatch(x) for x in seq), f"Invalid {k} label")
        require(len(seq) == len(set(seq)), f"Repeated label in {k}")
    require(p["left"] in p["arms"] and p["right"] in p["arms"] and p["left"] != p["right"],
            "Comparison needs two distinct registered arms")
    if p["contrast"] == "change_in_difference":
        require(len(p["checkpoints"]) >= 2, "Change requires at least two checkpoints")
    n = p["resamples"]
    require(type(n) is int and 2 <= n <= 100_000 and n * len(p["pairs"]) <= 5_000_000,
            "Invalid resampling dimensions")
    require(math.prod(len(p[k]) for k in ("pairs", "arms", "checkpoints")) <= 250_000,
            "Too many registered cells")
    for key in ("table_sha256", "draws_sha256"):
        require(isinstance(p[key], str) and re.fullmatch("[0-9a-f]{64}", p[key]),
                f"Invalid {key}")
    return p


def lines(raw: bytes):
    return csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)


def read_table(raw: bytes, p: dict) -> dict:
    rows = lines(raw)
    require(next(rows, None) == ["pair", "arm", "checkpoint", "value"], "Unexpected table header")
    expected = [set(p[k]) for k in ("pairs", "arms", "checkpoints")]
    data = {}
    for i, row in enumerate(rows, 2):
        require(len(row) == 4, f"Wrong column count on record {i}")
        key = tuple(row[:3])
        require(all(x in options for x, options in zip(key, expected)),
                f"Unregistered cell on record {i}")
        require(key not in data, f"Duplicate cell on record {i}")
        s = row[3]
        require(len(s) <= 80 and NUMBER.fullmatch(s), f"Invalid decimal on record {i}")
        value = float(s)
        require(math.isfinite(value) and (value != 0 or Decimal(s).is_zero()),
                f"Value outside floating-point range on record {i}")
        if re.fullmatch(r"[+-]?[0-9]+", s):
            require(int(s) == int(value), f"Lossy integer literal on record {i}")
        data[key] = value
    require(len(data) == math.prod(map(len, expected)), "Incomplete paired table")
    return data


def differences(p: dict, cells: dict) -> list[float]:
    def gap(pair, at):
        return cells[pair, p["left"], at] - cells[pair, p["right"], at]

    points = p["checkpoints"]
    values = []
    for pair in p["pairs"]:
        contrast = gap(pair, points[-1])
        if p["contrast"] == "change_in_difference":
            contrast -= gap(pair, points[0])
        require(math.isfinite(contrast), "Contrast exceeds floating-point range")
        values.append(contrast)
    return values


def quantile(sorted_values: list[float], probability: float) -> float:
    """Linearly interpolate at (number of draws - 1) times probability."""
    h = probability * (len(sorted_values) - 1)
    lo = math.floor(h)
    frac = h - lo
    return (1 - frac) * sorted_values[lo] + frac * sorted_values[math.ceil(h)]


def bootstrap(raw: bytes, p: dict, values: list[float]) -> list[float]:
    n = len(values)
    lookup = {str(i): x for i, x in enumerate(values)}
    means = []
    for i, row in enumerate(lines(raw), 1):
        require(i <= p["resamples"] and len(row) == n, f"Wrong draw dimensions on record {i}")
        require(all(key in lookup for key in row), f"Invalid pair index on record {i}")
        # Repeated indices within a draw are part of sampling with replacement.
        means.append(math.fsum(lookup[key] for key in row) / n)
    require(len(means) == p["resamples"], "Missing resampling rows")
    means.sort()
    return [quantile(means, prob) for prob in (0.025, 0.975)]


def verify(plan: bytes, table: bytes, draws: bytes) -> dict:
    """Use the same input bytes for hashing and analysis, independent of row order."""
    for name, raw in (("plan", plan), ("table", table), ("draws", draws)):
        require(0 < len(raw) <= LIMITS[name], f"{name} is empty or over the byte limit")
    p = check_plan(plan)
    require(digest(table) == p["table_sha256"], "Table checksum mismatch")
    require(digest(draws) == p["draws_sha256"], "Draw checksum mismatch")
    cells = read_table(table, p)
    values = differences(p, cells)
    interval = bootstrap(draws, p, values)
    mean = math.fsum(values) / len(values)
    require(all(math.isfinite(x) for x in [mean, *interval]), "Nonfinite summary")
    relation = "contains_zero"
    if interval[0] > 0:
        relation = "above_zero"
    elif interval[1] < 0:
        relation = "below_zero"
    return {
        "checker": VERSION, "status": "checked", "plan_sha256": digest(plan),
        **{k: p[k] for k in ("table_sha256", "draws_sha256", "stage", "metric", "prefer",
                             "contrast", "left", "right", "resamples")},
        "cells": len(cells), "pairs": len(values),
        "end": p["checkpoints"][-1],
        "start": p["checkpoints"][0] if p["contrast"] == "change_in_difference" else None,
        "mean": mean, "percentile_95": interval, "interval_position": relation,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in LIMITS:
        parser.add_argument(name, type=Path)
    args = parser.parse_args(argv)
    try:
        result = verify(*(read_file(getattr(args, name), name) for name in LIMITS))
    except OSError:
        error = "Cannot read one of the input files"
    except (csv.Error, UnicodeError, json.JSONDecodeError, RecursionError):
        error = "Malformed JSON, UTF-8 or CSV"
    except OverflowError:
        error = "Computation exceeds floating-point range"
    except ValueError as exc:
        error = str(exc)
    else:
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    print(json.dumps({"status": "rejected", "error": error}), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
