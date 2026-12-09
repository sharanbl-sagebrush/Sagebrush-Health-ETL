"""Matching what was given to what was bought, in billing units.

The developer's idea (2026-12-08): open a wholesaler invoice line into the
units it holds, by the CMS crosswalk, and let each administration take the
units it used, so that every 340B dispense names a purchase, its account and
its covered entity. Vials were the first thought; billing units are what both
sides are already counted in (an infusion uses part of a vial or several).

Nothing in the data says which vial a patient received, so a match is
ASSIGNED by rule, and the rule is here in one place:

* A purchase line is a ``Lot`` of units. An administration row is a ``Dose``.
  A dose takes units only from lots of its own billing code.
* The lots a dose may take from, in the order they are preferred:

  1. the invoice the logistics team's order log names for that patient,
     drug and day (``ORDER_LOG``): the one place that says which account
     bought one patient's drug;
  2. a lot bought before the day, or on it or the day after (developer,
     2026-12-08: acceptable "as long as that patient is qualified"; an
     invoice is dated when it is billed, not when the drug arrived), under
     an entity the patient is qualified for, on an account that buys for
     the dose's clinic (``QUALIFIED``);
  3. the same on an account of another clinic (``QUALIFIED``, with
     ``account_serves_clinic`` false);
  4. a lot bought before the day under an entity the patient is NOT
     qualified for (``NOT_QUALIFIED``): the drug is found, the patient is
     the finding;
  5. a lot dated two to ``AFTER_DAYS`` days later (``BOUGHT_AFTER``): the
     stock on the shelf at the start is not in the wholesaler reports, so
     some drug is given before any purchase we hold.

* Purchases on the other accounts (WAC, or no program stated) stand in the
  same pool as ``NON_340B`` lots (developer, 2026-12-09: patients on no
  list are assigned to the non-340B accounts). A dose prefers one bought
  by the day to a 340B lot the patient is not qualified for (between 3
  and 4), and one dated up to ``AFTER_DAYS`` later comes last. A dose
  whose patient is on no list (``Dose.outside``) takes from those lots
  only: it is here so that the non-340B stock is not given twice, and
  what it cannot find is ``NO_OTHER_PURCHASE``.
* A patient qualified under one of our entities who is given drug bought
  under another (a Fire Mesa patient, a Battleborn account) is not a
  finding for now (developer, 2026-12-09: "ignore the different entities
  for now by marking them as long as the patients are 340b qualified").
  Such a lot is ``QUALIFIED_ELSEWHERE``, preferred after the lots of the
  patient's own entity and before a non-340B one, and ``qualified_by``
  is ``BY_OTHER_ENTITY``. The order log's invoice is marked the same way.
* Within one of those, the latest lot before the day is taken first
  (developer, 2026-12-04: "assign the invoice from the day before the
  administration as much as possible"), and a lot gives no more units than
  it holds. Doses are served in date order.
* What no lot can give stays on the dose as ``NO_PURCHASE``.

Qualified means, and ``qualified_by`` says which:

* ``qualification list``: on the entity's work list on that day (STD891132
  and STD891281);
* ``CT clinic``: given at the CT clinic, for STD06489, which has no list
  (developer, 2026-12-07);
* ``Athena``: not on the entity's work list that day, but on the Athena
  eligibility list in a department of that entity, with an oldest
  qualifying event on or before the day and a newest one no more than
  eighteen months before it (developer, 2026-12-08: "technically all the
  patients present in Athena are qualified"; the work lists are kept by
  hand and miss people). Athena is a list of today and keeps only those
  two dates, so a newest event after the day stands for "qualified
  before and still": a lapse in between cannot be seen. A work
  list is preferred to Athena only in what the row says, not in which lot
  is taken. When Athena does not qualify the patient either,
  ``Dose.athena_note`` says why (the newest qualifying event is more than
  eighteen months back, say), and it is written beside the finding.

Pure functions over plain records: no database here, so the rule is tested
without one. ``scripts/reconcile_units.py`` reads the two sides and writes
the result.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

__all__ = [
    "AFTER_DAYS",
    "BOUGHT_AFTER",
    "BY_ATHENA",
    "BY_CLINIC",
    "BY_LIST",
    "BY_OTHER_ENTITY",
    "NON_340B",
    "NOT_QUALIFIED",
    "NO_OTHER_PURCHASE",
    "NO_PURCHASE",
    "ORDER_LOG",
    "QUALIFIED",
    "QUALIFIED_ELSEWHERE",
    "RULE",
    "SAME_DAYS",
    "Dose",
    "Lot",
    "Match",
    "allocate",
    "net_credits",
    "reference",
]

#: The version of the rule, written on every row it produces.
RULE = "units-7"

#: A purchase dated on the day or this many days after it is as good as one
#: dated before.
SAME_DAYS = 1
#: How long after the administration a purchase may be dated and still be
#: assigned to it, flagged.
AFTER_DAYS = 7

BY_LIST = "qualification list"
BY_CLINIC = "CT clinic"
BY_ATHENA = "Athena"
BY_OTHER_ENTITY = "qualified under another entity"

ORDER_LOG = "invoice named by the order log"
QUALIFIED = "bought before, patient qualified under the entity"
NOT_QUALIFIED = "bought before, patient not qualified under the entity"
QUALIFIED_ELSEWHERE = "bought before, patient qualified under another entity"
BOUGHT_AFTER = "purchase dated after the administration"
NO_PURCHASE = "no purchase left for this drug"
NON_340B = "non-340B purchase"
NO_OTHER_PURCHASE = "patient on no list, no non-340B purchase left"

ZERO = Decimal(0)


def reference(text: str | None) -> str:
    """An invoice or order number as two reports can be compared on it:
    trimmed, upper case, without leading zeros (``store.events._reference``)."""
    return (text or "").strip().upper().lstrip("0")


@dataclass
class Lot:
    """One purchase line as units of one billing code."""

    file_id: int
    line: int
    wholesaler: str
    account: int
    entity: str | None
    site: str
    hcpcs: str
    ndc: str | None
    day: date
    units: Decimal
    invoice_number: str | None = None
    ref: str = ""  # what the order log would write: the invoice or order number
    is_340b: bool = True
    left: Decimal = field(init=False)

    def __post_init__(self) -> None:
        self.left = self.units


@dataclass(frozen=True)
class Dose:
    """One administration row."""

    file_id: int
    line: int
    day: date
    clinic: str | None
    patient: str | None
    word: str  # the brand, as the order log names it
    hcpcs: str
    units: Decimal
    qualified: frozenset[str]  # the entities whose work list has the patient that day
    athena: frozenset[str] = frozenset()  # the entities Athena qualifies them for
    athena_note: str | None = None  # why Athena qualifies them for none, when it does not
    outside: bool = False  # the patient is on no list: non-340B lots only


@dataclass(frozen=True)
class Match:
    """Units of one dose taken from one lot, or left without one."""

    dose: Dose
    lot: Lot | None
    units: Decimal
    kind: str
    patient_qualified: bool | None = None
    account_serves_clinic: bool | None = None
    qualified_by: str | None = None


def net_credits(lots: Iterable[Lot]) -> list[Lot]:
    """Take each credit off the purchase it most likely returns.

    ABC and Cardinal print a return as a line of negative units with no
    pointer to the invoice (CuraScript names it, and is netted before this).
    A negative lot is taken off the latest earlier lots of the same account
    and NDC, and what it cannot find is dropped: it returns drug bought
    before the reports begin. Returns the lots that still hold units.
    """
    ordered = sorted(lots, key=lambda lot: (lot.day, lot.file_id, lot.line))
    by_key: dict[tuple, list[Lot]] = defaultdict(list)
    for lot in ordered:
        key = (lot.wholesaler, lot.account, lot.ndc, lot.hcpcs)
        if lot.units > 0:
            by_key[key].append(lot)
            continue
        owed = -lot.units
        for earlier in reversed(by_key[key]):
            if owed <= 0:
                break
            taken = min(earlier.left, owed)
            earlier.left -= taken
            owed -= taken
    kept = [lot for lot in ordered if lot.units > 0 and lot.left > 0]
    for lot in kept:
        lot.units = lot.left
    return kept


def _qualified_by(dose: Dose, lot: Lot) -> str | None:
    if lot.entity in dose.qualified:
        return BY_LIST
    if lot.entity == "STD06489" and dose.clinic == "CT":
        return BY_CLINIC
    if lot.entity in dose.athena:
        return BY_ATHENA
    if dose.qualified or dose.athena:
        return BY_OTHER_ENTITY
    return None


def _qualifies(dose: Dose, lot: Lot) -> bool:
    return _qualified_by(dose, lot) is not None


def _serves(dose: Dose, lot: Lot) -> bool:
    return bool(dose.clinic) and dose.clinic in lot.site


def _tier(dose: Dose, lot: Lot, named: set[tuple]) -> tuple[float, str] | None:
    """Where a lot stands for a dose, lowest first; ``None`` when the dose
    may not take from it."""
    days = (lot.day - dose.day).days
    is_named = (lot.wholesaler, lot.account, lot.ref) in named and bool(lot.ref)
    if not lot.is_340b:
        if is_named:
            return 1, NON_340B
        if days <= SAME_DAYS:
            return 3.5, NON_340B
        return (6, NON_340B) if days <= AFTER_DAYS else None
    if dose.outside:
        return None
    if is_named:
        return 1, ORDER_LOG
    if (lot.day - dose.day).days <= SAME_DAYS:
        by = _qualified_by(dose, lot)
        if by == BY_OTHER_ENTITY:
            return 3.3, QUALIFIED_ELSEWHERE
        if by is not None:
            return (2 if _serves(dose, lot) else 3), QUALIFIED
        return 4, NOT_QUALIFIED
    if (lot.day - dose.day).days <= AFTER_DAYS:
        return 5, BOUGHT_AFTER
    return None


def allocate(
    lots: Iterable[Lot],
    doses: Iterable[Dose],
    named: dict[tuple, set[tuple]] | None = None,
) -> list[Match]:
    """Assign every dose its units, by the rule in the module docstring.

    ``named`` is the order log: (patient, brand, day) -> the invoices it
    names for that infusion, each as (wholesaler, account, reference).
    Lots are consumed (``Lot.left``); pass fresh ones.
    """
    named = named or {}
    by_code: dict[str, list[Lot]] = defaultdict(list)
    for lot in lots:
        by_code[lot.hcpcs].append(lot)
    matches: list[Match] = []
    for dose in sorted(doses, key=lambda d: (d.day, d.file_id, d.line)):
        want = dose.units
        refs = named.get((dose.patient, dose.word, dose.day), set())
        ranked = []
        for lot in by_code.get(dose.hcpcs, ()):
            if lot.left <= 0:
                continue
            tier = _tier(dose, lot, refs)
            if tier is None:
                continue
            # Before the day: the latest first. On or after it: the nearest,
            # and only once nothing before it is left.
            days = (lot.day - dose.day).days
            ranked.append((tier[0], days >= 0, abs(days), lot.file_id, lot.line, tier[1], lot))
        ranked.sort(key=lambda r: r[:5])
        for _tier_no, _after, _distance, _file, _line, kind, lot in ranked:
            if want <= 0:
                break
            taken = min(lot.left, want)
            lot.left -= taken
            want -= taken
            by = _qualified_by(dose, lot) if lot.is_340b else None
            matches.append(Match(dose, lot, taken, kind, by is not None, _serves(dose, lot), by))
        if want > 0:
            none = NO_OTHER_PURCHASE if dose.outside else NO_PURCHASE
            matches.append(Match(dose, None, want, none))
    return matches
