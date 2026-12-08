"""The unit match (``reconcile.units``): no database, made-up records."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sbh_data_bank.reconcile import (
    BOUGHT_AFTER,
    NO_PURCHASE,
    NOT_QUALIFIED,
    ORDER_LOG,
    QUALIFIED,
    Dose,
    Lot,
    allocate,
    net_credits,
    reference,
)

D = Decimal


def lot(line, day, units, *, entity="STD891132", site="NV + SC", account=1, ref="", ndc="1"):
    return Lot(1, line, "ABC", account, entity, site, "J1", ndc, day, D(units), ref=ref)


def dose(line, day, units, *, clinic="NV", patient="p1", qualified=("STD891132",)):
    return Dose(2, line, day, clinic, patient, "DRUG", "J1", D(units), frozenset(qualified))


JAN = date(2025, 1, 10)


class TestAllocate:
    def test_a_dose_takes_the_latest_purchase_before_its_day(self):
        """Developer, 2026-12-04: the invoice from the day before, as much
        as possible."""
        lots = [lot(1, date(2025, 1, 2), 50), lot(2, date(2025, 1, 9), 50)]
        (m,) = allocate(lots, [dose(1, JAN, 30)])
        assert (m.lot.line, m.units, m.kind) == (2, D(30), QUALIFIED)
        assert m.patient_qualified and m.account_serves_clinic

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
        assert m.kind == QUALIFIED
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
