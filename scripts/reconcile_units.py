"""Match every 340B administration to a purchase, in billing units.

    python scripts/reconcile_units.py --env-file .env            # compute and report
    python scripts/reconcile_units.py --env-file .env --apply    # and write the result

Reads the event views, runs ``reconcile.units.allocate`` (the rule is in
that module's docstring) and, with ``--apply``, replaces
``pres.recon_unit_match`` with the result in one transaction: one row per
administration row and purchase line it took units from, and one row for
whatever units found no purchase.

What stands on each side:

* Purchases: the clinic accounts' 340B lines from ``pres.recon_purchase_order``
  whose purchase date is from ``--opening`` to the cut-off. A CuraScript
  chain is one lot of its net units on its first sale line; an ABC or
  Cardinal return is taken off the latest earlier purchase of that account
  and NDC. The reconciliation is of January 2025 on
  (developer, 2026-12-08; HRSA asks for the last six months and goes
  further back only on a deficiency). The purchases from ``--opening``
  (August 2024, where the wholesaler reports begin) to the end of 2024
  stand in as the stock January opened with: the clinics bought far more
  Cimzia and Benlysta in late 2024 than they gave, and lived off it
  through 2025 (developer, 2026-12-09: "let's do it and flag them as
  taken from 2024"). The administrations of 2024 consume that stock
  first, so it is not given twice; only rows of the period are reported
  and written, and a row whose purchase is dated before 2025 carries
  ``purchase_before_period``.
* Purchases on the other accounts of the same wholesalers (WAC, or no
  program stated) stand beside them as non-340B lots (developer,
  2026-12-09), and the buy-and-bill rows of patients on no list
  (``drug_source`` = ``not 340B``) take from those only, so that stock is
  not given twice.
* Administrations: buy-and-bill rows whose patient is on the Athena
  qualification list and whose drug was not FPCC's (``drug_source`` =
  ``340B``). A row that the logistics team's FPCC sheets answer (same
  patient and brand, on the infusion date, within seven days of it, or
  within ninety days of an order that has no infusion date) is FPCC's drug
  as well (developer, 2026-12-08) and takes no purchase.

Only rows of the period (2025-01-01 to the cut-off) are written.

PHI: prints counts, units and category values. The table holds WeInfuse's
patient identifier and no name.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sbh_data_bank.commit.engine import utc_now  # noqa: E402
from sbh_data_bank.reconcile import (  # noqa: E402
    BY_OTHER_ENTITY,
    NON_340B,
    ORDER_LOG,
    QUALIFIED,
    QUALIFIED_ELSEWHERE,
    RULE,
    Dose,
    Lot,
    Match,
    allocate,
    net_credits,
    reference,
)
from sbh_data_bank.store.config import SqlSettings, load_env_file  # noqa: E402
from sbh_data_bank.store.connection import Database  # noqa: E402
from sbh_data_bank.store.events import _first_word, _name_key  # noqa: E402

PERIOD_START = date(2025, 1, 1)
CUT_OFF = date(2026, 10, 20)

NO_CODE = "no billing code on the administration"
NEVER_BOUGHT = "drug never bought on a 340B clinic account"
CLEAN = (ORDER_LOG, QUALIFIED, QUALIFIED_ELSEWHERE)
OTHER_ENTITY = "reconciled, patient qualified under another entity"
FPCC_LOGISTICS = "FPCC drug (logistics FPCC list)"

LOTS = """
SELECT c.source_file_id, c.line_number, c.wholesaler, TRY_CAST(c.account_number AS BIGINT),
    c.covered_entity, c.account_site, c.hcpcs_code, c.ndc, c.purchase_date, c.billing_units,
    c.chain_net_billing_units, c.line_kind, c.invoice_number, c.order_number,
    c.original_invoice_number, c.invoice_date
FROM pres.recon_purchase_order AS c
WHERE c.hcpcs_code IS NOT NULL AND c.purchase_date BETWEEN ? AND ?
    AND CASE WHEN c.program = '340B' THEN 1 ELSE 0 END = ?
"""
WORD = _first_word("a.drug_name")
DOSES = f"""
SELECT a.source_file_id, a.line_number, a.administration_date, a.clinic, a.patient_identifier,
    CAST({WORD} AS VARCHAR(100)), a.hcpcs_code, a.billing_units,
    CAST(a.qualified_std891132 AS INT), CAST(a.qualified_std891281 AS INT), a.drug_source
FROM pres.event_administration AS a
WHERE a.inventory_type = 'Buy & Bill' AND a.drug_source IN ('340B', 'not 340B')
    AND a.administration_date BETWEEN ? AND ?
"""
NAMED = """
SELECT k.patient_identifier, CAST(k.product_word AS VARCHAR(100)), k.administration_date,
    k.wholesaler, k.account_number, k.matched_ref
FROM pres.recon_order_link AS k
WHERE k.administration_match = 'administered' AND k.matched_ref IS NOT NULL
"""
FPCC = f"""
SELECT DISTINCT a.source_file_id, a.line_number
FROM pres.event_administration AS a
JOIN pres.logistics_buybill_fpcc_orders AS f
    ON {_name_key("f.patient_name")} = {_name_key("a.patient_name")}
    AND {_first_word("f.product_name")} = {WORD}
WHERE a.inventory_type = 'Buy & Bill' AND a.drug_source = '340B'
    AND a.administration_date BETWEEN ? AND ?
    AND {_name_key("f.patient_name")} <> ''
    AND (ABS(DATEDIFF(DAY, f.infusion_date, a.administration_date)) <= 7
        OR (f.infusion_date IS NULL
            AND DATEDIFF(DAY, f.order_date, a.administration_date) BETWEEN 0 AND 90))
"""
# Athena qualifies a patient for the entity of their department when their
# oldest qualifying event is on or before the day and their newest is no
# more than eighteen months before it. One row per Athena row of the
# patient: the department's entity (NULL when it is not one of ours), the
# oldest and the newest event, the day and the day eighteen months before it.
ATHENA = f"""
SELECT a.source_file_id, a.line_number, m.covered_entity, t.ptnt_dt_f_ldst_qlfyng_vnt,
    t.ptnt_dt_f_nwst_qlfyng_vnt, a.administration_date,
    DATEADD(MONTH, -18, a.administration_date)
FROM pres.event_administration AS a
JOIN pres.ehr_athena_eligibility AS t
    ON t.patientdob = a.patient_dob
    AND {_name_key("t.patient_lastname + t.patient_firstname")} = {_name_key("a.patient_name")}
LEFT JOIN pres.reference_entity_location_map AS m
    ON m.source = 'ehr.athena.eligibility' AND m.value_1 = t.curr_dprtmnt
WHERE a.inventory_type = 'Buy & Bill' AND a.drug_source = '340B'
    AND a.administration_date BETWEEN ? AND ?
"""
TOO_OLD = "Athena: newest qualifying date more than 18 months before the infusion"
TOO_NEW = "Athena: first qualifying date after the infusion"
NO_DATE = "Athena: no qualifying date"
OTHER_DEPARTMENT = "Athena: qualified in a department of no entity of ours"
NOT_FOUND = "Athena: patient not found by name and date of birth"
ON_NO_LIST = "patient on no qualification list"


def athena_says(rows: list[tuple]) -> tuple[frozenset[str], str | None]:
    """The entities Athena qualifies one administration's patient for, and,
    when it qualifies them for none, why: the reason nearest to qualifying."""
    entities = set()
    reasons = set()
    for entity, oldest, newest, day, floor in rows:
        oldest, newest = oldest or newest, newest or oldest
        if newest is None:
            reasons.add(NO_DATE)
        elif oldest > day:
            reasons.add(TOO_NEW)
        elif newest < floor:
            reasons.add(TOO_OLD)
        elif entity is None:
            reasons.add(OTHER_DEPARTMENT)
        else:
            entities.add(entity)
    if entities:
        return frozenset(entities), None
    for reason in (OTHER_DEPARTMENT, TOO_OLD, TOO_NEW, NO_DATE):
        if reason in reasons:
            return frozenset(), reason
    return frozenset(), NOT_FOUND


INSERT = (
    "INSERT INTO pres.recon_unit_match (match_rule, computed_at, administration_file_id, "
    "administration_line, administration_date, clinic, patient_identifier, hcpcs_code, "
    "administered_units, matched_units, match, patient_qualified, account_serves_clinic, "
    "invoice_file_id, invoice_line, wholesaler, account_number, account_entity, invoice_number, "
    "invoice_ndc, purchase_date, days_from_purchase, qualified_by, qualification_note, "
    "purchase_before_period) VALUES (" + ", ".join("?" * 25) + ")"
)


def read_lots(db: Database, opening: date, is_340b: bool = True) -> tuple[list[Lot], set[str]]:
    """The clinic purchases of one kind as lots, and every code they held."""
    raw: list[Lot] = []
    chains: dict[tuple, list] = defaultdict(list)
    codes: set[str] = set()
    for row in db.execute(LOTS, opening, CUT_OFF, int(is_340b)):
        (file_id, line, wholesaler, account, entity, site, hcpcs, ndc, day, units, net, kind) = row[
            :12
        ]
        invoice, order, original, invoice_date = row[12:]
        if units and units > 0:
            codes.add(hcpcs)
        if wholesaler == "CuraScript":
            key = (account, reference(original or invoice), ndc)
            chains[key].append((invoice_date, file_id, line, kind, row))
            continue
        if not units:
            continue
        raw.append(
            Lot(
                file_id,
                line,
                wholesaler,
                account,
                entity,
                site or "",
                hcpcs,
                ndc,
                day,
                Decimal(units),
                invoice_number=invoice,
                ref=reference(invoice),
                is_340b=is_340b,
            )
        )
    lots = net_credits(raw)
    for lines in chains.values():
        sales = sorted(entry for entry in lines if entry[3] == "sale")
        if not sales:
            continue
        row = sales[0][4]
        net = row[10]
        if not net or net <= 0:
            continue
        lots.append(
            Lot(
                row[0],
                row[1],
                row[2],
                row[3],
                row[4],
                row[5] or "",
                row[6],
                row[7],
                row[8],
                Decimal(net),
                invoice_number=row[12],
                ref=reference(row[13]),
                is_340b=is_340b,
            )
        )
    return lots, codes


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--opening", type=date.fromisoformat, default=date(2024, 8, 1))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.env_file:
        load_env_file(args.env_file)
    settings = SqlSettings.from_env()
    print(f"unit match ({RULE}) on {settings.describe()}, purchases from {args.opening}")
    with Database(settings) as db:
        lots, codes = read_lots(db, args.opening)
        supply = sum(lot.units for lot in lots)
        others, _ = read_lots(db, args.opening, is_340b=False)
        fpcc = {(r[0], r[1]) for r in db.execute(FPCC, args.opening, CUT_OFF)}
        named: dict[tuple, set[tuple]] = defaultdict(set)
        for patient, word, day, wholesaler, account, ref in db.execute(NAMED):
            named[(patient, word, day)].add((wholesaler, account, ref))
        athena: dict[tuple, list[tuple]] = defaultdict(list)
        for file_id, line, *rest in db.execute(ATHENA, args.opening, CUT_OFF):
            athena[(file_id, line)].append(tuple(rest))
        doses: list[Dose] = []
        aside: list[tuple[Dose, str]] = []
        for row in db.execute(DOSES, args.opening, CUT_OFF):
            file_id, line, day, clinic, patient, word, hcpcs, units, q132, q281, source = row
            outside = source != "340B"
            qualified = frozenset(e for e, q in (("STD891132", q132), ("STD891281", q281)) if q)
            d = Dose(
                file_id,
                line,
                day,
                clinic,
                patient,
                word,
                hcpcs or "",
                Decimal(units or 0),
                qualified,
                *athena_says(athena.get((file_id, line), [])),
                outside=outside,
            )
            if outside:
                if hcpcs and units and hcpcs in codes:
                    doses.append(d)
            elif (file_id, line) in fpcc:
                aside.append((d, FPCC_LOGISTICS))
            elif not hcpcs or not units:
                aside.append((d, NO_CODE))
            elif hcpcs not in codes:
                aside.append((d, NEVER_BOUGHT))
            else:
                doses.append(d)
        matches = allocate(lots + others, doses, named)
        matches += [Match(d, None, d.units, kind) for d, kind in aside]
        report(matches, lots, supply, others)
        if args.apply:
            write(db, matches)
            print("\n-> pres.recon_unit_match replaced")
        else:
            print("\nnothing written; add --apply to replace pres.recon_unit_match")
    return 0


def in_period(m: Match) -> bool:
    return m.dose.day >= PERIOD_START


def report(matches: list[Match], lots: list[Lot], supply: Decimal, others: list[Lot]) -> None:
    everything = [m for m in matches if in_period(m)]
    period = [m for m in everything if not m.dose.outside]
    outside: dict[tuple, list[Match]] = defaultdict(list)
    for m in everything:
        if m.dose.outside:
            outside[(m.dose.patient, m.dose.word, m.dose.day)].append(m)
    found = [k for k, parts in outside.items() if all(p.lot is not None for p in parts)]
    print(
        f"\npatients on no list, drugs of the 340B codes: {len(outside)} infusions "
        f"({len({k[0] for k in outside})} patients), {len(found)} matched to a non-340B "
        f"purchase ({len({k[0] for k in found})} patients)"
    )
    print(
        f"non-340B units bought: {sum(lot.units for lot in others):,.0f}, "
        f"left: {sum(lot.left for lot in others):,.0f}"
    )
    rows = Counter()
    units: Counter = Counter()
    people: dict[str, set] = defaultdict(set)
    for m in period:
        rows[m.kind] += 1
        units[m.kind] += m.units
        people[m.kind].add(m.dose.patient)
    by: Counter = Counter()
    for m in period:
        if m.qualified_by:
            by[m.qualified_by] += m.units
    total = sum(units.values()) or Decimal(1)
    print(f"\nadministered units of the period by match ({len(period)} rows)")
    for kind, n in sorted(units.items(), key=lambda kv: -kv[1]):
        print(
            f"  {n:>14,.0f}  {100 * n / total:5.1f}%  {rows[kind]:>6} rows  "
            f"{len(people[kind]):>5} patients  {kind}"
        )

    print(
        "  units to a qualified patient, by what says so:", {k: f"{v:,.0f}" for k, v in by.items()}
    )

    # An infusion is one patient, brand and day. It is reconciled when every
    # unit of its drug rows came from a purchase the patient is qualified for.
    infusions: dict[tuple, list[Match]] = defaultdict(list)
    for m in period:
        infusions[(m.dose.patient, m.dose.word, m.dose.day)].append(m)
    states = Counter()
    by_entity = Counter()
    state_people: dict[str, set] = defaultdict(set)
    quarters: dict[str, Counter] = defaultdict(Counter)
    quarter_people: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for (patient, _word, day), parts in infusions.items():
        drug = [p for p in parts if p.kind not in (NO_CODE, NEVER_BOUGHT)]
        if any(p.kind == FPCC_LOGISTICS for p in parts):
            state = "set aside: FPCC drug (logistics FPCC list)"
        elif not drug:
            state = "set aside: only drugs never bought on a 340B account, or no code"
        elif all(p.kind in CLEAN and p.patient_qualified for p in drug):
            other = any(p.qualified_by == BY_OTHER_ENTITY for p in drug)
            state = OTHER_ENTITY if other else "reconciled"
            by_entity[max(drug, key=lambda p: p.units).lot.entity] += 1
        elif all(p.kind == NON_340B or (p.kind in CLEAN and p.patient_qualified) for p in drug):
            state = "matched to a non-340B purchase"
        elif all(p.lot is not None for p in drug):
            state = "purchase assigned, with a finding"
        elif any(p.lot is not None for p in drug):
            state = "partly without a purchase"
        else:
            state = "no purchase"
        states[state] += 1
        state_people[state].add(patient)
        if not state.startswith("set aside"):
            quarter = f"{day.year} Q{(day.month + 2) // 3}"
            quarters[quarter][state] += 1
            quarter_people[quarter][state].add(patient)
    counted = sum(n for s, n in states.items() if not s.startswith("set aside"))
    print(f"\ninfusions of the period ({len(infusions)})")
    for state, n in states.most_common():
        share = "" if state.startswith("set aside") else f"  {100 * n / counted:5.1f}%"
        print(f"  {n:>6}{share}  {len(state_people[state]):>5} patients  {state}")
    print("  reconciled, by the entity of the account:", dict(sorted(by_entity.items())))
    open_states = [s for s in state_people if not s.startswith("set aside")]
    everyone = set().union(*(state_people[s] for s in open_states))
    short = set().union(
        *(state_people[s] for s in open_states if s not in ("reconciled", OTHER_ENTITY))
    )
    print(f"  patients with every infusion reconciled: {len(everyone - short)} of {len(everyone)}")
    print("\ninfusions reconciled by quarter, and the patients who had them")
    for quarter in sorted(quarters):
        q, total_q = quarters[quarter], sum(quarters[quarter].values())
        rec = q["reconciled"] + q[OTHER_ENTITY]
        seen = set().union(*quarter_people[quarter].values())
        done = quarter_people[quarter]["reconciled"] | quarter_people[quarter][OTHER_ENTITY]
        print(
            f"  {quarter}: {rec:>5} of {total_q:>5} infusions "
            f"{100 * rec / total_q:5.1f}%, "
            f"non-340B {q['matched to a non-340B purchase']:>4}, both "
            f"{100 * (rec + q['matched to a non-340B purchase']) / total_q:5.1f}%   "
            f"{len(done):>5} of {len(seen):>5} patients"
        )

    findings = Counter()
    for m in period:
        if m.kind == NON_340B:
            continue
        if m.lot is not None and not (m.kind in CLEAN and m.patient_qualified):
            why = m.kind if m.kind != ORDER_LOG else f"{ORDER_LOG}, patient not qualified"
            findings[(why, m.lot.entity, m.dose.clinic)] += m.units
    notes: Counter = Counter()
    note_people: dict[str, set] = defaultdict(set)
    note_infusions: dict[str, set] = defaultdict(set)
    for m in period:
        if m.lot is not None and m.lot.is_340b and not m.patient_qualified:
            note = m.dose.athena_note or "Athena qualifies them under another entity"
            notes[note] += m.units
            note_people[note].add(m.dose.patient)
            note_infusions[note].add((m.dose.patient, m.dose.word, m.dose.day))
    print("\nunits to a patient not qualified under the account's entity, by what Athena says")
    for note, n in notes.most_common():
        print(
            f"  {n:>14,.0f}  {len(note_infusions[note]):>5} infusions  "
            f"{len(note_people[note]):>5} patients  {note}"
        )
    early = [m for m in period if m.lot is not None and m.lot.day < PERIOD_START]
    early_infusions = {(m.dose.patient, m.dose.word, m.dose.day) for m in early}
    print(
        f"taken from 2024 purchases: {sum(m.units for m in early):,.0f} units, "
        f"{len(early_infusions)} infusions, {len({k[0] for k in early_infusions})} patients"
    )
    by_quarter: Counter = Counter()
    for _patient, _word, day in early_infusions:
        by_quarter[f"{day.year} Q{(day.month + 2) // 3}"] += 1
    print("  infusions by quarter:", dict(sorted(by_quarter.items())))

    print("\nunits assigned with a finding, by entity of the account and clinic")
    for (why, entity, clinic), n in sorted(findings.items(), key=lambda kv: -kv[1])[:14]:
        print(f"  {n:>14,.0f}  {entity}  {clinic}  {why}")

    left: Counter = Counter()
    held: Counter = Counter()
    for lot in lots:
        key = (lot.entity, "before the period" if lot.day < PERIOD_START else "in the period")
        left[key] += lot.left
        held[key] += lot.units
    print(f"\npurchased units ({supply:,.0f}) and what no administration took")
    for key in sorted(held, key=str):
        print(f"  {key[0]}  bought {key[1]}: {held[key]:>12,.0f} units, {left[key]:>12,.0f} left")


def write(db: Database, matches: list[Match]) -> None:
    now: datetime = utc_now()
    rows = []
    for m in matches:
        if not in_period(m):
            continue
        d, lot = m.dose, m.lot
        rows.append(
            (
                RULE,
                now,
                d.file_id,
                d.line,
                d.day,
                d.clinic,
                d.patient,
                d.hcpcs or None,
                d.units,
                m.units if lot is not None else Decimal(0),
                m.kind,
                m.patient_qualified,
                m.account_serves_clinic,
                lot.file_id if lot else None,
                lot.line if lot else None,
                lot.wholesaler if lot else None,
                lot.account if lot else None,
                lot.entity if lot else None,
                lot.invoice_number if lot else None,
                lot.ndc if lot else None,
                lot.day if lot else None,
                (d.day - lot.day).days if lot else None,
                m.qualified_by,
                ON_NO_LIST
                if d.outside
                else (
                    "qualified under " + " + ".join(sorted(d.qualified | d.athena))
                    if m.qualified_by == BY_OTHER_ENTITY
                    else (d.athena_note if lot is not None and not m.patient_qualified else None)
                ),
                (lot.day < PERIOD_START) if lot else None,
            )
        )
    with db.transaction() as cursor:
        cursor.execute("DELETE FROM pres.recon_unit_match")
        cursor.fast_executemany = True
        for start in range(0, len(rows), 5000):
            cursor.executemany(INSERT, rows[start : start + 5000])
    print(f"\n{len(rows)} rows")


if __name__ == "__main__":
    raise SystemExit(main())
