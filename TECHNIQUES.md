# QA Sentinel — techniques map

Every technique below is implemented in `qa_techniques.py`, exercised by
`test_qa_techniques.py`, and run with:

```bash
python3 qa_sentinel.py examples/brotherhood-homepage-snapshot.txt \
                       examples/brotherhood-listings.csv \
                       --techniques --out reports
# differential regression against yesterday's snapshot:
python3 qa_sentinel.py examples/brotherhood-homepage-snapshot.txt \
                       --diff examples/yesterday-snapshot.txt
```

## Test design (generated, not hand-waved)
| Technique | What it does here | Output |
|---|---|---|
| Boundary-value analysis | 3-point BVA (min−1/min/min+1 … max+1) for seats, hours, stipend domains | `test_design.csv` |
| Equivalence partitioning | valid / below / above / empty / non-numeric partitions per field | `test_design.csv` |
| Pairwise combinatorial | greedy covering array over venture×location×device×auth; 100% pair coverage in 6 cases vs 16 cartesian on the real listings | `techniques.json`, `test_design.csv` |
| Decision table | all 16 publishability condition combinations → publish / publish-with-note / block | `test_design.csv` |
| State-transition | listing lifecycle draft→published→closed→archived, all 16 transitions, invalid ones rejected | `test_design.csv` |
| Temporal boundary | deadline yesterday/today/tomorrow/far-future | `test_design.csv` |
| Exploratory charters | 45-min charters generated from the riskiest finding areas | `techniques.json` |

## Test execution (the checker testing itself)
| Technique | Result on real Brotherhood data (28 Dec 2026) |
|---|---|
| Metamorphic testing | 3/3 relations hold (row-order invariance, whitespace invariance, duplicate-injection detection) — no oracle needed |
| Property-based fuzzing | 200 seeded mutations (blank fields, unicode, script injection, huge stipends…), 0 crashes, fully deterministic |
| Mutation testing | 7/7 data mutants killed (100% mutation score): expired deadline, zero seats, blank entity/stipend, non-numeric seats, bad date, duplicate |
| Differential regression | snapshot diff catches the members count moving 386 → 387 with no date stamp |
| Determinism | findings hash recorded per run; same input → same hash |

## Analysis
Data profiling (nulls/distinct/min/max/mean per column), IQR outlier
detection, fuzzy near-duplicate titles via Levenshtein similarity,
risk-based prioritisation (RPN = impact × likelihood backlog),
traceability (finding rule → retest case coverage).

## Static audits (beyond structure)
WCAG contrast ratios computed from inline colours (AA 4.5:1), positive
tabindex, aria-hidden focusables, `target=_blank` without noopener,
mixed http content, inline handlers, page-weight/script-count budgets,
canonical + Open Graph meta.

## Honest limits
Static analysis only: no JS rendering, live form submission, responsive or
keyboard testing — those are the manual/exploratory charters in the plan.
Pairwise factors are only as rich as the data: the featured listings are so
uniform that venture/location barely vary, which is itself a finding.
