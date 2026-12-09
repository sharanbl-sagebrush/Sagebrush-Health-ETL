"""The unit match (``reconcile.units``): no database, made-up records."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sbh_data_bank.reconcile import (
    BOUGHT_AFTER,
    BY_ATHENA,
    BY_CLINIC,
    BY_LIST,
    BY_OTHER_ENTITY,
    NO_OTHER_PURCHASE,
    NO_PURCHASE,
    NON_340B,
    NOT_QUALIFIED,
    ORDER_LOG,
    QUALIFIED,
    QUALIFIED_ELSEWHERE,
    Dose,
    Lot,
    allocate,
    net_credits,
    reference,
)

D = Decimal


def lot(line, day, units, *, entity="STD891132", site="NV + SC", account=1, ref="", ndc="1"):
    return Lot(1, line, "ABC", account, entity, site, "J1", ndc, day, D(units), ref=ref)


def dose(line, day, units, *, clinic="NV", patient="p1", qualified=("STD891132",), athena=()):
    return Dose(
        2,
        line,
        day,
        clinic,
        patient,
        "DRUG",
        "J1",
        D(units),
        frozenset(qualified),
        frozenset(athena),
    )


JAN = date(2025, 1, 10)


class TestAllocate:
    def test_a_dose_takes_the_latest_purchase_before_its_day(self):
        """Developer, 2026-12-04: the invoice from the day before, as much
        as possible."""
        lots = [lot(1, date(2025, 1, 2), 50), lot(2, date(2025, 1, 9), 50)]
        (m,) = allocate(lots, [dose(1, JAN, 30)])
        assert (m.lot.line, m.units, m.kind) == (2, D(30), QUALIFIED)
        assert m.patient_qualified and m.account_serves_clinic and m.qualified_by == BY_LIST

    def test_a_lot_gives_no_more_than_it_holds(self):
        lots = [lot(1, date(2025, 1, 2), 50), lot(2, date(2025, 1, 9), 20)]
        first, second = allocate(lots, [dose(1, JAN, 30)])
        assert (first.lot.line, first.units) == (2, D(20))
        assert (second.lot.line, second.units) == (1, D(10))
        assert lots[0].left == D(40) and lots[1].left == ZERO

    def test_two_doses_do_not_share_the_same_units(self):
        lots = [lot(1, date(2025, 1, 2), 40)]
        matches = allocate(lots, [dose(1, JAN, 30), dose(2, JAN, 30, patient="p2")])
        assert [(m.dose.line, m.units, m.kind) for m in matches] == [
            (1, D(30), QUALIFIED),
            (2, D(10), QUALIFIED),
            (2, D(20), NO_PURCHASE),
        ]

    def test_the_invoice_the_order_log_names_comes_first(self):
        """Even over a later purchase, and whatever its date."""
        lots = [lot(1, date(2025, 1, 2), 50, ref="INV7"), lot(2, date(2025, 1, 9), 50)]
        named = {("p1", "DRUG", JAN): {("ABC", 1, "INV7")}}
        (m,) = allocate(lots, [dose(1, JAN, 30)], named)
        assert (m.lot.line, m.kind) == (1, ORDER_LOG)

    def test_an_entity_the_patient_is_qualified_for_before_one_they_are_not(self):
        lots = [
            lot(1, date(2025, 1, 2), 50, entity="STD891132"),
            lot(2, date(2025, 1, 9), 50, entity="STD891281"),
        ]
        (m,) = allocate(lots, [dose(1, JAN, 30)])
        assert (m.lot.line, m.kind) == (1, QUALIFIED)

    def test_a_patient_who_is_not_qualified_is_still_given_a_purchase(self):
        """The drug is found; the patient is the finding."""
        (m,) = allocate([lot(1, date(2025, 1, 2), 50)], [dose(1, JAN, 30, qualified=())])
        assert m.kind == NOT_QUALIFIED and m.patient_qualified is False

    def test_std06489_has_no_list_and_qualifies_at_ct(self):
        lots = [lot(1, date(2025, 1, 2), 50, entity="STD06489", site="CT")]
        (m,) = allocate(lots, [dose(1, JAN, 30, clinic="CT", qualified=())])
        assert m.kind == QUALIFIED and m.qualified_by == BY_CLINIC
        lots = [lot(1, date(2025, 1, 2), 50, entity="STD06489", site="CT")]
        (m,) = allocate(lots, [dose(1, JAN, 30, clinic="NV", qualified=())])
        assert m.kind == NOT_QUALIFIED

    def test_an_account_of_the_clinic_before_an_account_of_another(self):
        lots = [lot(1, date(2025, 1, 9), 50, site="CT"), lot(2, date(2025, 1, 2), 50, site="NV")]
        (m,) = allocate(lots, [dose(1, JAN, 30)])
        assert m.lot.line == 2 and m.account_serves_clinic

    def test_a_purchase_dated_just_after_is_assigned_and_says_so(self):
        """The opening stock is not in the reports."""
        lots = [lot(1, date(2025, 1, 12), 50), lot(2, date(2025, 3, 1), 50)]
        matches = allocate(lots, [dose(1, JAN, 80)])
        assert [(m.kind, m.units) for m in matches] == [(BOUGHT_AFTER, D(50)), (NO_PURCHASE, D(30))]

    def test_a_purchase_dated_on_the_day_or_the_next_is_as_good_as_one_before(self):
        """Developer, 2026-12-08: yes, as long as the patient is qualified.
        One dated before is still taken first."""
        lots = [lot(1, JAN, 20), lot(2, date(2025, 1, 11), 20), lot(3, date(2025, 1, 3), 20)]
        matches = allocate(lots, [dose(1, JAN, 60)])
        assert [(m.lot.line, m.kind) for m in matches] == [
            (3, QUALIFIED),
            (1, QUALIFIED),
            (2, QUALIFIED),
        ]
        (m,) = allocate([lot(1, date(2025, 1, 12), 20)], [dose(1, JAN, 20)])
        assert m.kind == BOUGHT_AFTER

    def test_athena_qualifies_a_patient_the_work_list_missed_and_says_so(self):
        """Developer, 2026-12-08: the work lists are kept by hand."""
        lots = [lot(1, date(2025, 1, 2), 50, entity="STD891281")]
        (m,) = allocate(lots, [dose(1, JAN, 30, qualified=(), athena=("STD891281",))])
        assert (m.kind, m.patient_qualified, m.qualified_by) == (QUALIFIED, True, BY_ATHENA)
        lots = [lot(1, date(2025, 1, 2), 50, entity="STD891132")]
        (m,) = allocate(lots, [dose(1, JAN, 30, qualified=(), athena=("STD891281",))])
        assert (m.kind, m.qualified_by) == (QUALIFIED_ELSEWHERE, BY_OTHER_ENTITY)

    def test_a_patient_of_another_entity_is_marked_and_not_a_finding(self):
        """Developer, 2026-12-09: ignore the different entities for now, as
        long as the patient is 340B qualified. Their own entity's lot is
        still taken first, and a non-340B lot only after."""
        own = lot(1, date(2025, 1, 2), 10, entity="STD891281")
        other = lot(2, date(2025, 1, 9), 10)
        wac = lot(3, date(2025, 1, 9), 10, account=9)
        wac.is_340b = False
        d = dose(1, JAN, 30, qualified=("STD891281",))
        first, second, third = allocate([own, other, wac], [d])
        assert (first.lot.line, first.kind) == (1, QUALIFIED)
        assert (second.lot.line, second.kind) == (2, QUALIFIED_ELSEWHERE)
        assert second.patient_qualified and second.qualified_by == BY_OTHER_ENTITY
        assert third.lot.line == 3

    def test_another_billing_code_is_another_drug(self):
        other = Lot(1, 1, "ABC", 1, "STD891132", "NV", "J2", "9", date(2025, 1, 2), D(50))
        (m,) = allocate([other], [dose(1, JAN, 30)])
        assert m.kind == NO_PURCHASE and m.lot is None

    def test_doses_are_served_in_date_order_whatever_order_they_come_in(self):
        lots = [lot(1, date(2025, 1, 2), 30)]
        late, early = dose(1, date(2025, 2, 1), 30), dose(2, JAN, 30, patient="p2")
        matches = allocate(lots, [late, early])
        assert [(m.dose.line, m.kind) for m in matches] == [(2, QUALIFIED), (1, NO_PURCHASE)]


ZERO = D(0)


class TestNetCredits:
    def test_a_return_comes_off_the_latest_earlier_purchase_of_that_ndc(self):
        lots = [
            lot(1, date(2025, 1, 2), 50),
            lot(2, date(2025, 1, 5), 20),
            lot(3, date(2025, 1, 8), -30),
            lot(4, date(2025, 1, 9), 10),
        ]
        kept = net_credits(lots)
        assert [(k.line, k.units) for k in kept] == [(1, D(40)), (4, D(10))]

    def test_a_return_of_another_account_or_ndc_touches_nothing(self):
        lots = [lot(1, date(2025, 1, 2), 50), lot(2, date(2025, 1, 8), -30, account=2)]
        assert [(k.line, k.units) for k in net_credits(lots)] == [(1, D(50))]

    def test_a_return_with_nothing_before_it_is_dropped(self):
        lots = [lot(1, date(2025, 1, 2), -30), lot(2, date(2025, 1, 8), 50)]
        assert [(k.line, k.units) for k in net_credits(lots)] == [(2, D(50))]


def test_a_reference_is_compared_without_leading_zeros_or_case():
    assert reference(" 00ab12 ") == "AB12" and reference(None) == ""


class TestAthenaSays:
    """``scripts/reconcile_units.athena_says``: the developer's rule of
    2026-12-08: an oldest qualifying event on or before the day and a
    newest one no more than eighteen months before it. A row here is the
    entity and the newest event, or the entity, the oldest and the newest."""

    DAY, FLOOR = date(2025, 6, 1), date(2023, 12, 1)

    def test_qualified_before_the_day_and_again_after_it_qualifies(self):
        _m, (entities, note) = self._says(("STD891281", date(2024, 1, 1), date(2026, 5, 1)))
        assert entities == {"STD891281"} and note is None

    def test_a_first_event_after_the_day_does_not(self):
        m, (entities, note) = self._says(("STD891281", date(2025, 6, 2), date(2026, 5, 1)))
        assert not entities and note == m.TOO_NEW

    def _says(self, *rows):
        import importlib.util
        from pathlib import Path

        path = Path(__file__).resolve().parents[2] / "scripts" / "reconcile_units.py"
        spec = importlib.util.spec_from_file_location("reconcile_units", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        full = [(r[0], r[1] if len(r) == 3 else None, r[-1], self.DAY, self.FLOOR) for r in rows]
        return module, module.athena_says(full)

    def test_a_newest_event_inside_eighteen_months_qualifies_for_the_department_s_entity(self):
        _m, (entities, note) = self._says(("STD891281", date(2024, 3, 1)))
        assert entities == {"STD891281"} and note is None

    def test_a_newest_event_older_than_that_is_said_so(self):
        m, (entities, note) = self._says(("STD891281", date(2023, 11, 30)))
        assert not entities and note == m.TOO_OLD

    def test_one_row_that_qualifies_is_enough(self):
        _m, (entities, note) = self._says(("STD891281", date(2020, 1, 1)), ("STD891132", self.DAY))
        assert entities == {"STD891132"} and note is None

    def test_the_other_reasons(self):
        m, (_e, note) = self._says(("STD891281", date(2025, 6, 2)))
        assert note == m.TOO_NEW
        m, (_e, note) = self._says(("STD891281", None))
        assert note == m.NO_DATE
        m, (_e, note) = self._says((None, date(2025, 1, 1)))
        assert note == m.OTHER_DEPARTMENT
        m, (_e, note) = self._says()
        assert note == m.NOT_FOUND


class TestNon340B:
    """Developer, 2026-12-09: patients on no list are assigned to the
    non-340B accounts, and those purchases stand in the same pool."""

    @staticmethod
    def _other(line, day, units):
        made = lot(line, day, units, account=9)
        made.is_340b = False
        return made

    @staticmethod
    def _outside(line, day, units):
        made = dose(line, day, units, qualified=())
        return Dose(**{**made.__dict__, "outside": True})

    def test_a_qualified_patient_takes_the_340b_lot_first(self):
        lots = [lot(1, date(2025, 1, 9), 30), self._other(2, date(2025, 1, 9), 30)]
        (m,) = allocate(lots, [dose(1, JAN, 30)])
        assert (m.lot.line, m.kind) == (1, QUALIFIED)

    def test_a_patient_not_qualified_takes_the_non_340b_lot_before_a_340b_one(self):
        lots = [lot(1, date(2025, 1, 9), 30), self._other(2, date(2025, 1, 2), 30)]
        (m,) = allocate(lots, [dose(1, JAN, 30, qualified=())])
        assert (m.lot.line, m.kind, m.patient_qualified) == (2, NON_340B, False)

    def test_a_qualified_patient_with_no_340b_lot_left_takes_the_non_340b_one(self):
        (m,) = allocate([self._other(2, date(2025, 1, 2), 30)], [dose(1, JAN, 30)])
        assert m.kind == NON_340B and m.qualified_by is None

    def test_a_patient_on_no_list_never_takes_a_340b_lot(self):
        lots = [lot(1, date(2025, 1, 9), 30), self._other(2, date(2025, 1, 2), 10)]
        first, second = allocate(lots, [self._outside(1, JAN, 30)])
        assert (first.kind, first.units) == (NON_340B, D(10))
        assert (second.kind, second.lot, second.units) == (NO_OTHER_PURCHASE, None, D(20))
        assert lots[0].left == D(30)

    def test_the_non_340b_stock_is_not_given_twice(self):
        lots = [self._other(2, date(2025, 1, 2), 30)]
        doses = [self._outside(1, date(2025, 1, 5), 30), dose(2, JAN, 30)]
        first, second = allocate(lots, doses)
        assert first.kind == NON_340B and second.kind == NO_PURCHASE
