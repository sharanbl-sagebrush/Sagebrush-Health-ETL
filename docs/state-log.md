# SBH_DATA_BANK state log

The dated record of what was built, loaded and decided, moved out of
`CLAUDE.md` on 2026-11-10 so a session does not carry it into every
request. Each entry's reasoning and numbers are in
`docs/decision-record.md`; this is the chronology. New entries go at
the end, one bullet per day or event, as before.

## The state of things

- 21 source specs in `specs/`, every one verified by loading the real extract
  (Cardinal's summary and detail reports are two sources since 2026-10-22, D16;
  the Apexus pricing workbook since 2026-10-23)
- `store/schema.py` generates the layered DDL from the specs: `landed`,
  `typed` and `curated` tables per source plus `meta` and `stg`
  (`python scripts/migrate.py --dry-run` prints it, 277 statements).
  **Applied to `sbh_data_bank` on Azure 2026-10-21**, re-applied 2026-10-22
  after the fifteen empty tables of five changed specs were dropped by
  hand, and again 2026-10-23 for the pricing source, `meta.blob` and
  `meta.spec_check`: 63 layered tables plus `meta` and `stg`. The 19 `raw.*` tables
  that predated the layered decision were never written to and were
  dropped with their schema 2026-11-06 (`scripts/drop_raw.py`, developer:
  "Drop the raw tables"). Re-running the migration is a no-op; it only
  creates what is missing (since 2026-11-04 that includes a column a spec
  gained, added nullable to the live tables) and never alters a column, so
  a spec change to a table with rows is a decision about those rows first
- 539 tests, no database required to run them
- Decided 2026-10-16: the two `voidsign` keys are applied; design defaults
  D1-D11 are recorded in `docs/decision-record.md` and reviewed one source
  at a time in the layer-walk load order, McKesson Purchasing Detail first
- Done 2026-10-20: D1-D6 and D11 are implemented (spec fields, `curate/`,
  audit columns); both McKesson specs declare their event date, coverage and
  vanish scope and their walks are regenerated with the `vanished` outcome
  running. D7 (`datetime` type) waits for the first source that needs it
- Done 2026-10-20: the commit engine (`commit/`) writes a load through the
  layers in one transaction and persists what `curate.rule` decides; replayed
  in memory over the real McKesson files it reproduces the walk exactly
  (7,124 and 6,415 current rows, 11 corrections each)
- Done 2026-10-21: **first real load**. The five McKesson Purchasing Detail
  files committed to `sbh_data_bank` in as-of order: four LOADED, the
  byte-identical copy recorded as `DUPLICATE_FILE`. The database agrees with
  the replay exactly: 7,124 current rows, 11 corrected, extended price
  23,305,296.76, 15 duplicate findings, 0 quarantined, no identity with two
  current rows
- Done 2026-10-22: **the backfill**. `scripts/backfill.py` committed every
  delivery of fourteen sources in as-of order on the batched insert path
  (`--fast`, every parameter declared from the DDL, proved with 276
  read-back checks and 0 mismatches). Zero quarantined, zero conflicts,
  engine counters identical to the dry runs. Results and the two decisions
  it forced (D14 creation stamps outside the hash, D15 declared scale) are
  in `docs/decision-record.md`
- Done 2026-10-22, later: **every source is in Azure**. The five changed
  specs had their empty tables recreated and loaded, the Cardinal summary
  loaded as its own source (D16), and the two new upload folders (May to
  September 2026) went in with them, for all eighteen sources that had
  them: zero refused, zero quarantined, zero conflicts, the six changed
  sources read back and balanced. Three decisions came out of the new
  files: D16, D17 (a file past its quarantine rate is held) and the text
  width rule below. Numbers in `docs/decision-record.md`, "The second load"
- Done 2026-10-22, evening: **the freshness check and the landed-layer
  replay**. `scripts/freshness.py` reads the metadata tables and reports
  STALE, NEVER_LOADED, OPEN_REFUSAL, RUN_FAILED and RUN_UNFINISHED as
  alerts (exit code 1) and open quarantine as a note; its first run found
  one real alert, Monthly Payments with nothing since 2026-07-21.
  `scripts/retype.py` types every loaded file again from `landed` plus the
  recorded header, without the file, and compares line by line with
  `typed` and `stg.quarantine`: over the whole database every line came
  back with the same hash and every control total agreed, which is the
  proof that the landed layer is complete. It reports only; writing the
  rebuilt rows is D18, not yet decided. The two run rows the first
  backfill left open are closed as INTERRUPTED (`scripts/close_runs.py`)
- Done 2026-10-23: **the pricing workbook is a source**
  (`reference.apexus.pricing`, the `apexus` sheet, 45,551 rows loaded, as-of
  from the workbook's modified stamp until it arrives in a dated folder);
  **the acquire step is built** (`acquire/`, `scripts/acquire.py`: mirror
  the upload container into a landing root, record each blob in
  `meta.blob`, run the backfill loop over it) and waits only for a data
  role on the container; **email alerts are built** (`observe/notify.py`,
  `--email` on the freshness check, the acquire pass mails its report)
  and wait only for the SMTP settings and recipients; the freshness check
  gained `SPEC_CHANGED` (a spec edited after its last load, cleared by a
  `retype.py` verdict recorded in `meta.spec_check`) and `NEW_COLUMNS`
  (vendor columns no spec column claims, as a note). The payments versus
  services question is answered (`docs/data-findings.md`, 17)
- 2026-10-23, later: **hosting built and paused**. `Dockerfile` and
  `deploy/deploy.sh` make two scheduled Container Apps jobs (acquire every
  half hour, freshness daily); the registry and environment exist in
  `sbh-data-bank-rg`, the jobs do not. The developer wants the loaded data
  verified against the raw files first (`scripts/verify_load.py`); nothing
  in Azure changes until they say so. **Deployed 2026-11-03** on the
  developer's go: the container role on their account, then both jobs
  from image `fa309ec`, each with its own managed identity; the first
  hand-started acquire run read the container as the job identity and
  found nothing new, the first freshness run mailed its findings and
  exited 1 as designed (`deploy/README.md`). Every Azure change still
  waits for the developer's word. The reconciliation question (can
  Curve Monthly Services be reconciled with WeInfuse dispenses) is
  answered with numbers in `docs/data-findings.md`, 18: yes, on patient
  number, day and HCPCS, with a code crosswalk as the first rule
- 2026-10-23, verified: **the database matches the raw files**
  (`scripts/verify_load.py`, `docs/data-findings.md` 19): 208 files
  loaded, every line count matched, 0 missing, 0 double-current
  identities, 0 quarantined. The in-file duplicates are explained, and
  three of them are rule fixes waiting for D18, led by Monthly Payments'
  key, which needs `transtype`
- 2026-11-03: **the first upload through the container is loaded**. A
  colleague uploaded eighteen files over SFTP (every weekly source for
  09/29 to 11/02 plus Monthly Payments for October); the data role is
  still not granted, so they were mirrored once with the Azure CLI into
  the landing root under a dated folder and committed with the backfill
  loop: 18 LOADED, 0 refused, 0 quarantined, 0 conflicts, 1,300 corrections
  where the pulls overlap, verified against the landed files. The upload
  had no dated folder (the guide now says so), the Cardinal workbook had
  no summary sheet (that source is now the stale one), and three vendors
  added columns (Curve appointments 11, Curve services 1, PRxP 5), kept in
  `extra_cells` and reported as `NEW_COLUMNS`. Alerts went by mail both
  times the check ran; SMTP settings are in `.env`
- Done 2026-11-04: **the write side of the replay is built** (D18,
  `commit/rebuild.py`, `scripts/rebuild.py`). A rebuild types every
  loaded file again from `landed`, replaces the typed rows, runs the
  dedup rule over the whole source in memory and reconciles the live
  curated rows in SQL: kept where the new rule still produces the row,
  otherwise retired as `retyped` and the replacement inserted beside it.
  One transaction per source; refused whole when a line would newly
  quarantine or newly type, a file no longer loads, totals disagree or
  the replay conflicts. Without `--apply` it reports the same counts.
  First use: `transtype` joined the Monthly Payments key, and the plan
  says 41 files, 1,309,804 lines, 0 rehashed, 1,309,804 retired and
  1,309,804 inserted, exactly the prediction. The apply waits for the
  developer's go and runs in Azure as a one-off job execution
  (`scripts/job.sh rebuild <key>`). Queued then: the three Curve money
  columns typed as text (done the same night, below), one key question
  answered without the vendor (ABC, below) and one that turned out to be
  a vendor duplicate (Wellpartner, below). Same day: **the alert
  mail is laid out for people** (`observe/notify.py`): the same
  findings as HTML, one card per finding with a plain label ("Stale
  source", "New vendor columns"), alerts before notes, vendor columns
  as chips; the text part is unchanged and is what the terminal shows
- 2026-11-04, evening: **the sixteen columns three vendors added are
  claimed** (task 4, on the developer's go): Curve appointments eleven,
  Curve services `AllDxCodes`, PRxP five. Each typed from its sampled
  values, none required, so the files loaded before them still bind
  with the columns absent. The migration gained the rule it had claimed
  to have: a spec column missing from a live `landed`, `typed` or
  `curated` table is added, nullable, by a guarded batch per table. The
  rebuild of the three sources (every row rehashes when a column joins
  the hash, and the keyless appointments source changes every identity)
  runs in Azure after the Monthly Payments one; counts in
  `docs/decision-record.md`, "The columns three vendors added"
- 2026-11-04, night: **the ABC item number joins the purchases key**
  (developer: "Go ahead with Abc implementation"). Every within-file
  collision on (account, invoice, ndc) was a line with no NDC, the item
  number separates all of them and never points at two NDCs, so the key
  is unique in every loaded file without asking the vendor. Rebuilt from
  the laptop in 49 s: 5,746 live rows retired as `retyped` and 5,746
  inserted, 0 identities with two current rows, totals equal. The
  Wellpartner pairs are the same invoice written twice (one file,
  adjacent lines, same purchase order and amount, a trailing space in
  the entity name), a question for the vendor and not a key change. The
  same evening **the Monthly Payments rebuild execution failed on the
  database's 32 GB size quota** inside the retire UPDATE and rolled
  back: nothing written. Monthly Payments is 14.4 GB over its three
  layers and a rebuild keeps every retired row, so the quota has to
  grow before the next attempt, an Azure change for the developer
  (`docs/decision-record.md`, "The ABC item number joins the key")
- 2026-11-04, late: **a column type change is the rebuild's job**
  (developer: "Update the curve money column first"). The migration
  never alters a live column, and the 398,440 stored Curve money values
  would not convert in SQL without a second parser, so the rebuild now
  compares the live type of every business column with the spec's,
  nulls and alters the ones that differ in `typed` and `curated`,
  replaces typed from landed as before, and refills every curated row,
  history included, from the rebuilt typed row of its own line (a row
  with no typed line refuses the source). `totpmt`, `totadj` and
  `totref` are currency in the spec; the plan from the laptop: 7 files,
  398,440 lines all rehashed, three columns retyped, 280,707 live rows
  retired and reinserted, 389,897 curated rows refilled. The first
  apply in Azure failed on the size quota again (nothing written): the
  data file was at its 32 GB with 23.9 GB in tables and 8.6 GB still
  held by the persistent version store of the aborted Monthly Payments
  rebuild. **The developer raised the maximum size to 128 GB** ("We can
  increase the db size since its only 14.72 dollars"), and the three
  task-4 rebuilds then ran overnight on image e978868 as one execution:
  appointments 369,404 lines, 358,891 retired and inserted (25 min);
  services 398,440 lines, 280,707 retired and inserted, 389,897 rows
  refilled, the three columns now DECIMAL(38,4) in the catalog (91
  min); PRxP 9,695 lines, 7,692 retired and inserted (44 s). Read back
  2026-11-05: typed rows equal the lines, 0 identities with two current
  rows, and the three money totals of the current rows equal those of
  the retired ones to the cent. **The Monthly Payments rebuild started
  2026-11-05 16:53 UTC** on the enlarged file. The scheduled jobs still
  run c325653: the assistant's `az containerapp job update` was refused
  as a production deploy, so the developer moves them
  (`deploy/README.md`) before the next upload. The storage question is
  measured in `docs/decision-record.md`, "Where the bytes go": page
  compression would take Monthly Payments from 14.4 GB to 5.3,
  columnstore on `landed` further, and the retired rows a rebuild keeps
  are the real multiplier. Compression is parked for now on the
  developer's word, the size being 128 GB
- 2026-11-05: **the pricing source is a snapshot, and reads Apexus's
  own export.** The developer uploaded this quarter's prices as the
  CSV Apexus exports (`inbound/11052026/apexus/`, 52,518 rows, the key
  unique) rather than the analysts' workbook, with the instruction
  that the old quarter must go stale. The spec gained a second variant
  for the export (every column onto a target the sheet already feeds),
  `event_date: as_of`, `coverage: as_of` and `vanish: true`, and both
  stores learned to seed a snapshot's vanish candidates by `as_of`
  (before, only a coverage column could, so a snapshot vanished
  nothing); an ambiguous header under one variant's read settings now
  means "not this variant" instead of a crash. Loaded from the laptop
  after an in-memory replay said the same: 14,903 inserted, 37,615
  corrected, 7,936 vanished, 0 quarantined; the current pricing rows
  are exactly the new file, 52,518 as of 2026-11-05. Same day: the
  three task-4 rebuilds read back clean, the Monthly Payments rebuild
  started on the 128 GB file, both jobs moved to e978868 on the
  developer's word, image e7a5161 (the pricing variant) built and
  waiting for the developer to move them again, and every file under
  the OneDrive "Original Files" folder is read-only, after three
  workbooks were re-saved by Excel while open (same data, different
  bytes; `docs/decision-record.md`, "The pricing source is a snapshot")
- 2026-11-05, evening: **the Monthly Payments rebuild is applied.**
  `transtype` is in the key of the loaded data. The execution on image
  e978868 ran 2 h 40 min on the 128 GB file (16:54 to 19:34 UTC) and
  committed exactly the plan: 41 files, 1,309,804 lines, 0 rehashed,
  1,309,804 live rows retired as `retyped` and 1,309,804 inserted.
  Read back: landed lines, typed rows and current rows all 1,309,804,
  curated 2,619,608 in all, 0 identities with two current rows, and
  the `amount` and `fee` totals of the current rows equal those of the
  retired rows and of `typed` to the cent (194,205,717.26 and
  1,106,575,137.32). Every D18 rebuild queued since 2026-11-04 is now
  in Azure; `docs/decision-record.md`, "The Monthly Payments rebuild
  lands". Both jobs moved to e7a5161 the same evening on the
  developer's word ("Go ahead and move the images yourself"), so the
  half-hourly run reads the Apexus CSV shape from here on. 2026-11-06:
  the older image tags deleted on the developer's word; `latest`
  shared e7a5161's manifest and took it along, so the image was
  rebuilt from the commit's tree and the deploy script now tags each
  build once (`docs/decision-record.md`, "The registry keeps one tag
  per build"). Open: the freshness `NEW_COLUMNS` notes on the three
  task-4 sources persist because a rebuild re-binds the recorded
  header but does not re-record it in `meta.source_file`; fix proposed
- 2026-11-06, later: **the presentation layer exists** (developer:
  readers "want the data first not the audit columns"; "I want it to
  be fast"). SQL Server cannot reorder columns, and rewriting the
  tables would cost a Monthly Payments-sized job for no reader's
  benefit, so `pres` holds two generated views per source over
  `curated`: `pres.<source>` is the current rows with the business
  columns first in spec order and only as-of, file id and line number
  after them, the dedup rule applied; `pres.<source>_history` is every
  version with the ledger columns a reader can use at the end. Views
  hold no data. Applied to Azure the same day (42 views, 277
  statements, all guarded); Power BI connects to `pres` in import
  mode. The 19 empty `raw.*` tables were dropped the same day
  (`docs/decision-record.md`, "The presentation layer")
- 2026-11-06, evening: **the curated layer is verified against the
  staging layers** (developer: "make sure the data is good to use
  before presenting it to the management"). `scripts/verify_layers.py`
  holds every source's curated rows against `landed` and `typed`
  inside the database: line accounting, completeness both ways against
  what the batches recorded, duplicates, the row hash and every
  business column value-equal on the current generation, numeric
  totals reconciled; results to a JSON log, counts and line numbers
  only. Its first run found one defect, in the engine's bookkeeping
  and not in any value: a rebuild left the history rows it keeps in
  place with the hash of the spec that wrote them, so 109,190 Curve
  services and 1,482 PRxP superseded rows carried a stale fingerprint.
  The rebuild now rehashes those rows, counted the same by the plan
  and the apply, and copies every business column with the hash (PRxP
  had 847 superseded rows refilled with its five new columns null);
  the rows already in Azure were repaired on the developer's word
  (`scripts/refresh_history.py`). What a rebuild would have made
  history inside the replay (a line a newer delivery corrected) is not
  written, by D18's design, and the check counts those lines
  separately (PRxP 162). All 21 sources pass; the table is in the
  decision record, "The results, source by source". Same evening: Jay
  answered that Cardinal no longer produces the "Cardinal_Invoice"
  summary report and had been making it by hand from the Invoice
  Review, so `wholesaler.cardinal.invoice_summary` is `discontinued`
  (its 16,004 rows stay; its silence is not an alert; the detail is
  the Cardinal purchase source). Results in `docs/decision-record.md`,
  "Verified for management"
- 2026-11-07: **Curve changed the Monthly Payments export.** The two
  files Jay uploaded 2026-11-06 (05/01 to 09/30 in two pulls, in a
  dated folder) were held by the midnight acquire run with every row
  quarantined: `transmonth` and `postmonth` now arrive as "Jul-26"
  where 41 loaded files wrote "Jul 2026". Jay uploaded the download
  untouched, so the spec declares the hyphenated two-digit-year shape
  beside the two it had (a month name is never ambiguous; nothing
  numeric is admitted; the column stays DATE). The dry run loads the
  held file whole. Loading the two files waits for the developer's
  word: image, jobs, then a load by hand from the laptop copies or a
  re-upload, since a blob with a batch is never fetched again
  (`docs/decision-record.md`, "Curve changed the Monthly Payments
  export"). **Loaded 2026-11-07** by the 01:00 UTC acquire run after
  Jay re-uploaded both files to `inbound/11072026/`: 118,497 and
  109,451 rows, 83,031 inserted, 57,397 unchanged, 87,520 corrected, 0
  conflict, 0 quarantined; Monthly Payments is current through
  2026-09-30 with 1,392,835 current rows. 83,683 of the corrections
  differ only in `dob`, a text column the new export zero-pads, and
  9,054 rows of the Jul-Sep file carry `reference` in scientific
  notation where the old export wrote 15 digits: a vendor defect to
  raise with Curve. Next, in order (also in the assistant's memory):
  close the run row the stopped laptop load left (`close_runs.py`),
  verify Monthly Payments, decide `dob` as a date, let a held file be
  retried daily (`acquire/ledger.py`), re-record headers on rebuild
- 2026-11-09: **after the restart.** The run row is closed and the
  freshness check reports 0 alerts. Monthly Payments `dob` is a `date`
  (developer: "yes DOBs must be date column"; Jay uploads the report as
  it comes, so every vendor shape change is handled in the spec or the
  code): the retype says 43 files, 1,537,752 lines, every line with a
  value rehashed, 0 newly quarantined, totals agree; the rebuild runs in
  Azure on the image built from this commit. The `NEW_COLUMNS` note now
  binds the recorded header against the spec as it is now instead of
  reading the recorded target map, which is the landed layout the
  replay depends on and must not be rewritten; the three stale notes
  cleared with nothing written. The registry holds one tag, the one
  the jobs run (`docs/decision-record.md`, the two 2026-11-09 entries)
- 2026-11-10 to 11: **the `dob` rebuild landed on the second attempt.**
  The first apply was killed at the job's four-hour limit and rolled
  back whole; the database's data IO, not the container, is what it
  waited on (two vCores, read IO at its cap). With the limit at twelve
  hours for the run (back at four since) the second apply wrote the
  plan's counts in 9 h 58 min: 44 files, 1,549,535 typed rows replaced,
  kept 43, retired and inserted 1,404,575, refilled 2,801,942, history
  rehashed 87,520. `dob` is a DATE in `typed`, `curated` and the `pres`
  views (the migration re-created them); both jobs run `50bef75`, the
  only tag in the registry. `verify_layers.py` asks its completeness
  question in stages now (it had passed the one-hour timeout twice) and
  **fails Monthly Payments on history, not on the current rows**:
  64,673 rows superseded as `corrected` on 2026-11-07 sit beside the
  current row of their own line, because under a date those
  corrections never happened and the rebuild made the earlier line
  current again without retiring its old history row. The current
  layer reads back clean (0 double identities, 0 hash or `dob`
  differences). Whether those rows are retired as `retyped` or
  reported as residue is the developer's decision
  (`docs/decision-record.md`, "The `dob` rebuild lands on the second
  attempt"). The 2026-11-11 freshness mail: six sources stale at nine
  days (ABC, Cardinal invoice, PRxP, PharmaForce, both WellPartner),
  none of them in the 2026-11-09 upload
- 2026-11-17: **the stale history is retired and a held file is
  retried daily.** The developer chose to retire the 64,673 rows: the
  rebuild now retires any history row whose line its rule makes
  current (`history_retired`), and `scripts/retire_stale_history.py`
  did the same once for Monthly Payments, exactly 64,673 rows, all
  from the 2026-11-07 load, no live row touched. `acquire/ledger.py`
  counts a blob version as seen only when a batch settled it or for a
  day after its last fetch, so a held or refused file comes back daily
  and a corrected spec is enough to load it; in force once the jobs
  run an image with it. The 2026-11-15 upload loaded on 2026-11-16 (10
  files, all `LOADED`), again without the six sources the freshness
  mail has listed daily since 2026-11-11, now fifteen days stale
  (`docs/decision-record.md`, "A rebuild retires the history its own
  rule undoes")
- 2026-11-17: **six sources are paused.** Jay's upload sheet marks ABC,
  Cardinal invoice review, PRxP, PharmaForce and both WellPartner
  reports "no data" for 11/02 to 11/15: the 340B program is halted,
  for a few months. Their specs say `lifecycle: paused`, which silences
  the stale alert and nothing else; a file that arrives still loads,
  and the freshness check then notes the source delivered so it can be
  made active again (`docs/decision-record.md`, "Six sources are
  paused")
- 2026-11-17: **the CMS ASP crosswalk is loaded.** A 22nd spec,
  `reference.cms.asp_crosswalk`, and a reader for the legacy `.xls`
  CMS publishes it in. October 2026 quarter: 7,402 rows current, 1
  quarantined (a device's barcode number in the NDC column), layer
  check PASS. The layer check now accepts a quarantine the loads
  recorded. The same day the other 20 sources passed the layer check,
  the null-literal scan found 0, and `verify_load.py` found 0 row-count
  mismatches (`docs/decision-record.md`, "The CMS ASP crosswalk is a
  source")
- 2026-11-30: **the Pharmaforce orders detail is a source.** A 23rd
  spec, `tpa.pharmaforce.orders`: the replenishment purchase orders
  Pharmaforce places for each contract pharmacy, and the only
  Pharmaforce report that names the wholesaler account. Two files
  (Fire Mesa, Southington; 01/01/2023 to 11/30/2026) committed by hand
  from `Original Files/11302026`: 7,072 rows current, 0 quarantined,
  `verify_load.py` 0 mismatches. Key `(po_number, ndc)`, unique across
  both files; no vanish; `paused` like the claims, cadence 7. It names
  58 (wholesaler, account) pairs, each one pharmacy and one covered
  entity. Against the purchase views, 48 accounts ($9,739,728.42 at
  all dates; 22 accounts and $3,353,782.92 since 2025-01-01) that
  neither the clinical team's list nor the Wellpartner invoices
  identified now tie to a covered entity. The scheduled jobs do not
  know the spec until the image is rebuilt. The PRxP file delivered
  beside it (`PRXP wholesaler account details.xlsx`) is a contract
  pharmacy registration list with no account column and is not loaded
- 2026-11-30: **CuraScript SD is a source.** A 24th spec,
  `wholesaler.curascript.invoice`, for the Daily Sales Audit Report the
  account manager sent (reporting access had been removed, so Cura was
  never ingested). Two workbooks committed by hand from
  `Original Files/11302026`: 7,370 lines (2024-08-05 to 2026-07-13)
  and 473 (2026-07-14 to 2026-10-08), no invoice in both, 0
  quarantined, $32,782,513.27 invoiced, `verify_load.py` 0 mismatches.
  The first workbook's two sheets hold the same 7,370 lines; the spec
  reads `with Original Doc Numbers`, the sheet both have. Keyless: the
  later shape drops Line Number. The report repeats the header
  `Payment Terms`, which the header index refuses, so `ReadSpec` gains
  `number_repeated_headers` (off by default; on, the second occurrence
  is `Payment Terms (2)` and the spec names it). 17 ship-to accounts,
  among them the three CSD accounts on the clinical team's list
- 2026-12-01: **the 2025 and 2026 crosswalk quarters are loaded, out
  of order, and the layer check fails on them.** Seven quarters
  (January 2025 to July 2026) fetched from cms.gov into
  `Original Files/CMS ASP crosswalk quarters` and committed by hand
  with `--operator-date` the first day of each quarter
  (`as_of_source: operator`). The 2025 files head the NDC column
  `NDC2` and list skin substitutes (HCPCS Q4xxx) by catalogue number,
  9.5% to 15.0% of rows, which quarantine as `NDC_INVALID`; the
  source's `max_quarantine_rate` is 0.20 for that reason. Committed
  after the October 2026 quarter, a pair an old quarter carried and
  October does not came in current (883 rows); `rebuild.py --apply`
  put that right (kept 401, retired 7,884, inserted 7,001, history
  retired 7,001) and the current view is the October 2026 quarter
  again, 7,402 rows. `typed` holds every quarter complete (55,960
  lines over 8 files). OPEN: `verify_layers.py` fails completeness on
  1,714 typed lines whose only curated row the rebuild retired, since
  a rebuild does not write the history a replay would have made. The
  clean state is the source deleted and its eight files committed in
  as-of order, which waits for the developer's word
- 2026-12-01: **the crosswalk is reloaded in as-of order and passes
  the layer check.** On the developer's word the source's rows were
  deleted from every layer (60,720 curated, 55,960 typed, 59,989
  landed, 4,029 quarantined, 9 batches, 8 files) and its eight files
  committed again, January 2025 first and October 2026 last: no late
  row, 7,402 current, 2,912 superseded, `verify_layers.py` PASS,
  `verify_load.py` 0 mismatches. The open item of the entry above is
  closed
- 2026-12-01: **Rosemont's two stores are sources, from the `etl`
  container.** Finance: the wholesaler accounts named Pharma Buddies
  are Rosemont Specialty Pharmacy, which is its own administrator. Its
  workbooks sit in `ETL_Files/Rosemont/processed` (59) and
  `ETL_Files/RosemontLv/processed` (32) of the `etl` container, which
  the developer's Entra login cannot read; they were copied once over
  SFTP with the local user the developer supplied (settings in `.env`)
  into `Original Files/Rosemont etl container`. Two specs with one
  column map, `tpa.rosemont.claims` and `tpa.rosemontlv.claims`, kept
  apart at the developer's word, read the `Detailed Report HIV` sheet:
  4,328 and 4,875 current claims, layer check PASS, one row
  quarantined. The pair is the named exception in
  `test_no_detector_accepts_another_specs_file`: same headers, told
  apart by filename only. New read option `ends_at_blank_row` (off by
  default): five workbooks carry totals and notes under the claims
  after up to 337 empty rows. As-of is the workbook's last-saved
  stamp; the filenames give the cycle as MMDDYY. NOT LOADED: the
  history export `2024-07.db_Rosemont_08082024.xlsx` (fills 2022-12 to
  2024-07, before the audit period), held at 49.5% quarantine because
  its NDCs are numbers with the leading zeros gone; and the other
  sheets of every workbook (generic copays, invoices, wholesaler
  invoices including R&S, inventory on hand), which are laid out by
  hand. OPEN: the covered entity of each store; a standing way to
  fetch from `etl` (a reader role on that container for the job, then
  a second container in the acquire step)
- 2026-12-01: **the entity mapping is a reference source and the
  common event views exist.** `sbh_entity_mapping.xlsx` (dated folder
  `12012026`) loads as `reference.entity.account_map` (217 wholesaler
  accounts) and `reference.entity.location_map` (474 location,
  department and entity values), snapshots with vanish. Three views in
  `store/events.py`, applied last by the migration:
  `pres.event_purchase` (ABC, Cardinal, CuraScript, McKesson Custom
  plus the invoice report for the two accounts Custom does not list),
  `pres.event_claim` (Pharmaforce, WellPartner, PRxP, both Rosemont
  stores) and `pres.event_administration` (WeInfuse administered; the
  buy-and-bill report is a subset of it). Each row carries the mapped
  clinic or site and covered entity; the per-source views are
  unchanged. Checked: row counts equal the sources; purchases
  2025-01-01 to 2026-10-20 are $43,153,559.29, the figure from the
  four sources; McKesson through the view equals the invoice report
  to the cent; the mapped entity equals the vendor's own 340B id on
  every Pharmaforce, WellPartner and McKesson Custom row. Not yet in
  the views: encounters, and quantities in billing units through the
  crosswalk quarter in force
- 2026-12-01: **every one of the 22 sign-off sources replays
  identically** (definition of done, "Behaviour under replay").
  `scripts/replay_twice.py` loads every delivery of a source twice
  into an in-memory store and compares the result with the database
  by row hash. 19 sources passed on 2026-11-17 and equal the database
  exactly. The three large ones ran one at a time on 2026-12-01:
  `ehr.curve.appointments` (362,468 current rows),
  `ehr.curve.monthly_services` (283,490) and
  `finance.monthly_payments` (1,409,407; 49 deliveries, 2 h 11 min).
  Each gives the same state on both passes and the second pass
  refuses every file as a duplicate. They differ from the database
  only by the uploads of 2026-11-22 and 2026-11-29, which the local
  copy of the container does not hold: for Monthly Payments those two
  deliveries are exactly the 13,712 rows found only in the database,
  and 1,409,407 - 715 + 13,712 = 1,422,404. Results are in
  `docs/validation/replay_twice_*.json`. Not replayed: the sources
  added since (crosswalk, Pharmaforce orders, CuraScript, both
  Rosemont stores, the two mapping tables)
- 2026-12-01: **the McKesson invoice report alone is the purchase
  source** (developer: one source, so nothing depends on how two
  reports overlap; closes open question 2). `pres.event_purchase` no
  longer reads the Custom report. Nothing moves: 7,905 McKesson lines,
  $26,024,796.60, and the period total stays $43,153,559.29. What is
  given up is the vendor's own 340B id per line, which only Custom
  carries; the entity now comes from the account map alone (the two
  agreed on every Custom row). The Custom report stays loaded
- 2026-12-02: **the acquire step reads Rosemont's two folders of the
  `etl` container.** That container is the finance team's (developer:
  "dont delete or move any file there ... our automation should just
  read the file and then copy it in our container"). The job's identity
  holds Storage Blob Data Reader on `etl` and reads only
  `ETL_Files/Rosemont/processed` and `ETL_Files/RosemontLv/processed`
  (`SBH_BLOB_EXTRA_CONTAINER`, `SBH_BLOB_EXTRA_PREFIXES`); each file is
  copied to `mirror/etl/<its path>` in our own container (the job now
  holds Storage Blob Data Contributor there) and loaded from the landing
  root like any upload. The listing of our container skips `mirror/`.
  The 2022-2024 history export is left out by name
  (`SBH_BLOB_EXTRA_EXCLUDE`): it holds at 49.5% quarantine and would be
  fetched and refused again every day. The SFTP copy of 2026-12-01 was
  a one-off; the SFTP login is no longer used. First run in Azure
  (image `348ab61`, 2026-12-02 17:24 UTC): 90 files fetched and
  mirrored, 58 + 32 `DUPLICATE_FILE` against the loads of 2026-12-01,
  nothing inserted; the two folders still hold their 59 and 32 files
- 2026-12-02: **every WeInfuse administration has a date of birth.**
  The two exports that cover administrations before March 2026 carry
  none (50,768 of 65,835 rows), which made every patient match on name
  and date of birth fail for 2025. `pres.event_administration` now
  takes it from the patients report through the patient identifier:
  0 rows without one, and the two sources disagree on no patient. The
  developer pulled a fresh patients report from the report builder
  (`Patient Report 2026-12-02T0915.csv`, 1,433 patients, 24 columns
  under table-prefixed headers); it loads as a third variant of
  `dispense.weinfuse.patients`, `report_builder_2026` (1 inserted,
  1,432 corrected). Committed as `354bb99`
- 2026-12-02: **the finance team's Fee Analysis sheet `bb_data` is a
  source** (`finance.fee_analysis.bb_data`, 29 specs). FPCC is a
  federally qualified health centre and its own covered entity; some
  Nevada patients are qualified there, and their infusion drug is
  bought by FPCC, so those purchases are in no wholesaler source of
  ours. The rows with client `Sonani Partners` (1,347 of 2,996) are
  that list: patient, date of birth, qualified date, infusion date,
  NDC, packages, order date, wholesaler, invoice. Keyless snapshot with
  vanish: the workbook is cumulative and a new file is saved each month
  (developer). `include` = 0 marks an order whose drug was never
  administered (28 rows); every row is loaded and the audit leaves
  those out (developer). Loaded from `12022026/2026-10 Fee
  Analysis.xlsx`: 2,996 rows, 0 quarantined, layer check PASS; packages
  (6,841) and the adopted-ASP total (7,058,227.73) equal the workbook.
  Against WeInfuse, on patient + drug + date: 586 list rows match an
  administration on the same day, 74 within seven days, 223 have no
  infusion date, 98 have no administration near the date, 12 patients
  never had that drug, 354 patients are not found. The audit order the
  developer set: an administration on this list is FPCC's first; only
  otherwise is the Athena qualification list consulted. Not built yet
- 2026-12-02: **an administration says whose drug it used.**
  `pres.fpcc_order_match` has one row per order on the FPCC list with
  the Nevada administration it answers, or why it answers none; it
  names no patient. `pres.event_administration` gains `drug_source`,
  decided in the order the developer set: `FPCC` when the list carries
  an order this administration answers, else `340B` when the patient is
  on the Athena qualification list, else `not 340B`; `fpcc_match` says
  how it matched. The rules the developer agreed: same patient (name
  letters and date of birth) and drug (billing code, or NDC); the
  nearest administration within seven days of the list's infusion
  date; an order with no infusion date takes the next administration
  within sixty days of the order; `include` = 0 matches nothing. Of
  the 1,347 list rows: 585 same day, 79 within seven days, 163 by
  order date, 147 with no administration near the date, 9 where the
  patient never had the drug, 338 where the patient is not found, 26
  not counted. The last three groups but one are the list to raise
  with Dr. Raj. An infusion is often several WeInfuse rows, one per
  vial size, so every row of the matched patient, drug and day is
  marked: in the audit period 2,038 Nevada administration rows are
  FPCC's (130,193 billing units). Benlysta, the drug that exposed
  this: 4,968 units are FPCC's, and the 44,112 left are 107% of the
  41,204 bought, in line with the other drugs. Two forms of the views
  were too slow to keep (five and over ten minutes): NDC-or-code and
  NOT EXISTS could not be hashed, and the optimiser looped over the
  match view once per administration. On plain keys with HASH join
  hints the administration view answers in about three seconds.
  `340B` here is "the patient qualifies"; entity and eligibility dates
  remain the audit's. Later the same day: those three seconds were
  for counts and sums only. A plain `SELECT *` of the administration
  view took eight minutes (the developer's first read of it), because
  the FPCC marking read `match_status`, which pulls in the match
  view's patient-found branch. It now reads the infusion date and day
  difference instead; all 65,835 rows return in under six seconds and
  every count above is unchanged
- 2026-12-02, housekeeping before the reconciliation. Replay-twice for
  the nine sources that had no record (Fee Analysis, both mapping
  tables, Pharmaforce orders, both Rosemont stores, CuraScript, the
  crosswalk, WeInfuse patients): all nine replay identically, and
  eight match the database row for row
  (`docs/validation/replay_twice_2026-12-02_remaining.json`). Patients
  differs by the report builder's Patient Report, loaded by hand from
  outside the replay root. That load exposed a defect: its name,
  `Patient Report 2026-12-02T0915.csv`, was read as the month 2026-12
  and the file took an as-of of 2026-12-31, because `commit_file.py`
  was run without `--root` and so never saw the dated folder. The
  filename reader now takes an ISO day as a day. The as-of on record
  for that one file (source_file 348, 1,433 current rows) was corrected
  by hand to 2026-12-02, source `folder`, on the developer's word the
  same day (one update of `meta.source_file`, one of the curated rows,
  in one transaction); left alone, the weekly patients reports would
  have entered as late until the 31st. The report itself turned out to
  add one patient and no date of birth: every administration's patient
  already had one from the weekly reports.
  The freshness check had carried 23 `SPEC_CHANGED` alerts since
  2026-11-30: two read options added to the model, both off by
  default, were in every spec's digest. A late read option that is off
  is now left out (`LATE_READ_OPTIONS`); the seven sources loaded under
  the interim digest were checked with `retype.py` (0 files would
  change). The check also asks for the CMS crosswalk when a calendar
  quarter begins and no delivery for it has loaded (`DOWNLOAD_DUE`, a
  note in the daily mail; nobody sends that file, and Jay can do no
  more with Curve's export than download it). The seven old image tags
  were deleted and the SFTP settings for the `etl` container removed
  from `.env` (unused since the acquire step reads it by identity).
  Left standing in the check: McKesson has no delivery since
  2026-11-15, and Cardinal's invoice review and Pharmaforce orders are
  `paused` yet delivering
- 2026-12-03, answers from the developer and Dr. Raj. The Master COGS
  cutover question is closed (the account mapping decides; see
  `docs/data-findings.md`). Both McKesson reports are `paused`: nothing
  is being ordered there. Patient insurance is taken from Curve Monthly
  Services, the source of truth, with WeInfuse as a cross-check, so the
  hand-loaded Patient Report's rows stay current although they carry no
  insurance columns. Dr. Raj: FPCC supplied Nevada from February to
  September 2025 and again from 2026-10-26; SC and CT were always
  Sagebrush. The finance list agrees for 1,255 of its 1,347 orders; 92
  fall outside those dates (4 mistyped dates, about 50 from December
  2025 to September 2026, the rest October 2026), and 53 of them are
  matched to an administration. Not yet decided whether the dates
  override the list. CuraScript's -$558K is the net of 2025 lines on
  340B agreements (sales $3.13M, credits -$3.69M). Credits are billing
  corrections more than returns, and each carries negative packages; a
  re-bill names the invoice it replaces. In 2025, 2,523 credited
  packages are fully re-billed and 2,239 have no re-bill in the report
  (mostly `CUST NOT ELIG FOR CONTRACT`). Orencia in the audit period:
  4,766 packages sold, 4,767 credited (1,933 of them against 2024
  invoices), 2,576 re-billed, so about 2,190 credited packages have no
  re-bill. Whether those were re-billed on an account outside this
  report is a question for the CuraScript account manager
- 2026-12-03, the qualification work lists are sources. The team that
  qualifies patients keeps one workbook per covered entity, named for
  its HRSA id; sheet `Pts to Work` is one row per claim, fill or
  administration worked, with the qualifying event's date and its
  expiry eighteen months later. Two specs
  (`eligibility.qualification.std891132`, 11,969 rows;
  `...std891281`, 6,157 rows), key the sheet's `ID`, none quarantined,
  verified against the files and across the layers. Loaded by hand
  from `Original Files/Jay Patient Files`; the other sheets have no
  header row and are not read. `pres.event_administration` gained
  `qualified_std891132` and `qualified_std891281`: the patient (name
  letters and date of birth) has a qualifying window in that entity's
  list that covers the administration date. Buy and bill in the audit
  period, 29,199 rows: 23,533 are covered by a window (CT 3,672, NV
  12,844, SC 7,017) and 5,666 by none. Most patients of all three
  clinics are qualified in the STD891132 list, alone (12,591 rows) or
  with STD891281 (9,454); 1,488 rows are covered by STD891281 alone.
  There is no list for STD06489, so which entity a clinic
  administration counts under is not settled by the lists and is the
  developer's to decide. Rosemont: 5,952 of 6,001 fills find their
  patient in the lists (4,288 in STD891132 only); parked. CI runs lint
  and the tests on every push since 8278a17
- 2026-12-04: **a purchase carries its quantity in billing units**, the
  first step of the reconciliation (developer: "Start with billing unit
  conversion"). A wholesaler sells packages and a clinic bills units.
  New view `pres.reference_cms_asp_crosswalk_quarter`: the crosswalk as
  it stood in each quarter, one row per quarter, billing code and NDC,
  read from `typed` (the current view cannot say which factor was in
  force on a date; a superseded row records when it was replaced in the
  database). The quarter is the month the file is named for, since the
  October 2026 file's as-of is its upload folder, 2026-11-17; eight
  quarters, January 2025 to October 2026, no duplicate key in any.
  `pres.event_purchase` gains `hcpcs_code`, `labeler_name`,
  `billunitspkg`, `billing_units` (packages x factor),
  `crosswalk_quarter` and `conversion_status`; packages, NDC and amount
  stay as delivered. Nothing is guessed: a line with no NDC, an NDC the
  crosswalk does not list, or an NDC that bills under several codes has
  no units and says why. One fallback, the developer's yes: an NDC
  missing from the quarter in force takes the nearest quarter that
  lists it and is marked `converted, nearest quarter` (no purchased
  clinic NDC changes its factor between any two quarters). Quarters
  before 2025 are not loaded, so every earlier invoice converts that
  way. Measured before the views were applied, by running their bodies
  as queries: the view keeps its 44,785 lines and $101,194,945.09, and
  the audit period (2025-01-01 to 2026-10-20) its $43,153,559.29.
  Clinic accounts in the period, 5,469 lines, $20,262,573.40: 5,139
  converted ($20,030,863.50, 98.9%; 1,151,851.2 units), 97 by nearest
  quarter ($202,076.01; 27,876 units), 197 with no NDC ($0, ABC), 33
  with an NDC in no quarter ($29,252.80), 3 under several codes
  ($381.09). Benlysta is 41,204 units over all accounts, the figure of
  2026-12-02, and 40,228 on clinic accounts. Every row of the view
  reads in under two seconds. Administrations need no conversion:
  WeInfuse records units and a code, and where the crosswalk lists the
  NDC its code is the same on all 23,961 buy-and-bill rows; 4,486 rows
  (52,536 units) carry an NDC the quarter does not list, so the
  comparison is on the billing code, not the NDC. From the audit
  material the developer supplied (`Original Files/340B Audit`: the
  NCSD checklist for 318 grantees, and a summary of the 340B University
  webinar on the FY2027 data request list with Apexus's templates): a
  manufacturer is answered per 11-digit NDC in packages with account,
  invoice, date and price, which is why the native columns stay beside
  the units and the labeler is carried; inventory is asked about per
  340B id and per inventory type, which the entity and program columns
  answer. Not built: the comparison of units bought and administered
- 2026-12-04: **units bought and units administered sit side by side**
  (developer: "Go ahead with next steps"). `pres.recon_unit_ledger`
  stacks the two event views, summed by month and billing code: a
  purchase row per wholesaler account with its site, entity, site type
  and program, an administration row per clinic, inventory type and
  drug source. `pres.recon_units_by_code_month` is one row per month
  and code: bought on clinic accounts (in all, and 340B / WAC / not
  stated), bought on other accounts, administered from buy-and-bill
  stock without FPCC's drug, FPCC's drug, other inventory, and the
  difference. Nothing is allocated to a clinic: the three largest
  clinic accounts are shared (ABC 0100583154 by CT, SC and NV under two
  entities; CuraScript 0120095824 by NV, SC and CT; Cardinal 2057234776
  by SC and NV), $13.56M of the $20.26M bought on clinic accounts in
  the audit period, so a per-clinic or per-entity balance needs the
  split by administrations the developer described on 2026-12-01, and
  the answer to which entity an administration counts under. Measured
  by running the bodies as queries: the ledger carries every line of
  both views (44,785 purchases, $101,194,945.09, 4,624,793.7 units;
  65,835 administrations, 3,498,924.5 units), the comparison has one
  row per key (2,536), and both read in under five seconds. Months
  2025-01 to 2026-10, all clinics: 1,179,727.2 units bought on clinic
  accounts (340B 1,084,937.2; WAC 49,244; not stated 45,546; 235 lines
  without units) against 1,222,102 administered, 103.6%, with a
  further 130,207 units of FPCC's drug. Most large codes sit between
  95% and 112%. Above: J0717 certolizumab 124.7% (and 103,600 units of
  it bought on other accounts), J0897 denosumab 135.0%, J3111
  romosozumab 121.4%, J9312 rituximab 121.4%. Well below: J2327
  risankizumab 13.6%, J0585 onabotulinumtoxinA 12.7%, J2350
  ocrelizumab 30.8%, J1756 iron sucrose 56.7%, J9332 efgartigimod
  bought and never administered (5,400 units). 14 codes (10,243 units)
  are administered with nothing bought on a clinic account. None of
  these is explained yet; stock on hand at the start of 2025, drug
  bought on accounts the map calls contract pharmacy or leaves
  unassigned, and FPCC orders the list did not match are the first
  things to rule out. The quarter view gained `short_description`
- 2026-12-04: **an administration carries an assigned invoice and a
  cost**, for return per patient (developer: "we don't have to match
  exactly which wholesaler invoice we used. As long as we pick up the
  right 340b account, its CE, patients and match them all, it should
  be fine. By doing this, we can calculate ROI at patient level").
  `pres.recon_administration_cost` is one row per administration:
  patient, clinic and its entity, Athena department, the two
  qualification flags, whose drug it was, and the latest invoice line
  for the drug on or before the day on a clinic account whose site
  names that clinic, with the account, its entity and program, the
  price per billing unit and the units at that price. Preferred in
  order: an account whose program fits the patient, an invoice on or
  before the day, the same NDC. The invoice is assigned, not traced:
  only 2,784 of the 29,199 buy-and-bill administrations of the audit
  period find their lot number on an invoice at all (CuraScript prints
  a lot on 469 of 7,843 lines; no other wholesaler does), and the
  developer does not want lots. One invoice line can be assigned to
  more units than it holds, so the costs do not sum to the purchases.
  Audit period, 33,821 administration rows: 19,915 assigned cleanly
  ($12,669,357.48), 565 assigned to an account whose program does not
  fit the patient ($3,174,855.95), 61 to an invoice dated after the
  administration ($35,160.46), 5,881 with no purchase of the drug on
  an account of their clinic (8,504 units, small items), 4,622
  pharmacy-supplied, 2,025 FPCC's drug, 752 with no billing code. Of
  the assigned rows 19,336 take an invoice of the same NDC and 18,463
  one dated within thirty days before. The 565 are two different
  things: 428 rows are 340B patients whose drug the clinic only ever
  bought on a WAC or unmarked account (CT 242, $884,081.71; SC 178,
  $2,146,177.62; NV 8), 340B price not used; 137 rows are patients
  who are not 340B and whose drug the clinic only bought on a 340B
  account ($140,596.63: NV 110, CT 19, SC 8), which is the pattern an
  auditor calls diversion and is for the developer to look at. Athena
  department: one for 27,355 buy-and-bill rows, none for 1,730,
  several for 114. Pairing every administration with every invoice
  line of its drug (5.8 million pairs) took the view past ten minutes;
  it now lays both on one line of dates and carries the latest invoice
  forward, and reads all 65,835 rows in about fifteen seconds. Not in
  it: what was paid for the administration, which is the other half
  of a return. Corrected above: clinic purchases in the period are
  $20,262,573.40; the entry and the commit message of e57fc85 said
  $20,255,573.40, a slip in adding the three programs
- 2026-12-04, the same view, before it was applied: **an invoice dated
  on the day of the administration is not before it** (developer:
  "assign the invoice from the day before the administration as much
  as possible"). The numbers of the entry above move by a row or two
  and these are the ones in the database: 19,914 assigned cleanly
  ($12,674,313.86), 565 to an account whose program does not fit
  ($3,175,399.38), 62 to an invoice dated on or after the day
  ($36,716.99); the other four groups are unchanged. Of the 20,541
  assigned rows 20,477 take an invoice dated strictly before the
  administration and 18,394 one from the thirty days before. The cost
  is the administration's own units at the invoice line's price per
  billing unit (line amount over line units), never the line's whole
  amount, so a vial shared by several patients is charged to each for
  what each received
- 2026-12-07, **the order log and a dated account map, built and not yet
  in the database**. Dr. Raj (through the developer): STD06489 was paused
  about 2025-07-17; its clinics' drug was then bought under STD891132
  until April 2026, and from mid-April 2026 some drugs stayed on the
  STD891132 account and the rest moved to the CuraScript account under
  STD891281; the logistics team's order sheet says, patient by patient,
  where each drug was sourced. That sheet is two workbooks (`2026 -
  Logistics.xlsx`, live on the 340B Compliance SharePoint site, and the
  retired `FIRE MESA LOGISTICS.xlsx`), not weekly tabs: one list of
  order lines with wholesaler, account, order date, clinic, product,
  packages, arrival, invoice number and patient. Four specs, each
  loading in a dry run: `logistics.buybill.orders` (4,302 rows),
  `logistics.buybill.orders_archive` (5,620),
  `logistics.buybill.extra_stock` (157, with 5 blank lines quarantined)
  and `logistics.buybill.fpcc_orders` (1,635 from two sheets). All
  keyless; the candidates tested are in each spec's notes. `Account #`
  and `Account` fold to one header name, so the specs number repeated
  headers and read the clinic as `Account (2)`. Read-only probes of the
  files against the database: 6,359 of 9,403 order lines match an
  administration (patient name and first word of the drug, next
  administration within 90 days of the order); the log's invoice number
  is in our purchases for about 98% of ABC 0100583154 lines; for
  CuraScript the log's number is the wholesaler's order number, not its
  invoice number. ABC prints account 0100583154 as `BATTLEBORN HEALTH
  CARE-FLR STK 340B` while the map has it under STD06489 + STD891281;
  Dr. Raj named Cardinal for the STD891132 drugs, the log shows them on
  that ABC account, and he has been asked which it is. The account map
  gains `effective_from` and `effective_to` and its key gains
  `effective_from`; a purchase takes the row in force on its invoice
  date. No corrected workbook exists yet: its rows wait for Dr. Raj's
  answer. `pres.event_order` stacks the two logs (the archive before
  2026-01-01, the current workbook from then on) and gives each line
  its account's entity. The acquire step can take one snapshot a day of
  a SharePoint workbook through Microsoft Graph
  (`acquire/sharepoint.py`): GET requests only, after 06:00 UTC, once a
  day and only when the file changed, kept under
  `mirror/sharepoint/MMDDYYYY/`. The developer granted the acquire
  job's identity `Sites.Selected` and the role `read` on that one site
  the same day. The Graph calls are tested against a fake and have not
  yet run against the real site. 601 tests

- **2026-12-07 (later): Dr. Raj named the entities, the map is corrected,
  and the order log links invoices to administrations.** Dr. Raj: ABC
  only had an STD891132 account; CuraScript only had an open account for
  STD891281, before April 2026 as well; SC on Cardinal 2057234776 was
  STD891132 in 2025 and NV had FPCC drug beside it. The developer: take
  "ABC only had STD891132" as confirmation for every ABC clinic account,
  and FPCC's drug is bought on FPCC's own account, never ours, so it is
  marked from the finance team's list and not reconciled. Corrected
  workbook in `12072026` (217 rows, the two date columns present and
  empty: no account needed a dated row): ABC 0100583154, 0100461951,
  0100470833 and 0100548260 and Cardinal 2057234776 are STD891132;
  CuraScript 0120095824 stays STD891281, now confirmed. Loaded: 217
  inserted and 217 vanished (the key gained `effective_from`, so every
  identity is new), the location sheet 474 unchanged. Clinic purchases
  in the period are still 5,469 lines and $20,262,573.40; by entity the
  340B lines are now STD891132 $6,985,380.99, STD891281 $7,714,737.11,
  STD06489 $243,878.69. `pres.event_purchase` gains `order_number`
  (CuraScript's; the log writes that, not the invoice number). Two new
  views, migrated the same day: `pres.recon_order_link` (9,411 order
  lines: 4,767 name an invoice found on the same account and brand,
  6,372 reach an administration; of the administered lines the patient
  was qualified under the account's entity on 2,182 of 2,226 for ABC
  STD891132, 1,359 of 1,395 for CuraScript STD891281 and 751 of 810 for
  Cardinal STD891132) and `pres.recon_purchase_order` (every clinic
  invoice line with what the log made of it). Of the $14.94M of 340B
  clinic purchases to 2026-10-20, $6.92M is on an invoice the log
  names; the first half of 2025 is the gap (CuraScript: none of
  $4.49M, the log of that time carries no order numbers). 604 tests

- **2026-12-07 (evening): an order line without a usable number takes
  the invoice dated just after it.** Of the 4,767 lines linked by
  number, all but 17 were invoiced within three days of the order, so
  a line whose number is missing or not found takes the first invoice
  of the same account and brand dated in those three days, never one
  another order line names by number. It adds $1,557,440.15: of the
  $14.94M of 340B clinic purchases to 2026-10-20, $8.48M is now on an
  invoice the log reaches ($6.92M by number). 2,112 order lines link
  this way, 641 of them with more than one invoice to choose from
  (`invoices_near_the_order`). What is left is $6.47M, of which
  CuraScript 0120095824 in the first half of 2025 is $4.33M: the log
  has 18 CuraScript 340B order lines for those six months, so no link
  will reach it. The unlinked lines include $3.87M of credits (648
  CuraScript lines, -$3.12M) that are not yet netted against their
  sales. 605 tests

- **2026-12-07 (night): STD06489 is checked by clinic, and CuraScript's
  early-2025 lines turn out to be corrections.** The developer: there
  is no qualification list for STD06489; its accounts were ordered on
  directly for Connecticut and never shipped from Nevada, so on an
  STD06489 account `qualified_under_account_entity` is whether the drug
  was given at the CT clinic (100 of 100 administered order lines on
  Cardinal 2057229358). The developer also said the retired workbook
  should hold 2025: it does (300 to 480 order lines a month), but only
  18 on CuraScript 0120095824, and the wholesaler's own report says
  why. Of that account's 1,289 lines in the first half of 2025, 500 are
  sales in their own right ($771,402.72 at a 340B price, $1,995,031.23
  at another price) and 789 are corrections of earlier invoices
  (-$917,748.89 at 340B prices, +$2,047,473.18 at other prices: in
  March and April 2025 CuraScript took back the 340B price on invoices
  of 2024 with the reason "cust not elig for contract" and billed them
  again at list). So most of the $4.49M is not drug ordered in 2025 and
  the order log could never name it. Not yet built: netting a
  correction onto its original invoice, and reading a line's price
  from its agreement rather than from its account. The archive's other
  order sheets (`FIRE MESA-PENDING (2)`, `DELIVERED`) end in July 2024
  and are not loaded. 605 tests

- **2026-12-07 (late): a CuraScript correction is netted onto the
  invoice it corrects.** The developer's three decisions: net them; a
  2024 invoice re-priced in 2025 stays out of the reconciliation; a
  purchase that ended off the 340B price stays in, marked as rebilled
  (finance and Dr. Raj know of the rebills). `pres.event_purchase`
  carries CuraScript's `original_invoice_number` and
  `original_order_number`; `pres.recon_purchase_order` gives every line
  its `line_kind`, its `purchase_date` (the original sale's date), the
  chain's net packages and amount, the price it ended at and
  `rebilled`. Every correction but one finds its original in the
  report. Of the 340B clinic lines invoiced in the period, 802
  CuraScript corrections ($1,206,598.37) belong to purchases of 2024
  and leave it; by purchase date the period holds STD891132
  $6,985,380.99, STD891281 $6,508,138.74 and STD06489 $243,878.69,
  $13.74M in all, of which the log reaches $8.49M. Only 3 lines
  ($16,088.46) of the period are rebilled chains: the rebills of March
  and April 2025 were of 2024 drug. Left on CuraScript 0120095824 in
  the first half of 2025 and not in the log: $2.96M, of which $2.03M
  (169 lines) was sold at a price that is not a 340B price from the
  start, never corrected. 606 tests

- **2026-12-07 (night): a reconciliation month can be signed off.**
  Developer: one calendar month to begin with. The order log is a live
  sheet; `meta.recon_signoff` holds one row per signed-off month and
  `pres.event_order` now reads `curated` directly: an open month's
  current rows, a signed-off month's rows as they stood at the
  sign-off (`created_at <= signed_off_at < superseded_at`). A line
  belongs to the month of its order date. What was written or removed
  since is in `pres.recon_order_log_change`, which nothing reads but a
  person. `scripts/sign_off.py` lists, signs off and reopens; a
  reopened sign-off stays as a record. No month is signed off yet:
  the views return what they did (9,411 order lines, 6,372
  administered). Known limit: a rebuild of the order log source
  re-creates its rows with a new `created_at`, so a signed-off month
  would have to be signed off again after one. Also found: 154 lines
  ($1,931,304.94, 1,355 packages) of one Bristol NDC billed at list on
  CuraScript 0120095824 on 2025-04-02..15 stand beside 153 credits
  (-$606,502.64, 1,352 packages) at the 340B price on 2025-03-31..04-02.
  Neither side names an original invoice or shares an order number
  with any sale in the report, which starts 2024-08-06: a rebill of
  drug bought before the report begins, not linked by CuraScript.
  The image went to `7f01d93` on the developer's word. 608 tests

- **2026-12-08: one sign-off can cover a run of months.** Developer:
  the program stopped, so January 2025 to October 2026 is signed off
  once rather than 22 times. `scripts/sign_off.py --period
  2025-01:2026-10` writes one row for the whole span (8,220 order
  lines today) and refuses a sign-off that overlaps one in force,
  since a line must belong to one period. Nothing is signed off yet

- **2026-12-08: the first SharePoint pull failed, and the search is
  replaced by a walk.** From 06:00 UTC every pass of the acquire job
  logged `could not read SharePoint: HTTP Error 500` about a second
  after starting, and no snapshot was taken. The same four requests
  sent from a developer login pass the site and the library listing
  and are refused at the search, which Graph does not serve to an
  application holding `Sites.Selected`. The file is now found by
  listing the libraries folder by folder (every page, empty folders
  skipped, refused past 2,000 requests); a refusal names the kind of
  request and Graph's error code; and once the day's copy exists
  Graph is not asked again that day. Not yet proven against the site
  as the job's identity: that needs the image. 611 tests

- **2026-12-08: a CuraScript credit that names no invoice, and its
  re-billing, leave the period.** Developer: "if they are in 2024,
  yes". They are older than the report: on account 0120095824 every
  340B sale of the drug from August 2024 on that was taken back is
  taken back by a correction that names it (1,744 packages sold to
  January 2025, 2,265 credited against those invoices), so the 153
  credits that name nothing (1,352 packages, 2025-03-31..04-02) are of
  sales before 2024-08-06, where the report starts. `line_kind` now
  reads `credit of an earlier purchase` for such a credit and `rebill
  of an earlier purchase` for a sale off the 340B price on the same
  account and NDC from the first such credit to 15 days after the
  last; both have no `purchase_date`. On the clinic accounts: 189
  credits (-$894,640.12) and 189 rebills ($2,805,101.04), of which
  153 and 154 ($1,324,802.30 net) on the 340B account. By purchase
  date the period now holds STD891132 $6,985,380.99, STD891281
  $5,183,336.44, STD06489 $243,878.69; not in the log $1,799,285.22,
  $2,040,695.05 and $86,154.23. Two accounts with no stated program
  (0120089566, 0120093176) also took 340B-priced credits in those
  days. Image `b3aee6b` deployed on the developer's word. 612 tests

- **2026-12-08: the SharePoint pull works, and the two FPCC sheets
  stopped retiring each other in the spec.** With image `b3aee6b` a
  run started by hand took the first snapshot
  (`12082026/2026 - Logistics.xlsx`, 615,565 bytes): the order log
  inserted 2 lines, kept 4,299 and retired 3. The FPCC order log is
  one workbook read as two deliveries, one per sheet, with vanish on
  and no scope: at the first new as-of the 2025 sheet retired the 2026
  sheet's rows and the 2026 sheet in turn retired the 2025 rows it did not hold, leaving
  1,312 rows of `FPCC 2025` current and the 323 of `FPCC 2026` retired.
  The spec now declares `vanish_scope: [sheet_name]`. No event view
  reads this source, so no reconciliation figure moved. NOT YET DONE,
  both waiting for the developer: the rebuild that restores the 323
  rows (dry run: retired 1,312, inserted 1,635) and an image with the
  corrected spec, without which the next snapshot flips them again

- **2026-12-08 (evening): the FPCC order sheets are restored and the
  image is `5edeb3e`.** On the developer's word: `rebuild.py --apply`
  on `logistics.buybill.fpcc_orders` (retired 1,312, inserted 1,635)
  left 1,312 rows of `FPCC 2025` and 323 of `FPCC 2026` current, and
  both jobs run the image with the scoped spec. Confirmed with the
  developer: FPCC drug is marked from finance's workbook
  (`finance.fee_analysis.bb_data`), not from these sheets

- **2026-12-08 (night): administrations are matched to purchases in
  billing units.** The developer's idea: open each wholesaler invoice
  line into the units it holds and let every dispense take what it
  used; the target is 90% of dispenses reconciled. Built as a computed
  step, not a view (`reconcile.units`, `scripts/reconcile_units.py`,
  result in the table `pres.recon_unit_match`, replaced whole on each
  run): an administration row takes units of its billing code first
  from the invoice the order log names for that patient, then from the
  latest purchase before its day under an entity the patient is
  qualified for, then under another entity (a finding), then from a
  purchase dated up to seven days after (a finding). A lot gives no
  more than it holds. Purchases from 2024-10-01 stand in as opening
  stock and administrations from the same date consume them. 152
  infusions the logistics FPCC sheets answer are set aside as FPCC's
  drug. First run, period 2025-01-01..2026-10-20: of 1,166,452
  administered units 37.0% came from the invoice the log names, 38.6%
  from another purchase the patient qualifies for, 13.7% from a
  purchase under an entity the patient is not qualified for, 1.9% from
  a purchase dated on or after, 6.0% found none, 2.1% FPCC. Of 6,660
  drug infusions (patient, brand, day; 5,777 more are only drugs never
  bought on a 340B account) 4,870 reconcile (73.1%; it was 28% by
  order lines alone), 1,175 have a purchase with a finding, 615 lack
  one. The not-qualified units are mostly patients on neither
  entity's list on that day (heaviest in January and February 2025)
  and patients qualified under STD891132 served from STD891281 stock.
  627 tests

- **2026-12-08 (late night): the unit match starts in January 2025,
  Athena can qualify a patient, and a purchase dated on the day or the
  next counts (rule `units-2`).** The developer's three decisions.
  (1) No purchase of 2024 stands in as opening stock: "we need it from
  2025 January"; HRSA asks for the last six months and goes back only
  on a deficiency. (2) A patient the entity's work list does not hold
  that day is qualified by Athena when their department is one of that
  entity and their oldest qualifying event is in the eighteen months
  before the day ("technically all the patients present in Athena are
  qualified"; the work lists are kept by hand); the row says
  `qualified_by` = `Athena`. (3) A purchase dated on the day or the day
  after is as good as one before, for a qualified patient. Result: of
  6,624 drug infusions 4,782 reconcile (72.2%), 945 have a purchase
  with a finding, 897 lack one in whole or part. By units 70.0% go to
  a qualified patient from a purchase in time (list 835,877, Athena
  17,938, CT clinic 17,210), 7.1% to a patient not qualified under the
  entity, 7.3% from a purchase dated two to seven days after, 12.6%
  find none. Athena adds little because most of the patients on
  neither list have an oldest qualifying event more than eighteen
  months back (about 100,000 units). By quarter the share reconciled
  is 41%, 59%, 39%, 76% in 2025 and 85%, 87%, 88% in the first three
  quarters of 2026: the gap is 2025, its first quarter for want of the
  2024 stock and its third around the STD06489 pause. 629 tests

- **2026-12-09: December 2024 purchases open the shelf, and Athena is
  read by the newest qualifying date (rule `units-3`).** Developer:
  the December purchases may serve January ("most of the drugs ordered
  came within 2 weeks"), with December's administrations consuming
  them first; and the Athena test was meant on the newest qualifying
  date, not the oldest. A row whose patient is not qualified now says
  what Athena says of them (`qualification_note`). Result: 5,109 of
  6,660 drug infusions reconcile (76.7%), 868 have a purchase with a
  finding, 683 lack one in whole or part. Units: 76.3% to a qualified
  patient in time (list 853,669, Athena 23,789, CT clinic 17,495),
  10.0% to a patient not qualified under the entity, 2.6% from a
  purchase dated two to seven days after, 8.3% none. The newest date
  barely helps as written: Athena is a snapshot of today, so for an
  infusion of 2025 the newest qualifying event is usually AFTER the
  infusion (118,110 of the 142,171 not-qualified units), not eighteen
  months before it; only 4,150 units are of patients whose newest
  event is too old. Open with the developer: whether a patient whose
  oldest event is before the infusion and whose newest is after it
  counts as qualified on the day. 633 tests

- **2026-12-09: Athena qualifies a patient who qualified before the
  infusion and still does (rule `units-4`).** Developer, to the open
  question: yes. Athena now qualifies for the department's entity when
  the oldest qualifying event is on or before the day and the newest is
  no more than eighteen months before it. Athena keeps only those two
  dates, so a lapse in between cannot be seen. Result written to
  `pres.recon_unit_match` (26,215 rows): 5,459 of 6,660 drug infusions
  reconcile (82.0%; 904 patients), 518 have a purchase with a finding
  (287 patients), 683 lack one in whole or part. By quarter, infusions
  reconciled: 64%, 62%, 70%, 86% in 2025 and 92%, 93%, 93%, 93% in
  2026. 569 of 1,078 patients have every infusion reconciled. The
  report now counts patients and infusions beside units. A patient not
  qualified still takes a purchase, as a finding with its note. 635
  tests

- **2026-12-09: non-340B purchases join the unit match, and patients on
  no list are assigned to them (rule `units-5`).** The infusions with no
  purchase were two groups: drugs bought on WAC or program-not-stated
  CuraScript accounts and hardly ever at 340B (J3111, J0897, J3247 in
  2026, J7318, J7325: 504 infusions), and 340B drugs whose 2025
  purchases ran short (J0717, J0490, J0741: 179). Developer: assign
  the patients on neither list to the non-340B accounts; the second
  group waits. The purchases of the other accounts now stand in the
  pool as non-340B lots: a dose prefers one to a 340B lot its patient
  is not qualified for, and the buy-and-bill rows of patients on no
  list take from them only, first come, so that stock is not given
  twice. Written to `pres.recon_unit_match` with those rows
  (`qualification_note` = "patient on no qualification list"). Of
  6,660 drug infusions: 5,525 reconciled to a 340B purchase (83.0%),
  643 matched to a non-340B purchase (9.7%), 342 with a finding, 150
  without a purchase in whole or part. Of 357 infusions of the same
  drugs to patients on no list, 124 find a non-340B purchase. 640
  tests

- **2026-12-09: the shelf opens with the purchases of August 2024 on,
  flagged (rule `units-6`).** The purchases for Cimzia, Benlysta and
  Cabenuva (J0717, J0490, J0741) were found on the 340B accounts in
  August to November 2024: 175,200 units of Cimzia bought August to
  December against about 95,000 given, then little bought until
  September 2025. Developer: "let's do it and flag them as taken from
  2024". `--opening` defaults to 2024-08-01, where the wholesaler
  reports begin; the administrations of 2024 consume first; the period
  written is still January 2025 on. New column
  `pres.recon_unit_match.purchase_before_period` (migrated). Of 6,660
  drug infusions: 5,721 reconciled to a 340B purchase (85.9%), 650
  matched to a non-340B purchase (9.8%), 229 with a finding, 60
  without a purchase in whole or part. 503 infusions (303 patients,
  93,470 units) take a 2024 purchase, 206 of them in 2025 Q1. Open:
  934,930 units bought on STD891281 accounts in August to December
  2024 that no administration took, and whether the five CuraScript
  accounts with no program stated are 340B or WAC (the developer is
  asking Dr. Raj or finance). 640 tests

- **2026-12-09: a patient qualified under another of our entities is
  marked, not a finding (rule `units-7`).** Developer: "ignore the
  different entities for now by marking them as long as the patients
  are 340b qualified". 82 of the 98 such infusions were Fire Mesa
  patients on a Battleborn account. A lot of another entity is now
  `bought before, patient qualified under another entity`, taken after
  the patient's own entity's lots and before a non-340B one, with
  `qualified_by` = `qualified under another entity` and the entities
  in `qualification_note`. Of 6,660 drug infusions: 5,686 reconciled,
  145 reconciled under another entity, 645 matched to a non-340B
  purchase (97.2% together), 124 with a finding, 60 without a purchase
  in whole or part. Also found: Ocrevus, Entyvio, Vyvgart, Vyepti,
  Leqvio, Leqembi and Kisunla were bought on the STD891281 340B
  accounts in August to December 2024 (about $10.6M) and are in
  WeInfuse under neither inventory type, but for a few Ocrevus rows.
  641 tests

- **2026-12-09: the five CuraScript accounts have a program.** Developer:
  0120092462, 0120089566 and 0120093176 are 340B; 0120095825 and
  0120089567 are WAC. Corrected workbook in `12092026` (217 rows; the
  entities unchanged), loaded: 5 corrected, 212 unchanged; the
  location sheet 474 unchanged. Unit match re-run and written (rule
  `units-7`): of 6,660 drug infusions 5,839 reconciled, 135 reconciled
  under another entity, 453 matched to a non-340B purchase (96.5%
  together), 173 with a finding, 60 without a purchase in whole or
  part. Of 357 infusions of patients on no list, 65 now find a non-340B
  purchase. Open for Dr. Raj: seven drugs (Ocrevus, Entyvio, Vyvgart,
  Vyepti, Leqvio, Leqembi, Kisunla) bought at 340B for about $11.6M,
  nearly all on CuraScript 0120095824 from August 2024 to January 2025,
  with almost no infusion, pharmacy claim or Curve service line; and
  0120092462, a 340B account of STD06489, whose real purchases end in
  October 2025, after the pause of 2025-07-17
