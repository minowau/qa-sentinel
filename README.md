# 🛡️ QA Sentinel


**Make every public claim machine-checkable.**

QA Sentinel is a comprehensive, **dependency-free** QA and data-quality tool
(Python 3.9+, standard library only) that audits what a user actually sees —
public pages, listing data, and datasets — and flags claims that are
unverifiable, inconsistent, expired, inaccessible, or drifting, **before** a
human finds them.

It combines three engines in one repo:

| Engine | Module | What it does |
|---|---|---|
| 🔍 Page & listing audit | `qa_sentinel.py` | 25+ trust, data-quality, accessibility, structure, security, performance and SEO rules, with a CI publish gate |
| 🧪 QA techniques | `qa_techniques.py` | 20 test-design, execution and analysis techniques — BVA to mutation testing |
| 📊 Data engine | `qa_data.py` | Dataset profiling, JSON data contracts, schema + distribution drift (PSI) |

Every finding carries **severity, exact evidence, source, and a concrete
fix** — and is reproducible by re-running the tool. Rules never accuse;
they ask for verification or labelling.

---

## Quick start

No install needed. Clone and run:

```bash
# Audit a live public page + listing data, with an HTML dashboard
python3 qa_sentinel.py https://www.brotherhood.team listings.csv --out reports

# Offline and reproducible (captured snapshot — what the examples use)
python3 qa_sentinel.py examples/brotherhood-homepage-snapshot.txt \
                       examples/brotherhood-listings.csv --out reports

# CI / publish gate: fail the step on medium-or-worse findings
python3 qa_sentinel.py https://www.brotherhood.team --fail-on medium

# Full QA techniques engine
python3 qa_sentinel.py examples/brotherhood-homepage-snapshot.txt \
                       examples/brotherhood-listings.csv --techniques --out reports

# Differential regression against yesterday's snapshot
python3 qa_sentinel.py examples/brotherhood-homepage-snapshot.txt \
                       --diff examples/yesterday-snapshot.txt

# Data profiling + data contract + drift
python3 qa_data.py examples/brotherhood-listings.csv \
                   --contract examples/data-contract.json --fail-on-fail
python3 qa_data.py current.csv --baseline baseline.csv
```

Or install it:

```bash
pip install .          # provides `qa-sentinel` and `qa-sentinel-data`
```

Outputs (`--out DIR`): `report.html` dashboard, `findings.json`,
`defects.csv` defect register, `test_cases.csv` auto-generated retest
cases; with `--techniques` also `techniques.json` and `test_design.csv`.

---

## 🔍 Page & listing audit — what it checks

**Trust / data quality** — undated public counts ("387 members" with no
as-of date), identical stipend/hours/seats/deadline across every listing
(template-default smell), operating-entity ↔ venture mismatch, expired
deadlines still published, missing required listing fields, duplicate and
fuzzy-duplicate listings, zero-seat listings, out-of-domain field values,
placeholder text, "1 posts" grammar, silent count drift between snapshots.

**Accessibility / structure** — missing `lang`, title, meta description,
viewport; h1 count and heading order; images without `alt`; dead or
text-less links; unnamed buttons; unlabelled form inputs; duplicate ids;
WCAG contrast ratios; positive `tabindex`; `aria-hidden` focusables.

**Security / performance / SEO (static)** — mixed content, missing
`rel="noopener"`, page-weight budgets, canonical link, Open Graph tags.

Exit code is non-zero when a finding meets `--fail-on`, so the audit can
gate a publish/deploy step in CI. A ready-made GitHub Actions workflow is
in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## 🧪 QA techniques engine — 20 techniques

| Family | Techniques |
|---|---|
| Test design | Boundary-value analysis · equivalence partitioning · pairwise combinatorial covering arrays · decision tables · state-transition testing · temporal boundaries · exploratory charters |
| Execution | Metamorphic testing · seeded property-based fuzzing · mutation testing · differential snapshot regression · determinism hashing |
| Analysis | Data profiling · IQR outliers · fuzzy near-duplicates (Levenshtein) · risk-based prioritisation (RPN) · traceability coverage |

Full map with real results: [`TECHNIQUES.md`](TECHNIQUES.md).

## 📊 Data engine — contracts, profiling, drift

* **Profiling** (CSV/JSON): inferred types, completeness, uniqueness,
  numeric distribution with IQR outliers, date ranges, top values,
  exact duplicate rows.
* **Data contracts** — Great-Expectations-style checks in plain JSON:
  `not_null`, `unique`, `in_set`, `between`, `regex`,
  `row_count_between`, `freshness`, `referential`. See
  [`examples/data-contract.json`](examples/data-contract.json).
* **Drift** — schema drift (added / removed / retyped columns) and
  distribution drift via Population Stability Index (PSI), banded
  stable / moderate / major shift.

```json
{
  "name": "public-listings contract",
  "expectations": [
    {"type": "not_null", "column": "operating_entity"},
    {"type": "unique", "column": "title"},
    {"type": "between", "column": "seats_left", "min": 1, "max": 1000},
    {"type": "freshness", "column": "apply_by", "max_age_days": 90}
  ]
}
```

---

## Verified real run

Against a captured snapshot of brotherhood.team and its 6 featured
listings (28 Dec 2026), fully reproducible from `examples/`:

* **15 checks, 11 findings (9 medium, 2 low)** — undated "31 open roles"
  and "387 members" (snapshot diff proves the count moved 386 → 387 with
  no date stamp), identical stipend/hours/seats/deadline on all 6
  listings, Intelligence roles "Operated by Brotherhood Consulting"
  unexplained, "1 posts".
* Techniques: **72 designed test cases**; pairwise **6 cases = 100% pair
  coverage** vs 16 cartesian; **mutation score 100% (7/7 killed)**;
  fuzzing **200 iterations, 0 crashes**, deterministic by seed;
  metamorphic **3/3 passed**.
* Data contract on the same listings: **7/7 expectations pass**, and
  profiling makes the identical-terms smell numeric — `distinct=1` for
  stipend, hours, seats and deadline across all 6 rows.
* Full output committed in [`reports/`](reports/).

## Tests

```bash
python3 -m unittest -v    # 36 tests: rules + techniques + data engine
```

Verified in both directions: a deliberately broken page fixture triggers
12+ rules; a clean page yields **zero findings**, so the tool does not
cry wolf.

## Architecture

```
qa_sentinel.py    CLI + page/listing rules + HTML/JSON/CSV reporting + CI gate
qa_techniques.py  test-design, execution and analysis techniques engine
qa_data.py        profiling, data contracts, schema/distribution drift
examples/         reproducible snapshots, listings, contract, fixtures
reports/          committed output of the verified real run
```

Design principles: **zero dependencies** (runs anywhere Python does),
**evidence over opinion** (every finding quotes the exact text),
**honest limits** (below), **deterministic** (seeded fuzzing, stable
ordering, hashable reports).

## Limitations (honest)

Static analysis only: no JavaScript rendering, no live form submission, no
responsive/keyboard testing — those stay manual/browser tests. Entity
matching is a heuristic that asks for an explanation, not proof of error.
Identical terms may be legitimate cohort standards; the tool asks for
verification or labelling, it does not accuse. PSI bands are the standard
rule of thumb, not a statistical guarantee.

## Roadmap

- [ ] Browser-rendered audits (Playwright) for JS pages, responsive and
      keyboard checks
- [ ] SQL / warehouse expectations (dbt-style) alongside CSV/JSON
- [ ] API contract testing (OpenAPI schema + status/latency budgets)
- [ ] Baseline-and-suppress workflow for legacy findings
- [ ] SARIF output for GitHub code scanning

## Origin & AI disclosure

Built by **Jaswant Prabhas Jupalli** for the Brotherhood Team QA & Data
Intern practical (January 2027), then generalised into this open tool.
Built with AI assistance (Muse) for code and drafting; I directed the
scope, verified every finding against the live public pages, ran the
tests, and I am responsible for every claim here.

## License

[MIT](LICENSE)
