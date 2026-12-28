# Evaluation harness

Hand-labeled examples used to test every prompt change.
Build target: 100-150 examples by end of Phase 1.

## Complete and Update test set (7 Dec 2026)

`complete_update_records.json`: 20 organizations, 10 events and 5 public people,
given as an import would give them. `scripts/complete_update_test_set.py` runs them
(a dry run unless `--spend`; never opens a database), builds the checking workbook
GHUS answers once, and scores every later run against those answers: values right
when written, values found of those that exist, wrong, missed, and cost per record.
