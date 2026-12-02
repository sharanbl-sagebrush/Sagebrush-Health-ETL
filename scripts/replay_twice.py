"""Replay the whole history twice and prove nothing moves.

    python scripts/replay_twice.py --only <spec key> [<spec key> ...]
    python scripts/replay_twice.py --only <spec key> --env-file .env

The definition of done (``docs/architecture-and-plan.md``, "Behaviour
under replay") says: replaying the entire history twice produces a
byte-identical current state. This is that test, run over the real
files, in memory, one source at a time. Nothing is written anywhere.

Three questions per source:

1. **same state from scratch**: every delivery under the root is
   committed in as-of order into an empty store, twice, each time with
   the clock fixed and the batch ids derived from content
   (``deterministic_ids``). The two stores are digested table by table
   and must be equal in every table: runs, files, batches, landed,
   typed, curated, quarantine, findings.
2. **nothing moves on a second pass**: the same files are then
   committed again into the store that already holds them. Every one
   must come back as it did the first time or as a duplicate, and the
   landed, typed, curated, quarantine and finding tables must digest
   exactly as before.
3. **the database agrees** (only with ``--env-file``): the current rows
   in memory and the current rows of ``curated`` in the database are
   compared as multisets of row hashes. The database was loaded from
   the container, over weeks, with rebuilds in between; the files on
   disk are the same history, so the current state should be the same.
   A difference is reported with its size and is a finding to read,
   since a local file re-saved after upload is a different delivery.

A dry run holds every row of the source in memory; run the large
sources (Monthly Payments, the two Curve sources) on their own.

PHI: prints spec keys, counts, outcomes and digests. Never a cell value.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sbh_data_bank.commit.backfill import BENIGN, ordered_specs  # noqa: E402
from sbh_data_bank.commit.discover import discover, in_as_of_order  # noqa: E402
from sbh_data_bank.commit.engine import CommitEngine  # noqa: E402
from sbh_data_bank.commit.memory import MemoryStore  # noqa: E402
from sbh_data_bank.registry.loader import SpecRegistry  # noqa: E402
from sbh_data_bank.registry.spec import SourceSpec  # noqa: E402
from sbh_data_bank.store.config import SqlSettings, load_env_file  # noqa: E402
from sbh_data_bank.store.connection import Database  # noqa: E402
from sbh_data_bank.store.schema import table_name  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = Path(r"C:\Users\SharanLokeshwar\OneDrive - Sagebrush Healthcare\Sagebrush ETL Files")
#: Transaction time for every replay: fixed, so two runs can be byte-identical.
FIXED_NOW = datetime(2000, 1, 1)
RUN_ID = "run_replay"
TENANT = "replay"
#: The tables a second pass over the same files may not touch.
DATA_TABLES = ("landed", "typed", "curated", "quarantine", "findings")


class ReplayStore(MemoryStore):
    """The in-memory store, holding only what a replay has to read back.

    Three things are dropped, because over a real history they do not
    fit a laptop (Monthly Payments is 1.5 million lines of 100 columns):

    * the rollback snapshot: ``MemoryStore.transaction`` deep-copies
      everything on entry; a replay that fails is thrown away whole
    * the landed and typed rows: nothing in a load reads them back, so
      each is folded into a running digest as it is written
    * the text of a curated row: the rule reads back a row's identity,
      hash, as-of, dates, numbers and scope columns, never its text. The
      whole row is digested first (``content_digest``), so the final
      state still answers for every column.
    """

    def __init__(self) -> None:
        super().__init__()
        self.running: dict[str, tuple[int, Any]] = {}

    @contextmanager
    def transaction(self) -> Iterator[None]:
        yield

    def _fold(self, name: str, rows: list[dict[str, Any]]) -> None:
        n, h = self.running.get(name, (0, hashlib.sha256()))
        for row in rows:
            h.update(json.dumps(row, sort_keys=True, default=str).encode("utf-8"))
            h.update(b"\n")
        self.running[name] = (n + len(rows), h)

    def write(self, spec: SourceSpec, ctx: Any, batch: Any) -> None:
        before = {name: len(getattr(self, name)[spec.key]) for name in ("landed", "typed")}
        n_curated = len(self.curated[spec.key])
        super().write(spec, ctx, batch)
        for name, start in before.items():
            rows = getattr(self, name)[spec.key]
            self._fold(name, rows[start:])
            del rows[start:]
        keep = set(spec.vanish_scope)
        business = set(spec.landed_targets)
        rows = self.curated[spec.key]
        for i in range(n_curated, len(rows)):
            row = rows[i]
            content = hashlib.sha256(
                json.dumps(
                    {t: row[t] for t in spec.landed_targets}, sort_keys=True, default=str
                ).encode("utf-8")
            ).hexdigest()
            rows[i] = {
                k: v
                for k, v in row.items()
                if k not in business or k in keep or (v is not None and not isinstance(v, str))
            }
            rows[i]["content_digest"] = content


def _digest_rows(rows: Any) -> tuple[int, str]:
    """Row count and SHA-256 of a table, in the order the store holds it."""
    h = hashlib.sha256()
    n = 0
    items = rows.values() if isinstance(rows, dict) else rows
    for row in items:
        h.update(json.dumps(row, sort_keys=True, default=str).encode("utf-8"))
        h.update(b"\n")
        n += 1
    return n, h.hexdigest()


def digest_state(store: ReplayStore, spec: SourceSpec) -> dict[str, tuple[int, str]]:
    """One (row count, digest) per table of the store, for one source."""
    out: dict[str, tuple[int, str]] = {}
    for name, value in store._state().items():  # noqa: SLF001 - the store's own state
        if name in store.running:
            n, h = store.running[name]
            out[name] = (n, h.hexdigest())
            continue
        if isinstance(value, dict) and spec.key in value:
            value = value[spec.key]
        elif isinstance(value, dict) and name in DATA_TABLES:
            value = []
        if isinstance(value, list | dict):
            out[name] = _digest_rows(value)
        else:
            out[name] = (1, hashlib.sha256(repr(value).encode()).hexdigest())
    return out


def replay(store: ReplayStore, spec: SourceSpec, root: Path, operator_date: date | None):
    """Commit every delivery of one source in as-of order; the outcomes."""
    engine = CommitEngine(
        store, tenant_id=TENANT, actor="replay", clock=lambda: FIXED_NOW, deterministic_ids=True
    )
    ordered = in_as_of_order(spec, discover(spec, root), root, operator_date=operator_date)
    run = engine.begin_run("replay", run_id=RUN_ID) if RUN_ID not in _run_ids(store) else None
    outcomes: list[tuple[str, str]] = []
    for _as_of, item in ordered:
        for r in engine.commit_path(
            spec,
            item.path,
            run_id=RUN_ID,
            root=root,
            operator_date=operator_date,
            member=item.member,
        ):
            outcomes.append((item.display, r.outcome))
    if run is not None:
        engine.finish_run(run, "LOADED")
    return outcomes


def _run_ids(store: MemoryStore) -> set[str]:
    runs = store.runs
    values = runs.values() if isinstance(runs, dict) else runs
    return {getattr(r, "run_id", None) or r["run_id"] for r in values}


def current_hashes(store: MemoryStore, spec: SourceSpec) -> Counter:
    return Counter(r["row_hash"] for r in store.live(spec.key))


def database_hashes(settings: SqlSettings, spec: SourceSpec) -> Counter:
    """The current rows of one source in the database, as row hashes. A
    connection of its own: a replay of a large source runs for hours, and
    one opened at the start is closed by the server long before this."""
    found: Counter = Counter()
    with Database(settings) as database:
        database.connection.timeout = 1800
        cur = database.connection.cursor()
        cur.execute(
            f"SELECT row_hash, COUNT(*) FROM {table_name(spec, 'curated')} "
            "WHERE tenant_id = ? AND superseded_by IS NULL GROUP BY row_hash",
            settings.tenant,
        )
        while True:
            rows = cur.fetchmany(50000)
            if not rows:
                return found
            for row_hash, n in rows:
                found[row_hash] = n


def check_source(
    spec: SourceSpec,
    root: Path,
    operator_date: date | None,
    settings: SqlSettings | None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"source": spec.key, "failures": []}
    t0 = time.monotonic()

    # --- 1. the same state from scratch, twice ---------------------------
    first = ReplayStore()
    outcomes = replay(first, spec, root, operator_date)
    state_one = digest_state(first, spec)
    result["deliveries"] = len(outcomes)
    result["outcomes"] = dict(Counter(o for _f, o in outcomes))
    result["tables"] = {name: n for name, (n, _d) in state_one.items()}
    current = current_hashes(first, spec)
    result["current_rows"] = sum(current.values())

    # --- 2. the same files again, into the store that holds them ---------
    again = replay(first, spec, root, operator_date)
    state_again = digest_state(first, spec)
    moved = [t for t in DATA_TABLES if state_again.get(t) != state_one.get(t)]
    if moved:
        result["failures"].append(f"a second pass changed: {', '.join(moved)}")
    unexpected = [
        o2
        for (_f1, o1), (_f2, o2) in zip(outcomes, again, strict=True)
        if o2 not in BENIGN and o2 != o1
    ]
    reloaded = sum(1 for _f, o in again if o == "LOADED")
    if unexpected or reloaded:
        result["failures"].append(
            f"a second pass loaded {reloaded} file(s) and gave {len(unexpected)} new outcome(s)"
        )
    result["second_pass"] = dict(Counter(o for _f, o in again))
    del first

    second = ReplayStore()
    replay(second, spec, root, operator_date)
    state_two = digest_state(second, spec)
    differing = [t for t in state_one if state_one[t] != state_two.get(t)]
    if differing:
        result["failures"].append(f"two replays from scratch differ in: {', '.join(differing)}")
    result["state_digest"] = hashlib.sha256(
        json.dumps(state_one, sort_keys=True).encode()
    ).hexdigest()[:16]
    del second

    # --- 3. the database ---------------------------------------------------
    if settings is not None:
        print(
            f"  {spec.key}: replayed, {result['current_rows']} current rows, "
            f"{len(result['failures'])} failure(s); reading the database",
            flush=True,
        )
        there = database_hashes(settings, spec)
        only_here = sum((current - there).values())
        only_there = sum((there - current).values())
        result["database"] = {
            "current_rows": sum(there.values()),
            "only_in_replay": only_here,
            "only_in_database": only_there,
        }
    result["seconds"] = round(time.monotonic() - t0, 1)
    result["status"] = "FAIL" if result["failures"] else "PASS"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--skip", nargs="*", default=[])
    parser.add_argument("--operator-date", type=date.fromisoformat)
    parser.add_argument("--env-file", type=Path, help="also compare with the database")
    parser.add_argument("--specs", type=Path, default=REPO / "specs")
    parser.add_argument("--out", type=Path, help="write the results as JSON here")
    args = parser.parse_args()

    registry = SpecRegistry.from_dir(args.specs)
    root = args.root.resolve()
    if not root.is_dir():
        print(f"root is not a directory: {root}")
        return 2

    settings: SqlSettings | None = None
    if args.env_file:
        load_env_file(args.env_file)
        settings = SqlSettings.from_env()
        print(f"comparing with {settings.describe()}")
    print(f"replaying twice from {root}")

    results = []
    for spec in ordered_specs(registry, args.only, args.skip):
        result = check_source(spec, root, args.operator_date, settings)
        results.append(result)
        line = (
            f"  {spec.key:38} {result['status']:4} deliveries={result['deliveries']} "
            f"current={result['current_rows']} state={result['state_digest']}"
        )
        if "database" in result:
            d = result["database"]
            line += (
                f" | database current={d['current_rows']} "
                f"only_in_replay={d['only_in_replay']} "
                f"only_in_database={d['only_in_database']}"
            )
        print(f"{line} ({result['seconds']}s)", flush=True)
        print(f"      first pass {result['outcomes']}; second pass {result['second_pass']}")
        for failure in result["failures"]:
            print(f"      FAIL: {failure}")

    if args.out:
        args.out.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
        print(f"results written to {args.out}")
    failed = [r for r in results if r["status"] == "FAIL"]
    differing = [
        r
        for r in results
        if r.get("database")
        and (r["database"]["only_in_replay"] or r["database"]["only_in_database"])
    ]
    print(
        f"\nverdict: {len(results) - len(failed)} sources replay identically, {len(failed)} do "
        f"not; {len(differing)} differ from the database"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
