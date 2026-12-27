#!/usr/bin/env python3
"""QA Sentinel data engine — data contracts, profiling and drift.

Dependency-free (Python 3.9+ stdlib only). Works on CSV and JSON records.

What it does
------------
* Profile: row/column counts, inferred types, completeness, uniqueness,
  numeric distribution (min/max/mean/median/stdev/IQR outliers),
  categorical top values, exact duplicate rows.
* Data contracts / expectations (Great-Expectations style, plain JSON):
  not_null, unique, in_set, between, regex, row_count_between,
  freshness (max age of a date column), referential (values must exist
  in a reference set). Every expectation returns pass/fail + evidence.
* Drift: schema drift (added/removed/retyped columns) and distribution
  drift via Population Stability Index (PSI) for numeric and
  categorical columns between a baseline and a current dataset.

CLI
---
  python3 qa_data.py data.csv
  python3 qa_data.py data.csv --contract examples/data-contract.json
  python3 qa_data.py current.csv --baseline baseline.csv
  python3 qa_data.py data.csv --out data-report.json --fail-on-fail
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import re
import statistics
import sys
from collections import Counter

NULLS = {"", "null", "none", "nan", "n/a", "na", "-"}


def is_null(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in NULLS)


def load_records(path: str) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace") as fh:
        if path.lower().endswith(".json"):
            data = json.load(fh)
            if isinstance(data, dict):
                data = data.get("records", [data])
            return [dict(r) for r in data]
        return list(csv.DictReader(fh))


def infer_type(values: list) -> str:
    vals = [v for v in values if not is_null(v)]
    if not vals:
        return "empty"
    def is_int(v):
        try:
            return float(v) == int(float(v)) and "." not in str(v)
        except (TypeError, ValueError):
            return False
    def is_float(v):
        try:
            float(v); return True
        except (TypeError, ValueError):
            return False
    def is_date(v):
        try:
            dt.date.fromisoformat(str(v)[:10]); return True
        except ValueError:
            return False
    if all(str(v).strip().lower() in ("true", "false") for v in vals):
        return "boolean"
    if all(is_int(v) for v in vals):
        return "integer"
    if all(is_float(v) for v in vals):
        return "float"
    if all(is_date(v) for v in vals):
        return "date"
    return "string"


def _quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return sorted_vals[int(pos)]
    return sorted_vals[lo] * (hi - pos) + sorted_vals[hi] * (pos - lo)


def profile(records: list[dict]) -> dict:
    columns = list(records[0].keys()) if records else []
    cols = {}
    for c in columns:
        values = [r.get(c) for r in records]
        non_null = [v for v in values if not is_null(v)]
        typ = infer_type(values)
        entry = {
            "type": typ,
            "rows": len(values),
            "nulls": len(values) - len(non_null),
            "completeness_pct": round(100 * len(non_null) / len(values), 2) if values else 0,
            "distinct": len({str(v) for v in non_null}),
            "uniqueness_pct": round(100 * len({str(v) for v in non_null}) / len(non_null), 2) if non_null else 0,
        }
        if typ in ("integer", "float") and non_null:
            nums = sorted(float(v) for v in non_null)
            q1, q3 = _quantile(nums, 0.25), _quantile(nums, 0.75)
            iqr = q3 - q1
            entry["numeric"] = {
                "min": nums[0], "max": nums[-1],
                "mean": round(statistics.fmean(nums), 4),
                "median": statistics.median(nums),
                "stdev": round(statistics.pstdev(nums), 4) if len(nums) > 1 else 0.0,
                "q1": q1, "q3": q3,
                "outliers_iqr": sum(1 for n in nums if n < q1 - 1.5 * iqr or n > q3 + 1.5 * iqr),
            }
        elif typ == "date" and non_null:
            dates = sorted(str(v)[:10] for v in non_null)
            entry["date_range"] = {"min": dates[0], "max": dates[-1]}
        elif non_null:
            entry["top_values"] = Counter(str(v) for v in non_null).most_common(5)
        cols[c] = entry
    seen, dupes = set(), 0
    for r in records:
        key = json.dumps(r, sort_keys=True, default=str)
        dupes += key in seen
        seen.add(key)
    return {"rows": len(records), "columns": cols, "duplicate_rows": dupes}


# --------------------------------------------------------------------------
# Data contracts / expectations
# --------------------------------------------------------------------------
def check_contract(records: list[dict], contract: dict, today=None) -> list[dict]:
    today = today or dt.date.today()
    results = []

    def add(name, column, passed, evidence):
        results.append({"expectation": name, "column": column,
                        "passed": bool(passed), "evidence": evidence})

    for exp in contract.get("expectations", []):
        kind, col = exp["type"], exp.get("column")
        values = [r.get(col) for r in records] if col else []
        non_null = [v for v in values if not is_null(v)]
        if kind == "not_null":
            bad = len(values) - len(non_null)
            add(kind, col, bad == 0, f"{bad} null value(s) in {len(values)} rows")
        elif kind == "unique":
            dupes = [v for v, n in Counter(str(v) for v in non_null).items() if n > 1]
            add(kind, col, not dupes, f"duplicates: {dupes[:5]}" if dupes else "all values unique")
        elif kind == "in_set":
            allowed = {str(x) for x in exp["values"]}
            bad = sorted({str(v) for v in non_null} - allowed)
            add(kind, col, not bad, f"values outside set: {bad[:5]}" if bad else "all in set")
        elif kind == "between":
            lo, hi = exp.get("min"), exp.get("max")
            bad = [v for v in non_null
                   if (lo is not None and float(v) < lo) or (hi is not None and float(v) > hi)]
            add(kind, col, not bad, f"{len(bad)} value(s) outside [{lo}, {hi}]: {bad[:5]}")
        elif kind == "regex":
            pat = re.compile(exp["pattern"])
            bad = [v for v in non_null if not pat.fullmatch(str(v))]
            add(kind, col, not bad, f"{len(bad)} value(s) fail /{exp['pattern']}/: {bad[:5]}")
        elif kind == "row_count_between":
            lo, hi = exp.get("min", 0), exp.get("max", math.inf)
            add(kind, None, lo <= len(records) <= hi, f"{len(records)} rows, expected [{lo}, {hi}]")
        elif kind == "freshness":
            max_age = exp["max_age_days"]
            dates = []
            for v in non_null:
                try:
                    dates.append(dt.date.fromisoformat(str(v)[:10]))
                except ValueError:
                    pass
            if not dates:
                add(kind, col, False, "no parseable dates")
            else:
                age = (today - max(dates)).days
                add(kind, col, age <= max_age,
                    f"newest {max(dates)} is {age} day(s) old, max {max_age}")
        elif kind == "referential":
            allowed = {str(x) for x in exp["reference_values"]}
            bad = sorted({str(v) for v in non_null} - allowed)
            add(kind, col, not bad, f"orphan values: {bad[:5]}" if bad else "all references resolve")
        else:
            add(kind, col, False, f"unknown expectation type: {kind}")
    return results


# --------------------------------------------------------------------------
# Drift
# --------------------------------------------------------------------------
def _psi(expected: list[float], actual: list[float]) -> float:
    total = 0.0
    for e, a in zip(expected, actual):
        e, a = max(e, 1e-4), max(a, 1e-4)
        total += (a - e) * math.log(a / e)
    return round(total, 4)


def psi_band(psi: float) -> str:
    return "stable" if psi < 0.1 else "moderate shift" if psi < 0.25 else "major shift"


def drift(baseline: list[dict], current: list[dict]) -> dict:
    base_prof, cur_prof = profile(baseline), profile(current)
    base_cols, cur_cols = set(base_prof["columns"]), set(cur_prof["columns"])
    out = {
        "schema": {
            "added_columns": sorted(cur_cols - base_cols),
            "removed_columns": sorted(base_cols - cur_cols),
            "retyped_columns": {c: [base_prof["columns"][c]["type"], cur_prof["columns"][c]["type"]]
                                for c in base_cols & cur_cols
                                if base_prof["columns"][c]["type"] != cur_prof["columns"][c]["type"]},
        },
        "rows": {"baseline": len(baseline), "current": len(current)},
        "columns": {},
    }
    for c in sorted(base_cols & cur_cols):
        bvals = [r.get(c) for r in baseline if not is_null(r.get(c))]
        cvals = [r.get(c) for r in current if not is_null(r.get(c))]
        if not bvals or not cvals:
            continue
        if (base_prof["columns"][c]["type"] in ("integer", "float")
                and cur_prof["columns"][c]["type"] in ("integer", "float")):
            bnums = sorted(float(v) for v in bvals)
            edges = [_quantile(bnums, q / 10) for q in range(1, 10)]
            def bucket(nums):
                counts = [0] * 10
                for n in nums:
                    counts[sum(n > e for e in edges)] += 1
                return [x / len(nums) for x in counts]
            psi = _psi(bucket(bnums), bucket([float(v) for v in cvals]))
        else:
            cats = sorted({str(v) for v in bvals} | {str(v) for v in cvals})
            bc, cc = Counter(str(v) for v in bvals), Counter(str(v) for v in cvals)
            psi = _psi([bc[k] / len(bvals) for k in cats],
                       [cc[k] / len(cvals) for k in cats])
        out["columns"][c] = {"psi": psi, "band": psi_band(psi)}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="QA Sentinel data engine: profile, contracts, drift.")
    ap.add_argument("data", help="CSV or JSON records")
    ap.add_argument("--contract", help="data contract JSON with expectations")
    ap.add_argument("--baseline", help="baseline CSV/JSON for drift comparison")
    ap.add_argument("--out", help="write full JSON report here")
    ap.add_argument("--fail-on-fail", action="store_true",
                    help="exit non-zero if any expectation fails (CI gate)")
    args = ap.parse_args(argv)

    records = load_records(args.data)
    report = {"source": args.data, "profile": profile(records)}
    print(f"QA Sentinel data · {report['profile']['rows']} rows · "
          f"{len(report['profile']['columns'])} columns · "
          f"{report['profile']['duplicate_rows']} duplicate row(s)")
    for name, col in report["profile"]["columns"].items():
        print(f"  {name:24} {col['type']:8} complete={col['completeness_pct']}% "
              f"distinct={col['distinct']}")
    failed = 0
    if args.contract:
        with open(args.contract, encoding="utf-8") as fh:
            contract = json.load(fh)
        report["contract"] = check_contract(records, contract)
        for r in report["contract"]:
            failed += not r["passed"]
            print(f"  [{'PASS' if r['passed'] else 'FAIL'}] {r['expectation']}"
                  f"({r['column'] or '-'}) — {r['evidence']}")
    if args.baseline:
        report["drift"] = drift(load_records(args.baseline), records)
        for name, col in report["drift"]["columns"].items():
            print(f"  drift {name:24} PSI={col['psi']} ({col['band']})")
        if report["drift"]["schema"]["added_columns"] or report["drift"]["schema"]["removed_columns"]:
            print(f"  schema drift: {report['drift']['schema']}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False, default=str)
        print(f"Report written to {args.out}")
    return 1 if (args.fail_on_fail and failed) else 0


if __name__ == "__main__":
    sys.exit(main())
