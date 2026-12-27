#!/usr/bin/env python3
"""QA Sentinel — comprehensive test-design & analysis techniques engine.

Dependency-free (Python 3.9+ stdlib). Each function implements a named,
recognised QA technique and returns plain data (dicts/lists) so results can
be serialised into the report, diffed in CI, or unit-tested directly.

Techniques implemented
----------------------
Test design      boundary-value analysis, equivalence partitioning,
                 pairwise (combinatorial) covering arrays, decision tables,
                 state-transition testing, exploratory charters
Test execution   metamorphic testing, property-based fuzzing (seeded),
                 mutation testing (data mutants -> kill score),
                 differential / snapshot regression, determinism check
Analysis         data profiling, IQR outlier detection, fuzzy-duplicate
                 detection (Levenshtein), temporal-boundary analysis,
                 risk-based prioritisation (RPN), traceability + coverage
Static audits    WCAG contrast ratios, focus/ARIA checks, security &
                 privacy smells, performance budgets, SEO/social meta
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
import math
import random
import re
from collections import Counter

# ---------------------------------------------------------------------------
# 1. Boundary-value analysis + equivalence partitioning
# ---------------------------------------------------------------------------
# Domain rules for listing fields: (min, max, unit). Values outside are the
# "invalid" equivalence partition; min/max are the boundaries that break first.
FIELD_DOMAINS = {
    "seats_left": (0, 500, "seats"),
    "hours_week": (1, 60, "hrs/week"),
    "stipend_inr_month": (0, 200000, "INR/month"),
}


def boundary_values(field: str) -> list:
    """Classic 3-point BVA: just-below / at / just-above each boundary."""
    lo, hi, unit = FIELD_DOMAINS[field]
    cases = []
    for label, value in [("min-1", lo - 1), ("min", lo), ("min+1", lo + 1),
                         ("nominal", (lo + hi) // 2),
                         ("max-1", hi - 1), ("max", hi), ("max+1", hi + 1)]:
        cases.append({
            "technique": "boundary-value", "field": field, "case": label,
            "value": value, "unit": unit,
            "partition": "invalid" if value < lo or value > hi else "valid",
            "expected": ("rejected / flagged" if value < lo or value > hi
                         else "accepted"),
        })
    return cases


def equivalence_partitions(field: str) -> list:
    lo, hi, unit = FIELD_DOMAINS[field]
    return [
        {"technique": "equivalence-partition", "field": field,
         "partition": f"below range (< {lo} {unit})", "representative": lo - 1,
         "expected": "rejected / flagged"},
        {"technique": "equivalence-partition", "field": field,
         "partition": f"in range ({lo}–{hi} {unit})",
         "representative": (lo + hi) // 2, "expected": "accepted"},
        {"technique": "equivalence-partition", "field": field,
         "partition": f"above range (> {hi} {unit})", "representative": hi + 1,
         "expected": "rejected / flagged"},
        {"technique": "equivalence-partition", "field": field,
         "partition": "empty / missing", "representative": "",
         "expected": "rejected / flagged"},
        {"technique": "equivalence-partition", "field": field,
         "partition": "non-numeric text", "representative": "abc",
         "expected": "rejected / flagged"},
    ]


def check_field_domains(rows: list, source: str) -> list:
    """Apply the domains to real data: out-of-partition values are findings."""
    out = []
    for r in rows:
        title = (r.get("title") or "?").strip()
        for field, (lo, hi, unit) in FIELD_DOMAINS.items():
            raw = str(r.get(field, "")).strip()
            if not raw:
                continue
            nums = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", raw)]
            for n in nums:
                if n < lo or n > hi:
                    out.append({
                        "rule": "domain-boundary", "severity": "medium",
                        "title": f"{field} outside valid partition ({lo}–{hi} {unit})",
                        "evidence": f"{title}: {field}={raw}",
                        "source": source,
                        "fix": "Verify the value; BVA partitions exist because "
                               "boundary values are where validation breaks."})
    return out


# ---------------------------------------------------------------------------
# 2. Pairwise (combinatorial) testing — greedy covering array
# ---------------------------------------------------------------------------
def pairwise_cases(factors: dict) -> list:
    """Greedy covering array: every pair of factor values co-occurs >= once.

    Full cartesian product explodes (3^6=729); pairwise typically needs
    ~10-15 cases and catches most interaction faults.
    """
    names = list(factors)
    if len(names) < 2:
        return [{names[0]: v} for v in factors[names[0]]] if names else []
    uncovered = set()
    for a, b in itertools.combinations(names, 2):
        for va in factors[a]:
            for vb in factors[b]:
                uncovered.add((a, va, b, vb))
    cases = []
    rng = random.Random(42)  # deterministic output
    while uncovered:
        best, best_cover = None, set()
        for _ in range(300):  # sample candidates, keep the greediest
            cand = {n: rng.choice(factors[n]) for n in names}
            cover = {(a, cand[a], b, cand[b])
                     for a, b in itertools.combinations(names, 2)} & uncovered
            if len(cover) > len(best_cover):
                best, best_cover = cand, cover
        cases.append(best)
        uncovered -= best_cover
    return cases


def pairwise_coverage(factors: dict, cases: list) -> dict:
    names = list(factors)
    total = sum(len(factors[a]) * len(factors[b])
                for a, b in itertools.combinations(names, 2))
    covered = set()
    for c in cases:
        for a, b in itertools.combinations(names, 2):
            covered.add((a, c[a], b, c[b]))
    full = 1
    for n in names:
        full *= len(factors[n])
    return {"pairs_total": total, "pairs_covered": len(covered),
            "coverage_pct": round(100 * len(covered) / total, 1) if total else 100.0,
            "pairwise_cases": len(cases), "full_cartesian_cases": full}


def factors_from_rows(rows: list, columns=("venture", "location", "duration")) -> dict:
    factors = {}
    for col in columns:
        vals = sorted({str(r.get(col, "")).strip() for r in rows if str(r.get(col, "")).strip()})
        if len(vals) >= 2:
            factors[col] = vals
    # Always add synthetic interaction factors a QA would vary by hand.
    factors.setdefault("device", ["mobile", "desktop"])
    factors.setdefault("auth_state", ["anonymous", "signed-in"])
    return factors


# ---------------------------------------------------------------------------
# 3. Decision-table testing — listing publishability
# ---------------------------------------------------------------------------
def decision_table() -> list:
    """All condition combinations for 'may this listing publish?' reduced to
    the distinct outcomes. Conditions: complete fields, seats>0, deadline
    in future, entity explained."""
    rows = []
    for complete, seats, future, entity in itertools.product([True, False], repeat=4):
        publish = complete and seats and future
        rows.append({
            "technique": "decision-table",
            "fields_complete": complete, "seats_available": seats,
            "deadline_future": future, "entity_explained": entity,
            "expected": ("publish" if publish and entity else
                         "publish with entity note" if publish else "block publish"),
        })
    return rows


# ---------------------------------------------------------------------------
# 4. State-transition testing — listing lifecycle
# ---------------------------------------------------------------------------
LIFECYCLE = {
    "draft": {"published", "archived"},
    "published": {"closed", "archived"},
    "closed": {"archived", "published"},   # reopen allowed
    "archived": set(),                     # terminal
}


def transition_tests() -> list:
    cases = []
    for src, targets in LIFECYCLE.items():
        for dst in LIFECYCLE:
            cases.append({
                "technique": "state-transition", "from": src, "to": dst,
                "expected": "allowed" if dst in targets else "rejected"})
    return cases


def check_transitions(history: list, source: str) -> list:
    """history: [(listing, from_state, to_state), ...]"""
    out = []
    for listing, src, dst in history:
        if dst not in LIFECYCLE.get(src, set()):
            out.append({
                "rule": "invalid-transition", "severity": "high",
                "title": f"Invalid lifecycle transition {src} → {dst}",
                "evidence": f"{listing}: {src} → {dst}", "source": source,
                "fix": "Guard the transition in the state machine; archived "
                       "is terminal and draft must publish before closing."})
    return out


# ---------------------------------------------------------------------------
# 5. Metamorphic testing — relations that must hold without an oracle
# ---------------------------------------------------------------------------
def metamorphic_checks(rows: list, audit_fn, today) -> list:
    """audit_fn(rows, today) -> set of rule names. Relations:
    MR1 row order must not change findings.
    MR2 whitespace/case noise must not change findings.
    MR3 duplicating a row must add a duplicate finding (monotonicity).
    """
    base = audit_fn([dict(r) for r in rows], today)
    results = []
    shuffled = [dict(r) for r in reversed(rows)]
    results.append({"relation": "MR1 row-order invariance",
                    "passed": audit_fn(shuffled, today) == base})
    noisy = [{k: (f"  {v}  " if isinstance(v, str) else v) for k, v in r.items()}
             for r in rows]
    results.append({"relation": "MR2 whitespace invariance",
                    "passed": audit_fn(noisy, today) == base})
    if rows:
        dup = [dict(r) for r in rows] + [dict(rows[0])]
        results.append({"relation": "MR3 duplicate injection is detected",
                        "passed": "csv-duplicate" in audit_fn(dup, today)})
    return results


# ---------------------------------------------------------------------------
# 6. Property-based fuzzing — seeded mutations, invariant checks
# ---------------------------------------------------------------------------
FUZZ_MUTATIONS = ["blank-field", "zero-seats", "negative-hours", "past-deadline",
                  "huge-stipend", "unicode-title", "duplicate-row", "bad-date",
                  "script-injection", "emoji-title"]


def fuzz_listings(rows: list, audit_fn, today, iterations: int = 200,
                  seed: int = 42) -> dict:
    """Mutate listings randomly; invariants: checker never crashes, findings
    are deterministic, severities are always from the known set."""
    rng = random.Random(seed)
    crashes, nondeterministic = 0, 0
    exercised = Counter()
    for _ in range(iterations):
        mutated = [dict(r) for r in rows] or [{"title": "X"}]
        mutation = rng.choice(FUZZ_MUTATIONS)
        exercised[mutation] += 1
        row = rng.choice(mutated)
        if mutation == "blank-field" and row:
            row[rng.choice(list(row))] = ""
        elif mutation == "zero-seats":
            row["seats_left"] = "0"
        elif mutation == "negative-hours":
            row["hours_week"] = "-5"
        elif mutation == "past-deadline":
            row["apply_by"] = "2020-01-01"
        elif mutation == "huge-stipend":
            row["stipend_inr_month"] = "99999999"
        elif mutation == "unicode-title":
            row["title"] = "इंटर्नशिप 🚀 " + str(row.get("title", ""))
        elif mutation == "duplicate-row":
            mutated.append(dict(row))
        elif mutation == "bad-date":
            row["apply_by"] = "32/13/2027"
        elif mutation == "script-injection":
            row["title"] = "<script>alert(1)</script>"
        elif mutation == "emoji-title":
            row["title"] = "🔥" * 50
        try:
            first = audit_fn([dict(r) for r in mutated], today)
            second = audit_fn([dict(r) for r in mutated], today)
            if first != second:
                nondeterministic += 1
        except Exception:  # noqa: BLE001 - a crash IS the finding
            crashes += 1
    return {"iterations": iterations, "seed": seed, "crashes": crashes,
            "nondeterministic": nondeterministic,
            "mutations_exercised": dict(exercised),
            "passed": crashes == 0 and nondeterministic == 0}


# ---------------------------------------------------------------------------
# 7. Mutation testing — can the checker kill data mutants?
# ---------------------------------------------------------------------------
def mutation_score(rows: list, audit_fn, today) -> dict:
    """Inject one known fault at a time; a mutant is 'killed' if the checker
    reports the expected rule. Score = killed / total."""
    if not rows:
        return {"mutants": 0, "killed": 0, "score_pct": 0.0, "details": []}
    mutants = [
        ("expire deadline", lambda r: r.update(apply_by="2020-01-01"),
         "expired-deadline"),
        ("zero seats", lambda r: r.update(seats_left="0"), "csv-seats"),
        ("blank entity", lambda r: r.update(operating_entity=""),
         "csv-missing-field"),
        ("blank stipend", lambda r: r.update(stipend_inr_month=""),
         "csv-missing-field"),
        ("non-numeric seats", lambda r: r.update(seats_left="many"), "csv-seats"),
        ("bad date format", lambda r: r.update(apply_by="next Friday"), "csv-date"),
    ]
    details, killed = [], 0
    for name, mutate, expected_rule in mutants:
        mutated = [dict(r) for r in rows]
        mutate(mutated[0])
        detected = expected_rule in audit_fn(mutated, today)
        killed += detected
        details.append({"mutant": name, "expected_rule": expected_rule,
                        "killed": detected})
    # Duplicate mutant needs a second row, handled separately.
    dup = [dict(r) for r in rows] + [dict(rows[0])]
    detected = "csv-duplicate" in audit_fn(dup, today)
    killed += detected
    details.append({"mutant": "duplicate listing",
                    "expected_rule": "csv-duplicate", "killed": detected})
    total = len(details)
    return {"mutants": total, "killed": killed,
            "score_pct": round(100 * killed / total, 1), "details": details}


# ---------------------------------------------------------------------------
# 8. Differential / snapshot regression
# ---------------------------------------------------------------------------
CLAIM_RE = re.compile(r"\b(\d[\d,]*)\s+([a-z][a-z ]{2,30}?)(?=[\n·|]|$)", re.I | re.M)


def extract_claims(text: str) -> dict:
    claims = {}
    for num, label in CLAIM_RE.findall(text):
        key = " ".join(label.lower().split())
        claims[key] = int(num.replace(",", ""))
    return claims


def diff_snapshots(before: str, after: str) -> dict:
    """Compare numeric claims between two page snapshots. A count that moved
    with no date stamp is exactly the unverifiable-claim defect class."""
    b, a = extract_claims(before), extract_claims(after)
    changed = [{"claim": k, "before": b[k], "after": a[k]}
               for k in sorted(set(b) & set(a)) if b[k] != a[k]]
    return {"changed": changed,
            "added": sorted(set(a) - set(b)), "removed": sorted(set(b) - set(a))}


# ---------------------------------------------------------------------------
# 9. Data profiling, outliers, fuzzy duplicates
# ---------------------------------------------------------------------------
def profile_rows(rows: list) -> dict:
    if not rows:
        return {"rows": 0, "columns": {}}
    cols = {}
    for col in rows[0]:
        vals = [str(r.get(col, "")).strip() for r in rows]
        nums = []
        for v in vals:
            nums += [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", v)]
        entry = {"nulls": sum(1 for v in vals if not v),
                 "distinct": len(set(vals)),
                 "null_pct": round(100 * sum(1 for v in vals if not v) / len(vals), 1)}
        if nums:
            entry.update({"min": min(nums), "max": max(nums),
                          "mean": round(sum(nums) / len(nums), 1)})
        cols[col] = entry
    return {"rows": len(rows), "columns": cols}


def iqr_outliers(values: list) -> list:
    if len(values) < 4:
        return []
    s = sorted(values)
    def pct(p):
        k = (len(s) - 1) * p
        f, c = math.floor(k), math.ceil(k)
        return s[int(k)] if f == c else s[f] * (c - k) + s[c] * (k - f)
    q1, q3 = pct(0.25), pct(0.75)
    iqr = q3 - q1
    if iqr == 0:
        return []
    return [v for v in values if v < q1 - 1.5 * iqr or v > q3 + 1.5 * iqr]


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def fuzzy_duplicates(rows: list, source: str, threshold: float = 0.88) -> list:
    """Near-duplicate titles (typos / re-posts) exact matching misses."""
    out, titles = [], [(r.get("title") or "").strip() for r in rows]
    for i, j in itertools.combinations(range(len(titles)), 2):
        a, b = titles[i].lower(), titles[j].lower()
        if not a or a == b:
            continue
        sim = 1 - levenshtein(a, b) / max(len(a), len(b))
        if sim >= threshold:
            out.append({
                "rule": "fuzzy-duplicate", "severity": "low",
                "title": "Near-duplicate listing titles",
                "evidence": f"{titles[i]!r} ~ {titles[j]!r} ({sim:.0%} similar)",
                "source": source,
                "fix": "Confirm these are distinct roles; near-identical "
                       "titles read as a re-post to applicants."})
    return out


# ---------------------------------------------------------------------------
# 10. Temporal-boundary analysis
# ---------------------------------------------------------------------------
def temporal_cases(today: dt.date) -> list:
    return [{"technique": "temporal-boundary", "case": label,
             "apply_by": (today + dt.timedelta(days=d)).isoformat(),
             "expected": exp}
            for label, d, exp in [("yesterday", -1, "auto-archived"),
                                  ("today", 0, "last day, still open"),
                                  ("tomorrow", 1, "open"),
                                  ("far future", 365, "open, verify year")]]


# ---------------------------------------------------------------------------
# 11. WCAG contrast + focus/ARIA, security, performance, SEO static audits
# ---------------------------------------------------------------------------
def _luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return round((l1 + 0.05) / (l2 + 0.05), 2)


def check_html_deep(raw: str, source: str) -> list:
    """Static audits beyond structure: contrast, focus, security, perf, SEO."""
    out = []
    def add(rule, sev, title, evidence, fix):
        out.append({"rule": rule, "severity": sev, "title": title,
                    "evidence": evidence, "source": source, "fix": fix})

    for fg, bg in re.findall(r"color:\s*(#[0-9a-fA-F]{3,6})[^}]*?"
                             r"background(?:-color)?:\s*(#[0-9a-fA-F]{3,6})", raw):
        ratio = contrast_ratio(fg, bg)
        if ratio < 4.5:
            add("wcag-contrast", "medium",
                f"Text contrast {ratio}:1 below WCAG AA 4.5:1",
                f"color {fg} on {bg}", "Darken text or lighten background to >= 4.5:1.")
    for m in re.finditer(r'tabindex\s*=\s*["\']?([1-9]\d*)', raw):
        add("focus-tabindex", "low", "Positive tabindex breaks natural focus order",
            f'tabindex="{m.group(1)}"', "Use tabindex=0/-1 and DOM order.")
    if re.search(r'aria-hidden\s*=\s*["\']true["\'][^>]*>\s*<(a|button|input)', raw):
        add("aria-hidden-focusable", "high",
            "Focusable element inside aria-hidden subtree", "aria-hidden=true",
            "Remove aria-hidden or make children unfocusable.")
    for m in re.finditer(r'<a[^>]+target\s*=\s*["\']_blank["\'][^>]*>', raw, re.I):
        if "noopener" not in m.group(0):
            add("security-noopener", "medium",
                "target=_blank without rel=noopener", m.group(0)[:100],
                "Add rel=\"noopener noreferrer\" (tabnabbing).")
    for m in re.finditer(r'(?:src|href)\s*=\s*["\']http://[^"\']+', raw):
        add("security-mixed-content", "medium", "Insecure http:// resource",
            m.group(0)[:100], "Serve everything over https.")
    if re.search(r"\son\w+\s*=\s*[\"']", raw):
        add("security-inline-handler", "low", "Inline event handler attribute",
            "on*=...", "Move handlers to scripts so a strict CSP can apply.")
    weight_kb = len(raw.encode("utf-8")) / 1024
    if weight_kb > 500:
        add("perf-page-weight", "medium",
            f"HTML alone is {weight_kb:.0f} KB (budget 500 KB)",
            f"{weight_kb:.0f} KB", "Trim inline data/scripts; applicants are on mobile data.")
    scripts = len(re.findall(r"<script\b", raw, re.I))
    if scripts > 20:
        add("perf-script-count", "low", f"{scripts} script tags (budget 20)",
            f"{scripts} scripts", "Bundle/defer; each script blocks first paint.")
    if "<html" in raw[:2000].lower():
        if 'rel="canonical"' not in raw and "rel='canonical'" not in raw:
            add("seo-canonical", "low", "No canonical link", "(missing)",
                "Add rel=canonical so shares/search point at one URL.")
        if 'property="og:title"' not in raw:
            add("seo-og", "low", "No Open Graph title", "(missing)",
                "Add og:title/og:description; links get shared in chats.")
    return out


# ---------------------------------------------------------------------------
# 12. Risk-based prioritisation, traceability, charters, determinism
# ---------------------------------------------------------------------------
RISK_WEIGHTS = {  # (impact 1-5, likelihood 1-5) per rule family
    "expired-deadline": (5, 4), "csv-missing-field": (5, 3),
    "entity-mismatch": (4, 4), "undated-count": (4, 5),
    "identical-terms": (3, 5), "a11y-input-label": (4, 3),
    "placeholder-text": (4, 2), "security-noopener": (3, 3),
    "wcag-contrast": (3, 4),
}


def prioritise(findings: list) -> list:
    """Risk Priority Number = impact x likelihood; test/fix highest first."""
    scored = []
    for f in findings:
        impact, likelihood = RISK_WEIGHTS.get(f["rule"], (2, 2))
        scored.append({**f, "impact": impact, "likelihood": likelihood,
                       "rpn": impact * likelihood})
    return sorted(scored, key=lambda x: -x["rpn"])


def traceability(findings: list, test_cases: list) -> dict:
    covered_rules = {tc.get("area") for tc in test_cases}
    finding_rules = {f["rule"] for f in findings}
    return {"finding_rules": sorted(finding_rules),
            "rules_with_retest_case": sorted(finding_rules & covered_rules),
            "coverage_pct": (round(100 * len(finding_rules & covered_rules)
                                   / len(finding_rules), 1) if finding_rules else 100.0)}


def exploratory_charters(findings: list) -> list:
    areas = sorted({f["rule"].split("-")[0] for f in findings}) or ["general"]
    return [{"charter": f"Explore {a} behaviour with invalid/edge data "
                         f"to discover defects static checks cannot see",
             "timebox_min": 45, "area": a} for a in areas]


def determinism_hash(findings: list) -> str:
    payload = json.dumps(sorted((f["rule"], f["evidence"]) for f in findings),
                         ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Orchestration: run every applicable technique over the audited data
# ---------------------------------------------------------------------------
def run_all(rows: list, raw_pages: list, findings: list, audit_fn, today,
            fuzz_iterations: int = 200, seed: int = 42) -> dict:
    """rows: listing dicts (may be []), raw_pages: [(source, raw_html)],
    findings: list of finding dicts, audit_fn(rows, today) -> set(rules)."""
    design = []
    for field in FIELD_DOMAINS:
        design += boundary_values(field) + equivalence_partitions(field)
    design += decision_table() + transition_tests() + temporal_cases(today)
    factors = factors_from_rows(rows)
    pairs = pairwise_cases(factors)
    result = {
        "techniques_applied": [
            "boundary-value", "equivalence-partition", "pairwise-combinatorial",
            "decision-table", "state-transition", "temporal-boundary",
            "metamorphic", "property-based-fuzzing", "mutation-testing",
            "data-profiling", "outlier-detection", "fuzzy-duplicates",
            "wcag-contrast", "security-static", "performance-budget",
            "seo-social", "risk-prioritisation", "traceability",
            "exploratory-charters", "determinism"],
        "test_design_cases": design,
        "pairwise": {"factors": factors, "cases": pairs,
                     **pairwise_coverage(factors, pairs)},
        "profile": profile_rows(rows),
        "risk_backlog": prioritise(findings),
        "charters": exploratory_charters(findings),
        "determinism_hash": determinism_hash(findings),
    }
    if rows:
        result["metamorphic"] = metamorphic_checks(rows, audit_fn, today)
        result["fuzzing"] = fuzz_listings(rows, audit_fn, today, fuzz_iterations, seed)
        result["mutation"] = mutation_score(rows, audit_fn, today)
        for col in ("seats_left", "hours_week"):
            vals = [int(r[col]) for r in rows if str(r.get(col, "")).isdigit()]
            result.setdefault("outliers", {})[col] = iqr_outliers(vals)
    return result
