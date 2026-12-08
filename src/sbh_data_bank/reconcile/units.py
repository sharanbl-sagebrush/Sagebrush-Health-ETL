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
  2. a lot bought before the day, under an entity the patient is qualified
     for, on an account that buys for the dose's clinic (``QUALIFIED``);
  3. the same on an account of another clinic (``QUALIFIED``, with
     ``account_serves_clinic`` false);
  4. a lot bought before the day under an entity the patient is NOT
     qualified for (``NOT_QUALIFIED``): the drug is found, the patient is
     the finding;
  5. a lot dated on the day or up to ``AFTER_DAYS`` later
     (``BOUGHT_AFTER``): the stock on the shelf at the start is not in the
     wholesaler reports, so some drug is given before any purchase we hold.

* Within one of those, the latest lot before the day is taken first
  (developer, 2026-12-04: "assign the invoice from the day before the
  administration as much as possible"), and a lot gives no more units than
  it holds. Doses are served in date order.
* What no lot can give stays on the dose as ``NO_PURCHASE``.

Qualified means: on the entity's qualification list on that day for
STD891132 and STD891281; given at the CT clinic for STD06489, which has no
list (developer, 2026-12-07).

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
    "NOT_QUALIFIED",
    "NO_PURCHASE",
    "ORDER_LOG",
    "QUALIFIED",
    "RULE",
    "Dose",
    "Lot",
    "Match",
    "allocate",
    "net_credits",
    "reference",
]

#: The version of the rule, written on every row it produces.
RULE = "units-1"

#: How long after the administration a purchase may be dated and still be
#: assigned to it, flagged.
AFTER_DAYS = 7

ORDER_LOG = "invoice named by the order log"
QUALIFIED = "bought before, patient qualified under the entity"
NOT_QUALIFIED = "bought before, patient not qualified under the entity"
BOUGHT_AFTER = "purchase dated on or after the administration"
NO_PURCHASE = "no purchase left for this drug"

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
    qualified: frozenset[str]  # the entities' HRSA ids


@dataclass(frozen=True)
class Match:
    """Units of one dose taken from one lot, or left without one."""

    dose: Dose
    lot: Lot | None
    units: Decimal
    kind: str
    patient_qualified: bool | None = None
    account_serves_clinic: bool | None = None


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


def _qualifies(dose: Dose, lot: Lot) -> bool:
    if lot.entity == "STD06489":
        return dose.clinic == "CT"
    return lot.entity in dose.qualified


def _serves(dose: Dose, lot: Lot) -> bool:
    return bool(dose.clinic) and dose.clinic in lot.site


def _tier(dose: Dose, lot: Lot, named: set[tuple]) -> tuple[int, str] | None:
    """Where a lot stands for a dose, lowest first; ``None`` when the dose
    may not take from it."""
    if (lot.wholesaler, lot.account, lot.ref) in named and lot.ref:
        return 1, ORDER_LOG
    if lot.day < dose.day:
        if _qualifies(dose, lot):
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
            # Before the day: the latest first. On or after it: the nearest.
            distance = abs((dose.day - lot.day).days)
            ranked.append((tier[0], distance, lot.file_id, lot.line, tier[1], lot))
        ranked.sort(key=lambda r: r[:4])
        for _tier_no, _distance, _file, _line, kind, lot in ranked:
            if want <= 0:
                break
            taken = min(lot.left, want)
            lot.left -= taken
            want -= taken
            matches.append(Match(dose, lot, taken, kind, _qualifies(dose, lot), _serves(dose, lot)))
        if want > 0:
            matches.append(Match(dose, None, want, NO_PURCHASE))
    return matches
