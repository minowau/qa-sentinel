#!/usr/bin/env python3
"""QA Sentinel — a small, dependency-free QA/data-quality checker.

Built for the Brotherhood Team QA & Data Intern practical (Jan 2027).
It audits what an applicant actually sees and flags claims that are
unverifiable, inconsistent, or inaccessible — before a human has to.

Inputs (mix freely):
  * a public URL          qa_sentinel.py https://example.org
  * a saved HTML page     qa_sentinel.py page.html
  * a text snapshot       qa_sentinel.py snapshot.txt
  * a listings CSV        qa_sentinel.py listings.csv

Outputs: a console summary plus, with --out DIR, report.html (dashboard),
findings.json, defects.csv and test_cases.csv (auto-generated retest cases).
Exit code is non-zero when a finding meets --fail-on (default: high),
so it can gate a publish/deploy step in CI.

No third-party packages. Python 3.9+.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser

try:
    import qa_techniques as qt
except ImportError:  # single-file use still works without the engine
    qt = None

SEVERITIES = ["info", "low", "medium", "high", "critical"]


@dataclass
class Finding:
    rule: str
    severity: str
    title: str
    evidence: str
    source: str
    fix: str

    @property
    def rank(self) -> int:
        return SEVERITIES.index(self.severity)


@dataclass
class Report:
    generated_at: str
    sources: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    checks_run: int = 0
    listing_rows: list = field(default_factory=list)
    raw_pages: list = field(default_factory=list)
    techniques: dict = field(default_factory=dict)

    def add(self, *args, **kwargs):
        self.findings.append(Finding(*args, **kwargs))

    def summary(self) -> dict:
        counts = Counter(f.severity for f in self.findings)
        return {s: counts.get(s, 0) for s in SEVERITIES}


# --------------------------------------------------------------------------
# HTML parsing
# --------------------------------------------------------------------------
class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.title = ""
        self._in_title = False
        self.meta = {}
        self.headings = []          # (level, text)
        self._heading = None
        self.images = []            # (src, alt or None)
        self.links = []             # (href, text)
        self._link = None
        self.buttons = []           # text/aria-label
        self._button = None
        self.inputs = []            # attrs dict
        self.label_fors = set()
        self.ids = []
        self.text_parts = []
        self._skip = 0              # inside script/style

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = a.get("name") or a.get("property")
            if key:
                self.meta[key.lower()] = a.get("content", "")
        elif re.fullmatch(r"h[1-6]", tag):
            self._heading = [int(tag[1]), ""]
        elif tag == "img":
            self.images.append((a.get("src", ""), a.get("alt")))
        elif tag == "a":
            self._link = [a.get("href"), ""]
        elif tag == "button":
            self._button = [a.get("aria-label", ""), ""]
        elif tag in ("input", "select", "textarea"):
            if a.get("type", "").lower() not in ("hidden", "submit", "button"):
                self.inputs.append(a)
        elif tag == "label" and a.get("for"):
            self.label_fors.add(a["for"])

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif re.fullmatch(r"h[1-6]", tag) and self._heading:
            self.headings.append((self._heading[0], self._heading[1].strip()))
            self._heading = None
        elif tag == "a" and self._link is not None:
            self.links.append((self._link[0], self._link[1].strip()))
            self._link = None
        elif tag == "button" and self._button is not None:
            self.buttons.append((self._button[0] or self._button[1]).strip())
            self._button = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        if self._heading is not None:
            self._heading[1] += data
        if self._link is not None:
            self._link[1] += data
        if self._button is not None:
            self._button[1] += data
        if data.strip():
            self.text_parts.append(data.strip())

    @property
    def text(self) -> str:
        return "\n".join(self.text_parts)


# --------------------------------------------------------------------------
# Content rules (shared by HTML pages and text snapshots)
# --------------------------------------------------------------------------
COUNT_RE = re.compile(
    r"\b(\d[\d,]*)\s+(open roles|roles|members|applications|interns|opportunities)\b", re.I)
AS_OF_RE = re.compile(r"\b(as of|updated|last updated|on \d{1,2} \w{3,9} \d{4})\b", re.I)
SINGULAR_RE = re.compile(r"\b1\s+(posts|members|roles|seats|ventures|applications|opportunities)\b", re.I)
PLACEHOLDER_RE = re.compile(r"\b(lorem ipsum|todo|tbd|xxx+|placeholder|coming soon\.\.\.)\b", re.I)
APPLY_BY_RE = re.compile(
    r"apply by\s+(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{4})", re.I)
MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def check_content(text: str, source: str, rep: Report, today: dt.date):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    rep.checks_run += 1
    for ln in lines:
        for m in COUNT_RE.finditer(ln):
            if not AS_OF_RE.search(ln):
                rep.add("undated-count", "medium",
                        "Public count published with no as-of date",
                        ln[:140], source,
                        "Render the count from data with an 'as of <date>' stamp, "
                        "or drop the number. An undated count cannot be verified "
                        "and silently goes stale.")
    rep.checks_run += 1
    for m in SINGULAR_RE.finditer(text):
        rep.add("singular-grammar", "low",
                "Singular count with plural noun",
                m.group(0), source,
                "Pluralise by count in the template (1 post / 2 posts). "
                "Small, but it is the kind of detail applicants read as care.")
    rep.checks_run += 1
    for m in PLACEHOLDER_RE.finditer(text):
        rep.add("placeholder-text", "high",
                "Placeholder text on a public page",
                m.group(0), source,
                "Remove or replace before publish; add this rule to the publish gate.")
    rep.checks_run += 1
    for m in APPLY_BY_RE.finditer(text):
        try:
            deadline = dt.date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
        except ValueError:
            continue
        if deadline < today:
            rep.add("expired-deadline", "high",
                    "Listing deadline already passed but still published",
                    m.group(0), source,
                    "Auto-unpublish or archive listings the day after the deadline.")
    # Repeated identical commercial terms across many cards reads as
    # template defaults rather than verified per-role terms.
    rep.checks_run += 1
    stipends = re.findall(r"₹\s?[\d,]+\s*(?:to|–|-)\s*₹?\s?[\d,]+", text)
    if len(stipends) >= 4 and len(set(stipends)) == 1:
        rep.add("identical-terms", "medium",
                f"All {len(stipends)} listings show identical stipend",
                stipends[0], source,
                "Verify each role's terms individually, or state plainly that "
                "terms are cohort-standard. Identical terms read as defaults.")
    seats = re.findall(r"seats left:\s*(\d+)", text, re.I)
    if len(seats) >= 4 and len(set(seats)) == 1:
        rep.add("identical-terms", "low",
                f"All {len(seats)} listings show identical seats left ({seats[0]})",
                f"Seats left: {seats[0]} × {len(seats)}", source,
                "Drive seats-left from the application store so it moves as "
                "seats fill; a frozen number is not information.")


# --------------------------------------------------------------------------
# HTML structure / accessibility rules
# --------------------------------------------------------------------------
def check_html(page: PageParser, source: str, rep: Report):
    def rule(name, sev, title, evidence, fix):
        rep.checks_run += 1
        rep.add(name, sev, title, evidence, source, fix)

    rep.checks_run += 1
    if not page.lang:
        rep.add("a11y-lang", "medium", "<html> has no lang attribute",
                "<html>", source, "Set lang=\"en\" so screen readers use the right voice.")
    rep.checks_run += 1
    if not page.title.strip():
        rep.add("seo-title", "high", "Page has no <title>", "(empty)", source,
                "Every public page needs a unique, descriptive title.")
    rep.checks_run += 1
    if not page.meta.get("description"):
        rep.add("seo-description", "low", "No meta description", "(missing)", source,
                "Add a one-line description; it is what search results and shares show.")
    rep.checks_run += 1
    if not page.meta.get("viewport"):
        rep.add("responsive-viewport", "medium", "No viewport meta tag", "(missing)", source,
                "Without it the page will not scale on phones.")
    h1s = [t for lvl, t in page.headings if lvl == 1]
    rep.checks_run += 1
    if len(h1s) != 1:
        rep.add("heading-h1", "medium", f"Page has {len(h1s)} <h1> elements",
                "; ".join(h1s) or "(none)", source,
                "Exactly one h1 per page; it is the page's name for assistive tech.")
    rep.checks_run += 1
    prev = 0
    for lvl, txt in page.headings:
        if prev and lvl > prev + 1:
            rep.add("heading-order", "low", "Heading level skipped",
                    f"h{prev} → h{lvl}: {txt[:60]}", source,
                    "Do not skip heading levels; structure is navigation for some users.")
            break
        prev = lvl
    rep.checks_run += 1
    for src, alt in page.images:
        if alt is None:
            rep.add("a11y-img-alt", "medium", "Image with no alt attribute",
                    src[:100] or "(no src)", source,
                    "Describe the image, or alt=\"\" if purely decorative.")
    rep.checks_run += 1
    for href, txt in page.links:
        if href in (None, "", "#") or (href or "").lower().startswith("javascript:"):
            rep.add("dead-link", "medium", "Link with no real destination",
                    f"{txt[:60] or '(no text)'} → {href!r}", source,
                    "Point it somewhere real or make it a button.")
        elif not txt:
            rep.add("a11y-link-text", "medium", "Link with no accessible text",
                    href[:100], source,
                    "Give the link text (or aria-label) that says where it goes.")
    rep.checks_run += 1
    for name in page.buttons:
        if not name:
            rep.add("a11y-button-name", "medium", "Button with no accessible name",
                    "<button></button>", source,
                    "Label every button; icon-only buttons need aria-label.")
    rep.checks_run += 1
    for a in page.inputs:
        labelled = (a.get("id") in page.label_fors or a.get("aria-label")
                    or a.get("aria-labelledby") or a.get("title"))
        if not labelled:
            rep.add("a11y-input-label", "high", "Form input with no label",
                    f"<input type={a.get('type', 'text')} name={a.get('name', '?')}>",
                    source,
                    "Associate a <label for=...> or aria-label. Placeholder is not a label.")
    rep.checks_run += 1
    dupes = [i for i, c in Counter(page.ids).items() if c > 1]
    for d in dupes:
        rep.add("duplicate-id", "medium", "Duplicate id attribute", f'id="{d}"', source,
                "Ids must be unique; duplicates break labels, anchors and tests.")


# --------------------------------------------------------------------------
# Listings CSV rules
# --------------------------------------------------------------------------
REQUIRED = ["title", "venture", "operating_entity", "stipend_inr_month",
            "location", "duration", "hours_week", "seats_left", "apply_by"]


def check_listings(rows: list, source: str, rep: Report, today: dt.date):
    if not rows:
        rep.add("csv-empty", "high", "Listings file has no rows", source, source,
                "Check the export; an empty feed would publish an empty board.")
        return
    rep.checks_run += 1
    missing_cols = [c for c in REQUIRED if c not in rows[0]]
    for c in missing_cols:
        rep.add("csv-schema", "high", f"Required column missing: {c}", c, source,
                "Fix the export schema before publish.")
    titles = Counter((r.get("title") or "").strip().lower() for r in rows)
    for r in rows:
        title = (r.get("title") or "?").strip()
        rep.checks_run += 1
        for c in REQUIRED:
            if c in r and not str(r[c]).strip():
                rep.add("csv-missing-field", "high",
                        f"Listing missing required field: {c}", title, source,
                        "A listing must not publish without entity, compensation, "
                        "hours, seats and deadline.")
        if titles[title.lower()] > 1:
            rep.add("csv-duplicate", "medium", "Duplicate listing title", title, source,
                    "Deduplicate, or differentiate the roles.")
            titles[title.lower()] = 0  # report once
        try:
            if int(r.get("seats_left", 1)) <= 0:
                rep.add("csv-seats", "medium", "Listing published with no seats left",
                        f"{title}: seats_left={r.get('seats_left')}", source,
                        "Close the listing when seats fill.")
        except (TypeError, ValueError):
            rep.add("csv-seats", "medium", "seats_left is not a number",
                    f"{title}: {r.get('seats_left')!r}", source, "Store seats as an integer.")
        raw = (r.get("apply_by") or "").strip()
        try:
            if dt.date.fromisoformat(raw) < today:
                rep.add("expired-deadline", "high",
                        "Listing deadline already passed but still published",
                        f"{title}: apply_by={raw}", source,
                        "Auto-archive after the deadline.")
        except ValueError:
            if raw:
                rep.add("csv-date", "medium", "apply_by is not an ISO date",
                        f"{title}: {raw!r}", source, "Use YYYY-MM-DD so it can be validated.")
        venture = (r.get("venture") or "").lower()
        entity = (r.get("operating_entity") or "").lower()
        venture_words = {w for w in re.findall(r"[a-z]+", venture)
                         if w not in ("brotherhood", "media", "studios")}
        if venture_words and not any(w in entity for w in venture_words):
            rep.add("entity-mismatch", "medium",
                    "Operating entity does not obviously match the venture",
                    f"{title}: {r.get('venture')} → operated by {r.get('operating_entity')}",
                    source,
                    "If the mapping is correct, explain it on the card; applicants "
                    "should not have to guess who employs them.")
    if len(rows) >= 4:
        rep.checks_run += 1
        for col in ("stipend_inr_month", "hours_week", "seats_left", "apply_by"):
            vals = {str(r.get(col, "")).strip() for r in rows}
            if len(vals) == 1 and vals != {""}:
                rep.add("identical-terms", "medium",
                        f"All {len(rows)} listings share identical {col}",
                        f"{col} = {vals.pop()}", source,
                        "Verify per role, or label as cohort-standard terms.")


# --------------------------------------------------------------------------
# Loading inputs
# --------------------------------------------------------------------------
def load(target: str) -> tuple:
    """Return (kind, content). kind: html | text | csv"""
    if re.match(r"https?://", target):
        req = urllib.request.Request(target, headers={"User-Agent": "qa-sentinel/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 (user-supplied URL)
            body = resp.read().decode(resp.headers.get_content_charset() or "utf-8",
                                      errors="replace")
        return ("html" if "<html" in body[:2000].lower() else "text"), body
    with open(target, encoding="utf-8", errors="replace") as fh:
        body = fh.read()
    if target.lower().endswith(".csv"):
        return "csv", body
    return ("html" if "<html" in body[:2000].lower() else "text"), body


def audit(targets: list, today: dt.date | None = None) -> Report:
    today = today or dt.date.today()
    rep = Report(generated_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    for target in targets:
        kind, body = load(target)
        rep.sources.append({"target": target, "kind": kind})
        if kind == "html":
            page = PageParser()
            page.feed(body)
            check_html(page, target, rep)
            check_content(page.text, target, rep, today)
            rep.raw_pages.append((target, body))
            if qt:
                rep.checks_run += 1
                for f in qt.check_html_deep(body, target):
                    rep.add(f["rule"], f["severity"], f["title"],
                            f["evidence"], f["source"], f["fix"])
        elif kind == "csv":
            rows = list(csv.DictReader(body.splitlines()))
            rep.listing_rows += rows
            check_listings(rows, target, rep, today)
            if qt:
                rep.checks_run += 2
                for f in qt.check_field_domains(rows, target) + \
                        qt.fuzzy_duplicates(rows, target):
                    rep.add(f["rule"], f["severity"], f["title"],
                            f["evidence"], f["source"], f["fix"])
        else:
            check_content(body, target, rep, today)
    rep.findings.sort(key=lambda f: -f.rank)
    return rep


# --------------------------------------------------------------------------
# Outputs
# --------------------------------------------------------------------------
def write_outputs(rep: Report, outdir: str):
    os.makedirs(outdir, exist_ok=True)
    data = {"generated_at": rep.generated_at, "sources": rep.sources,
            "checks_run": rep.checks_run, "summary": rep.summary(),
            "findings": [asdict(f) for f in rep.findings]}
    with open(os.path.join(outdir, "findings.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    with open(os.path.join(outdir, "defects.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["defect_id", "rule", "severity", "title", "evidence", "source", "fix", "status"])
        for i, f in enumerate(rep.findings, 1):
            w.writerow([f"DEF-{i:02d}", f.rule, f.severity, f.title, f.evidence,
                        f.source, f.fix, "Open"])
    with open(os.path.join(outdir, "test_cases.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["test_id", "area", "steps", "expected", "actual", "result",
                    "severity", "evidence", "retest_status"])
        for i, f in enumerate(rep.findings, 1):
            w.writerow([f"TC-{i:02d}", f.rule, f"Re-run QA Sentinel on {f.source}",
                        "No finding for this rule", f.title, "Fail", f.severity,
                        f.evidence, "Not retested"])
        w.writerow([f"TC-{len(rep.findings) + 1:02d}", "regression",
                    "Re-run QA Sentinel on all sources", "Zero findings at/above gate",
                    f"{len(rep.findings)} findings", "Fail" if rep.findings else "Pass",
                    "", rep.generated_at, "Not retested"])
    if rep.techniques:
        with open(os.path.join(outdir, "techniques.json"), "w", encoding="utf-8") as fh:
            json.dump(rep.techniques, fh, indent=2, ensure_ascii=False, default=str)
        with open(os.path.join(outdir, "test_design.csv"), "w", newline="",
                  encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["technique", "detail", "expected"])
            for c in rep.techniques.get("test_design_cases", []):
                detail = ", ".join(f"{k}={v}" for k, v in c.items()
                                   if k not in ("technique", "expected"))
                w.writerow([c.get("technique", ""), detail, c.get("expected", "")])
            for c in rep.techniques.get("pairwise", {}).get("cases", []):
                w.writerow(["pairwise-combinatorial",
                            ", ".join(f"{k}={v}" for k, v in c.items()),
                            "pair covered"])
    with open(os.path.join(outdir, "report.html"), "w", encoding="utf-8") as fh:
        fh.write(render_html(rep))


def render_html(rep: Report) -> str:
    s = rep.summary()
    colour = {"critical": "#7f1d1d", "high": "#c62828", "medium": "#ef6c00",
              "low": "#f9a825", "info": "#607d8b"}
    cards = "".join(
        f'<div class="card"><b style="color:{colour[k]}">{s[k]}</b><span>{k}</span></div>'
        for k in reversed(SEVERITIES))
    rows = "".join(
        f"<tr><td><span class='sev' style='background:{colour[f.severity]}'>"
        f"{f.severity}</span></td><td>{html.escape(f.title)}<br>"
        f"<code>{html.escape(f.evidence)}</code></td>"
        f"<td>{html.escape(f.fix)}</td><td>{html.escape(f.source)}</td></tr>"
        for f in rep.findings) or "<tr><td colspan=4>No findings. 🎉</td></tr>"
    sources = ", ".join(html.escape(x["target"]) for x in rep.sources)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>QA Sentinel report</title><style>
body{{font-family:system-ui,sans-serif;margin:2rem;color:#1a1a2e;background:#fafafa}}
.cards{{display:flex;gap:1rem;flex-wrap:wrap}}.card{{background:#fff;border:1px solid #ddd;
border-radius:12px;padding:1rem 1.4rem;text-align:center}}.card b{{font-size:2rem;display:block}}
table{{border-collapse:collapse;width:100%;background:#fff;margin-top:1rem}}
td,th{{border:1px solid #e0e0e0;padding:.6rem;text-align:left;vertical-align:top}}
.sev{{color:#fff;padding:.15rem .5rem;border-radius:999px;font-size:.8rem;text-transform:uppercase}}
code{{color:#555;font-size:.85rem}}</style></head><body>
<h1>🛡️ QA Sentinel report</h1>
<p>{rep.generated_at} · {rep.checks_run} checks · sources: {sources}</p>
<div class="cards">{cards}</div>
<table><tr><th>Severity</th><th>Finding</th><th>Fix</th><th>Source</th></tr>{rows}</table>
<p>Generated by QA Sentinel — every finding is reproducible by re-running the tool.</p>
</body></html>"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="QA Sentinel: audit public pages & listing data.")
    ap.add_argument("targets", nargs="+", help="URL, .html, .txt snapshot, or listings .csv")
    ap.add_argument("--out", help="directory for report.html / findings.json / CSVs")
    ap.add_argument("--fail-on", default="high", choices=SEVERITIES,
                    help="exit non-zero at/above this severity (CI gate)")
    ap.add_argument("--techniques", action="store_true",
                    help="run the full QA techniques engine (BVA, pairwise, "
                         "decision table, state transitions, metamorphic, "
                         "fuzzing, mutation, profiling, risk, traceability)")
    ap.add_argument("--fuzz", type=int, default=200,
                    help="property-based fuzz iterations (with --techniques)")
    ap.add_argument("--seed", type=int, default=42, help="fuzz seed (reproducible)")
    ap.add_argument("--diff", metavar="BASELINE",
                    help="differential regression vs a baseline snapshot file")
    args = ap.parse_args(argv)
    rep = audit(args.targets)
    if args.diff and qt:
        with open(args.diff, encoding="utf-8", errors="replace") as fh:
            baseline = fh.read()
        current = "\n".join(open(t, encoding="utf-8", errors="replace").read()
                             for t in args.targets if not re.match(r"https?://", t))
        d = qt.diff_snapshots(baseline, current)
        for c in d["changed"]:
            rep.add("snapshot-drift", "medium",
                    "Public count changed since baseline snapshot",
                    f"{c['claim']}: {c['before']} -> {c['after']}", args.diff,
                    "Date-stamp public counts so drift is verifiable, not silent.")
        rep.findings.sort(key=lambda f: -f.rank)
    if args.techniques and qt:
        def _rules(rows, today):
            r = Report(generated_at="t")
            check_listings(rows, "techniques", r, today)
            return {f.rule for f in r.findings}
        rep.techniques = qt.run_all(
            rep.listing_rows, rep.raw_pages,
            [asdict(f) for f in rep.findings], _rules, dt.date.today(),
            fuzz_iterations=args.fuzz, seed=args.seed)
        pw = rep.techniques["pairwise"]
        print(f"Techniques: {len(rep.techniques['techniques_applied'])} applied · "
              f"{len(rep.techniques['test_design_cases'])} designed cases · "
              f"pairwise {pw['pairwise_cases']} cases cover {pw['coverage_pct']}% "
              f"of pairs (vs {pw['full_cartesian_cases']} cartesian)")
        if "mutation" in rep.techniques:
            m = rep.techniques["mutation"]
            print(f"  mutation score {m['score_pct']}% ({m['killed']}/{m['mutants']} killed) · "
                  f"fuzz {rep.techniques['fuzzing']['iterations']} iters, "
                  f"{rep.techniques['fuzzing']['crashes']} crashes · "
                  f"metamorphic {sum(x['passed'] for x in rep.techniques['metamorphic'])}/"
                  f"{len(rep.techniques['metamorphic'])} passed")
    s = rep.summary()
    print(f"QA Sentinel · {rep.checks_run} checks · "
          + " · ".join(f"{k}={s[k]}" for k in reversed(SEVERITIES) if s[k])
          + ("" if rep.findings else " · no findings 🎉"))
    for f in rep.findings:
        print(f"  [{f.severity.upper():8}] {f.title} — {f.evidence}")
    if args.out:
        write_outputs(rep, args.out)
        print(f"Report written to {args.out}/ (report.html, findings.json, defects.csv, test_cases.csv)")
    gate = SEVERITIES.index(args.fail_on)
    return 1 if any(f.rank >= gate for f in rep.findings) else 0


if __name__ == "__main__":
    sys.exit(main())
