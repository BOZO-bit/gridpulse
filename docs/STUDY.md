# Study guide: own GridPulse before it goes on the resume

Rule: GridPulse goes on the resume once you can answer every question below without notes.

## Reading order (about 2 hours)

1. `gridpulse/store.py`: why the pipeline talks to a "Store" and never to a disk or S3 directly.
2. `gridpulse/ingest.py` → `transform.py`: raw vs clean, and why raw is kept exactly as received.
3. `gridpulse/quality.py`: read each SQL check aloud and say what it would catch.
4. `gridpulse/pipeline.py`: follow one day from start to finish, including the quarantine branch.
5. `gridpulse/events.py`: what a START/COMPLETE pair is and what `Step.write` audits.
6. `gridpulse/conformance.py`: the 6 rules at the top of the file.
7. `gridpulse/parity.py`: why Parquet is compared by content, not bytes.
8. `tests/`: each test is one claim the project makes. Break the code on purpose and watch a test fail.

## Do these by hand

- Run `python -m gridpulse run --profile onprem --day 2026-11-08`, then open `data/onprem/events/` and read the files.
- Edit `reference/stations.csv` (add a site), run `promote-stations`, and find the audit event with the diff.
- Overwrite a serving file by hand, then run `conform`. Explain why it is or isn't caught (see Known limits in the README).
- Write one new SQL query on the serving table, e.g. the windiest site per day.

## Questions you should be able to answer

1. What are the three quality dimensions here, and one check for each?
2. What happens to a day that fails a check? Who would notice, and how?
3. What is data lineage? How would you trace a serving row back to its API call?
4. What does OpenLineage require per run, and how does GridPulse prove it complies?
5. Why audit reference-data changes separately from pipeline runs?
6. Why did re-running a day create raw `data_mutation` events but no clean ones? (generationtime_ms)
7. What does the parity check compare, and what would make cloud and on-prem differ in real life?
8. What is moto, and what does it *not* prove about real AWS?
9. What is one weakness of the design, and how would you fix it?
10. Why do wind, temperature and sunlight matter to a company that rates power lines? (Keep it to what you can explain; the sites are city centres, not real line locations.)

## How to describe it honestly

> Built GridPulse, a Python and SQL weather-data pipeline (raw, clean and serving layers on Parquet and DuckDB) with automated data-quality gates, OpenLineage-format lineage, schema-validated audit events, and a parity check that runs the same pipeline on local storage and on the S3 API (emulated with moto). 16 automated tests.

Don't claim: production AWS, Kubernetes, real transmission-line data, or Iceberg until each roadmap item is actually built.
