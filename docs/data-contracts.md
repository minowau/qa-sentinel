# Data contracts

A contract is plain JSON: a name plus expectations. Each expectation is
checked against every row and reported with evidence.

| Type | Fields | Fails when |
|---|---|---|
| `not_null` | column | any null/empty value |
| `unique` | column | any duplicated value |
| `in_set` | column, values | a value outside the allowed set |
| `between` | column, min, max | a numeric value outside the range |
| `regex` | column, pattern | a value not fully matching |
| `row_count_between` | min, max | row count outside the range |
| `freshness` | column, max_age_days | newest date older than the limit |
| `referential` | column, reference_values | orphan values with no reference |

Run: `python3 qa_data.py data.csv --contract contract.json --fail-on-fail`
