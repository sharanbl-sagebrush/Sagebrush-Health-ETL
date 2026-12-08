"""Sign off a reconciliation period, withdraw a sign-off, or list them.

    python scripts/sign_off.py --env-file .env                      # list
    python scripts/sign_off.py --env-file .env --period 2025-01     # what it would do
    python scripts/sign_off.py --env-file .env --period 2025-01 --apply --actor <you>
    python scripts/sign_off.py --env-file .env --period 2025-01 --reopen --apply --actor <you>
    python scripts/sign_off.py --env-file .env --period 2025-01:2026-10   # one sign-off, 22 months

The order log is a live sheet. Until a month is signed off, the
reconciliation reads the latest copy of its order lines; once it is, it
reads the lines that were current at the moment of the sign-off, and
everything written or removed since is listed in
``pres.recon_order_log_change`` (decided by the developer, 2026-12-07; a
period is one calendar month, or a run of whole months signed off at once:
the 340B program stopped on 2026-10-20 and the developer signs January 2025
to October 2026 off as one). A line belongs to the period its order date
falls in, so two sign-offs in force may not overlap, and this refuses one
that would.

Reopening does not delete the sign-off: the row stays with who withdrew it
and when, and the month reads the latest copy again. Signing a reopened
month off again is a new row with a new moment.

Without ``--apply`` nothing is written.

PHI: prints periods, timestamps, actors and counts.
"""

from __future__ import annotations

import argparse
import calendar
import getpass
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sbh_data_bank.commit.engine import utc_now  # noqa: E402
from sbh_data_bank.store.config import SqlSettings, load_env_file  # noqa: E402
from sbh_data_bank.store.connection import Database  # noqa: E402

LIST = (
    "SELECT period_start, period_end, signed_off_at, signed_off_by, reopened_at, reopened_by, note "
    "FROM meta.recon_signoff WHERE tenant_id = ? ORDER BY period_start, signed_off_at"
)
IN_FORCE = (
    "SELECT signoff_id, signed_off_at, signed_off_by FROM meta.recon_signoff "
    "WHERE tenant_id = ? AND period_start = ? AND period_end = ? AND reopened_at IS NULL"
)
OVERLAP = (
    "SELECT period_start, period_end FROM meta.recon_signoff WHERE tenant_id = ? "
    "AND reopened_at IS NULL AND period_start <= ? AND period_end >= ? "
    "AND NOT (period_start = ? AND period_end = ?)"
)
ORDER_LINES = "SELECT COUNT(*) FROM pres.event_order WHERE order_date BETWEEN ? AND ?"
CHANGES = (
    "SELECT change, COUNT(*) FROM pres.recon_order_log_change WHERE period_start = ? "
    "GROUP BY change ORDER BY change"
)
SIGN = (
    "INSERT INTO meta.recon_signoff "
    "(tenant_id, period_start, period_end, signed_off_at, signed_off_by, note) "
    "VALUES (?, ?, ?, ?, ?, ?)"
)
REOPEN = "UPDATE meta.recon_signoff SET reopened_at = ?, reopened_by = ? WHERE signoff_id = ?"


def month(text: str) -> tuple[date, date]:
    """``2025-01`` -> the first and the last day of that month."""
    try:
        year, number = (int(part) for part in text.split("-"))
        start = date(year, number, 1)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r} is not a month; write YYYY-MM") from exc
    return start, date(year, number, calendar.monthrange(year, number)[1])


def period(text: str) -> tuple[date, date]:
    """``2025-01`` -> that month; ``2025-01:2026-10`` -> the first day of the
    first month and the last day of the last."""
    first, _, last = text.partition(":")
    start, end = month(first)
    if last:
        _, end = month(last)
    if end < start:
        raise argparse.ArgumentTypeError(f"{text!r} ends before it starts")
    return start, end


def label(start: date, end: date) -> str:
    """``2025-01``, or ``2025-01:2026-10`` for more than one month."""
    same = (start.year, start.month) == (end.year, end.month)
    return f"{start:%Y-%m}" if same else f"{start:%Y-%m}:{end:%Y-%m}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--period", type=period, help="YYYY-MM, or YYYY-MM:YYYY-MM")
    parser.add_argument("--reopen", action="store_true", help="withdraw the sign-off")
    parser.add_argument("--note")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--actor")
    args = parser.parse_args()

    if args.env_file:
        load_env_file(args.env_file)
    settings = SqlSettings.from_env()
    actor = args.actor or settings.user or getpass.getuser()
    with Database(settings) as db:
        if args.period is None:
            rows = db.execute(LIST, settings.tenant)
            print(f"sign-offs on {settings.describe()}")
            for start, end, at, by, reopened_at, reopened_by, note in rows:
                state = (
                    f"reopened {reopened_at:%Y-%m-%d %H:%M} UTC by {reopened_by}"
                    if reopened_at
                    else "in force"
                )
                print(
                    f"  {label(start, end)}  signed off {at:%Y-%m-%d %H:%M} UTC by {by}  ({state})"
                )
                if note:
                    print(f"           {note}")
            if not rows:
                print("  none: every period reads the latest copy of the order log")
            return 0

        start, end = args.period
        in_force = db.execute(IN_FORCE, settings.tenant, start, end)
        lines = db.scalar(ORDER_LINES, start, end)
        print(f"{label(start, end)} on {settings.describe()}: {lines} order lines read today")
        if args.reopen:
            if not in_force:
                print("  not signed off; nothing to reopen")
                return 1
            for change, n in db.execute(CHANGES, start):
                print(f"  {n} lines {change}; reopening lets the reconciliation read them")
            if args.apply:
                for signoff_id, _at, _by in in_force:
                    db.execute(REOPEN, utc_now(), actor, signoff_id)
                print(f"  -> reopened by {actor}")
        else:
            if in_force:
                _id, at, by = in_force[0]
                print(f"  already signed off {at:%Y-%m-%d %H:%M} UTC by {by}")
                for change, n in db.execute(CHANGES, start):
                    print(f"  {n} lines {change}")
                return 1
            overlap = db.execute(OVERLAP, settings.tenant, end, start, start, end)
            if overlap:
                for other_start, other_end in overlap:
                    print(
                        f"  overlaps the sign-off of {label(other_start, other_end)}; reopen that"
                    )
                return 1
            if end >= utc_now().date():
                print("  the period has not ended; it cannot be signed off yet")
                return 1
            if args.apply:
                now = utc_now()
                db.execute(SIGN, settings.tenant, start, end, now, actor, args.note)
                print(f"  -> signed off {now:%Y-%m-%d %H:%M} UTC by {actor}")
    if not args.apply:
        print("\nnothing changed; add --apply to write it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
