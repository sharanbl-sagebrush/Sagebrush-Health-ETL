"""The common event views (``store.events``)."""

from __future__ import annotations

import re

from sbh_data_bank.store.events import EVENT_VIEWS, event_statements


class TestEventStatements:
    """Three views over the per-source views. No database here: what is
    checked is the shape of the DDL the migration will run."""

    def test_one_guarded_statement_per_view(self):
        statements = event_statements()
        assert len(statements) == len(EVENT_VIEWS) == 12
        for (name, (needs, _body)), sql in zip(EVENT_VIEWS.items(), statements, strict=True):
            assert sql.startswith("IF OBJECT_ID(")
            assert f"CREATE OR ALTER VIEW {name} AS" in sql
            for obj in needs:
                assert f"OBJECT_ID('{obj}') IS NOT NULL" in sql

    def test_quotes_inside_the_exec_string_are_doubled(self):
        for sql in event_statements():
            inner = sql[sql.index("EXEC(N'") + len("EXEC(N'") : -2]
            assert not re.search(r"(?<!')'(?!')", inner)

    def test_every_object_a_view_reads_is_in_its_guard(self):
        for _name, (needs, body) in EVENT_VIEWS.items():
            read = set(re.findall(r"(?:FROM|JOIN)\s+((?:pres|typed|curated|meta)\.\w+)", body))
            assert read <= set(needs)

    def test_the_crosswalk_quarter_is_the_one_the_file_is_named_for(self):
        """The October 2026 file's as-of is its upload folder, 2026-11-17;
        the quarter comes from the name, and from the as-of only when the
        name gives no month. Every file is read whole from ``typed``: the
        current view cannot say which factor was in force on a date."""
        needs, body = EVENT_VIEWS["pres.reference_cms_asp_crosswalk_quarter"]
        assert "typed.reference_cms_asp_crosswalk" in needs and "meta.source_file" in needs
        assert "LEFT(s.file_name, CHARINDEX(' ASP', s.file_name) - 1)" in body
        assert "CHARINDEX(' ASP', s.file_name) > 1" in body  # LEFT(x, -1) is an error
        assert re.search(r"COALESCE\(TRY_CONVERT\(DATE, .*\), s\.as_of\)", body)
        # a held or refused file has no typed rows and is never its quarter
        assert "AND EXISTS (" in body
        # two loaded files of one quarter: the later as-of
        assert "PARTITION BY f.quarter_start" in body
        assert "ORDER BY f.as_of DESC, f.source_file_id DESC" in body
        # it stands inside another query as it is
        assert not body.lstrip().startswith("WITH")

    def test_the_crosswalk_quarters_come_before_the_purchases(self):
        names = list(EVENT_VIEWS)
        quarter = "pres.reference_cms_asp_crosswalk_quarter"
        assert names.index(quarter) < names.index("pres.event_purchase")
        assert quarter in EVENT_VIEWS["pres.event_purchase"][0]

    def test_a_purchase_carries_billing_units_beside_its_packages(self):
        """Packages x the factor of the quarter the invoice is dated in. The
        package quantity, NDC and amount stay as delivered: a manufacturer is
        answered per NDC in packages, an administration in units."""
        _needs, body = EVENT_VIEWS["pres.event_purchase"]
        final = body[body.rindex("SELECT p.source_key") :]
        for column in ("p.ndc", "p.quantity", "p.amount", "m.covered_entity", "m.program"):
            assert column in final
        for column in (
            "hcpcs_code",
            "labeler_name",
            "billunitspkg",
            "billing_units",
            "crosswalk_quarter",
            "conversion_status",
        ):
            assert re.search(rf"\b{column}\b", final)
        assert "p.quantity * x.billunitspkg" in final
        assert (
            "DATEFROMPARTS(YEAR(p.invoice_date), ((MONTH(p.invoice_date) - 1) / 3) * 3 + 1, 1)"
            in body
        )

    def test_a_purchase_takes_the_account_row_in_force_on_its_invoice_date(self):
        """Dr. Raj, 2026-12-07: STD06489 was paused on 2025-07-17 and the
        clinics' accounts bought under another entity afterwards. An account
        has one map row per period, both ends inclusive, an empty end open."""
        _needs, body = EVENT_VIEWS["pres.event_purchase"]
        join = body[body.index("LEFT JOIN pres.reference_entity_account_map AS m") :]
        assert "(m.effective_from IS NULL OR p.invoice_date >= m.effective_from)" in join
        assert "(m.effective_to IS NULL OR p.invoice_date <= m.effective_to)" in join

    def test_the_order_log_is_one_list_from_two_workbooks(self):
        """January and February 2026 are in both workbooks (516 rows); the
        current one answers from 2026-01-01 and the archive before it. A row
        of the archive with no order date is kept: nothing else holds it."""
        needs, body = EVENT_VIEWS["pres.event_order"]
        assert set(needs) == {
            "curated.logistics_buybill_orders",
            "curated.logistics_buybill_orders_archive",
            "meta.recon_signoff",
            "pres.reference_entity_account_map",
        }
        assert "AND (a.order_date IS NULL OR a.order_date < '2026-01-01')" in body
        # the current workbook is not filtered by date
        assert body.count("order_date < '2026-01-01'") == 1

    def test_a_signed_off_month_reads_the_log_as_it_stood(self):
        """Developer, 2026-12-07: the log is a live sheet. An open month reads
        the current rows; a signed-off month reads the rows current at the
        sign-off, whatever was edited since. A withdrawn sign-off is no
        sign-off. Both workbooks follow the rule."""
        _needs, body = EVENT_VIEWS["pres.event_order"]
        assert "FROM meta.recon_signoff AS s WHERE s.reopened_at IS NULL" in body
        for a in ("n", "a"):
            assert (
                f"LEFT JOIN so ON {a}.order_date BETWEEN so.period_start AND so.period_end" in body
            )
            assert f"(so.period_start IS NULL AND {a}.superseded_by IS NULL)" in body
            assert f"{a}.created_at <= so.signed_off_at" in body
            assert f"({a}.superseded_at IS NULL OR {a}.superseded_at > so.signed_off_at)" in body

    def test_edits_after_a_sign_off_are_listed_not_read(self):
        """A row written since, still current, and a row that was current at
        the sign-off and is not any more. A version that came and went after
        the sign-off is neither."""
        names = list(EVENT_VIEWS)
        needs, body = EVENT_VIEWS["pres.recon_order_log_change"]
        assert "pres.recon_order_log_change" not in EVENT_VIEWS["pres.recon_order_link"][0]
        assert names.index("pres.recon_order_log_change") > names.index("pres.event_order")
        assert "meta.recon_signoff" in needs
        assert "INNER JOIN so ON v.order_date BETWEEN so.period_start AND so.period_end" in body
        assert "(v.created_at > so.signed_off_at AND v.superseded_by IS NULL)" in body
        assert "(v.created_at <= so.signed_off_at AND v.superseded_at > so.signed_off_at)" in body

    def test_an_order_line_is_linked_to_its_invoice_and_its_administration(self):
        """The log's number is the invoice number, at CuraScript the order
        number (118 of 151 sampled, 2026-12-07); the administration is the
        same patient and brand within 90 days of the arrival, or of the
        order when no arrival is written. Nothing is paired line to line."""
        names = list(EVENT_VIEWS)
        link = "pres.recon_order_link"
        for read in ("pres.event_order", "pres.event_purchase", "pres.event_administration"):
            assert names.index(read) < names.index(link)
        needs, body = EVENT_VIEWS[link]
        assert set(needs) == {
            "pres.event_order",
            "pres.event_purchase",
            "pres.event_administration",
        }
        assert (
            "THEN COALESCE(p.original_order_number, p.order_number) ELSE p.invoice_number" in body
        )
        assert "COALESCE(e.arrival_date, e.order_date) AS from_date" in body
        assert "BETWEEN 0 AND 90" in body
        # the entity that owns the account decides which qualification flag counts
        assert "CASE o.covered_entity WHEN 'STD891132' THEN c.std891132" in body
        # STD06489 has no list: its accounts were ordered on for CT alone
        assert "WHEN 'STD06489' THEN CASE WHEN c.clinic = 'CT' THEN 1 ELSE 0 END" in body
        # FPCC's drug is marked, not reconciled
        assert "CAST(c.fpcc AS BIT) AS fpcc_drug" in body
        # one row per order line: every join to it is a LEFT join
        final = body[body.rindex("FROM o") :]
        assert final.count("LEFT HASH JOIN") == 5 and "INNER" not in final

    def test_an_order_line_without_a_usable_number_takes_a_near_invoice(self):
        """All but 17 of the 4,767 lines linked by number were invoiced within
        three days of the order (2026-12-07). The second link is that window
        on the same account and brand, and never an invoice some order line
        already names by number."""
        _needs, body = EVENT_VIEWS["pres.recon_order_link"]
        assert "AND DATEADD(DAY, 3, o.order_date)" in body
        assert "WHERE t.ref IS NULL AND i.invoice_quantity > 0" in body
        # the number wins over the date, and the choice is counted
        assert body.index("THEN 'invoice found'") < body.index(
            "THEN 'invoice by account, brand and date'"
        )
        assert "n.candidates END AS invoices_near_the_order" in body

    def test_a_clinic_invoice_line_says_what_the_log_made_of_it(self):
        names = list(EVENT_VIEWS)
        view = "pres.recon_purchase_order"
        assert names.index("pres.recon_order_link") < names.index(view)
        needs, body = EVENT_VIEWS[view]
        assert set(needs) == {"pres.event_purchase", "pres.recon_order_link"}
        # every clinic line is kept, in the log or not
        assert "LEFT HASH JOIN lk" in body and "WHERE p.site_type = 'clinic'" in body
        # the chain is built from the same lines, so joining it drops none
        assert "FROM c AS p\nINNER HASH JOIN ch" in body
        assert "'not in the order log'" in body
        # an order line counts when it reached an invoice, and the line says how
        assert "WHERE k.matched_ref IS NOT NULL" in body
        assert "AS linked_by" in body

    def test_a_curascript_purchase_carries_its_order_and_its_original(self):
        _needs, body = EVENT_VIEWS["pres.event_purchase"]
        assert "s.original_invoice_number, s.original_order_number, s.source_file_id" in body
        assert "p.invoice_number, p.order_number, p.original_invoice_number" in body

    def test_a_correction_is_netted_onto_the_invoice_it_corrects(self):
        """CuraScript took back the 340B price on invoices of 2024 in March
        and April 2025 and billed them again (789 lines on one account). A
        correction belongs to the purchase it corrects: dated by the original
        sale, netted with it, and marked when it ended off the 340B price."""
        _needs, body = EVENT_VIEWS["pres.recon_purchase_order"]
        assert "p.original_invoice_number <> p.invoice_number" in body
        assert "MIN(CASE WHEN c.is_correction = 0 THEN c.invoice_date END) AS purchase_date" in body
        assert "SUM(c.amount) AS net_amount" in body
        # only a chain that was corrected and ended off the 340B price is rebilled
        assert "WHEN ch.corrections > 0 AND ch.final_price = 'other' THEN 1" in body
        # a correction reads the order lines of the order it corrects
        link = EVENT_VIEWS["pres.recon_order_link"][1]
        for text in (body, link):
            assert "COALESCE(p.original_order_number, p.order_number)" in text

    def test_an_order_names_its_wholesaler_and_account_as_the_purchases_do(self):
        _needs, body = EVENT_VIEWS["pres.event_order"]
        assert "WHEN 'CSD' THEN 'CuraScript'" in body
        assert "WHEN 'CARDINAL' THEN 'Cardinal'" in body
        # a remark in the account cell is no account; the text is kept beside it
        assert "TRY_CAST(o.account_number AS BIGINT) AS acct" in body
        assert "n.account_number AS account_as_written" in body
        # the archive's five-digit CuraScript accounts are 01200xxxxx
        assert "k.acct BETWEEN 10000 AND 99999 THEN 120000000 + k.acct" in body
        # a patient is compared on the letters of the name, as everywhere else
        assert "AS name_key" in body and "AS product_word" in body
        # the entity is the account's on the order date
        assert "(m.effective_from IS NULL OR n.order_date >= m.effective_from)" in body

    def test_a_missing_quarter_takes_the_nearest_and_says_so(self):
        """Developer, 2026-12-04. The nearest quarter that lists the NDC, the
        earlier of two equally near; the status tells it from a factor read
        in the invoice's own quarter."""
        _needs, body = EVENT_VIEWS["pres.event_purchase"]
        assert "ORDER BY ABS(DATEDIFF(MONTH, w.invoice_quarter, n.quarter_start))," in body
        case = body[
            body.index("CASE WHEN p.invoice_date IS NULL") : body.index("AS conversion_status")
        ]
        assert "WHEN x.quarter_start = p.invoice_quarter THEN 'converted'" in case
        assert "ELSE 'converted, nearest quarter'" in case

    def test_a_line_that_cannot_be_converted_has_no_units_and_a_reason(self):
        _needs, body = EVENT_VIEWS["pres.event_purchase"]
        case = body[
            body.index("CASE WHEN p.invoice_date IS NULL") : body.index("AS conversion_status")
        ]
        reasons = (
            "'no invoice date'",
            "'no NDC on the line'",
            "'NDC not in the crosswalk'",
            "'NDC bills under several codes'",
            "'converted'",
        )
        positions = [case.index(reason) for reason in reasons]
        assert positions == sorted(positions)
        # an NDC under several codes gets no code, no factor and no units
        assert body.count("CASE WHEN x.codes = 1 THEN") == 3

    def test_the_conversion_joins_on_plain_columns(self):
        # one crosswalk quarter per (invoice quarter, NDC), hashed to the lines
        _needs, body = EVENT_VIEWS["pres.event_purchase"]
        assert "SELECT DISTINCT d.invoice_quarter, d.ndc FROM pq AS d" in body
        assert "LEFT HASH JOIN x" in body
        assert "ON x.invoice_quarter = p.invoice_quarter AND x.ndc = p.ndc AND x.pick = 1" in body

    def test_mckesson_is_taken_once(self):
        """Both McKesson reports carry the same lines; the invoice report
        alone is the purchase source, so the Custom report is never read."""
        needs, body = EVENT_VIEWS["pres.event_purchase"]
        assert "pres.wholesaler_mckesson_invoice" in body
        assert "mckesson_custom" not in body
        assert "pres.wholesaler_mckesson_custom" not in needs

    def test_an_administration_takes_its_date_of_birth_from_the_patients_report(self):
        """The exports before March 2026 carry no date of birth; the
        patients report has it under the same patient identifier."""
        needs, body = EVENT_VIEWS["pres.event_administration"]
        assert "COALESCE(a.date_of_birth, w.date_of_birth) AS patient_dob" in body
        assert "w.patient_identifier = a.patient_identifier" in body
        assert "pres.dispense_weinfuse_patients" in needs

    def test_fpcc_is_decided_before_the_athena_list(self):
        """Most FPCC patients are on the Athena list too; their drug was
        bought by FPCC, so that check has to come first."""
        names = list(EVENT_VIEWS)
        assert names.index("pres.fpcc_order_match") < names.index("pres.event_administration")
        needs, body = EVENT_VIEWS["pres.event_administration"]
        assert "pres.fpcc_order_match" in needs
        case = body[body.index("CASE WHEN fpcc.list_rows") : body.index("AS drug_source")]
        assert case.index("'FPCC'") < case.index("'340B'") < case.index("'not 340B'")

    def test_an_order_never_administered_matches_nothing(self):
        body = EVENT_VIEWS["pres.fpcc_order_match"][1]
        assert "WHERE o.include = 1" in body
        assert "f.client = 'Sonani Partners'" in body
        assert "n.clinic = 'NV'" in body
        # the match view names no patient
        final = body[body.rindex("SELECT l.source_file_id AS list_file_id") :]
        columns = final[: final.index("CASE")] + final[final.index("END AS match_status") :]
        assert "name" not in columns.replace("label_name", "") and "dob" not in columns

    def test_an_administration_says_under_which_entity_the_patient_was_qualified(self):
        """One flag per covered entity's work list, true when a qualifying
        event covers the administration date; the two are independent."""
        _needs, body = EVENT_VIEWS["pres.event_administration"]
        for entity in ("std891132", "std891281"):
            assert f"pres.eligibility_qualification_{entity}" in body
            assert f"AS qualified_{entity}" in body
        assert "a.administration_date BETWEEN q.qe_date AND q.expiration_date" in body

    def test_the_administrations_never_read_the_match_status(self):
        # with it a plain SELECT * took eight minutes (2026-12-02)
        _needs, body = EVENT_VIEWS["pres.event_administration"]
        assert "match_status" not in body

    def test_every_view_ends_with_the_mapped_entity_and_the_trace(self):
        for name, (_needs, body) in EVENT_VIEWS.items():
            if not name.startswith("pres.event_"):
                continue
            final = body[body.rindex("SELECT") :]
            assert "m.covered_entity" in final
            assert "source_file_id" in final and "line_number" in final

    def test_the_unit_ledger_stacks_the_two_sides_and_filters_nothing(self):
        """Purchases and administrations are summed apart and stacked, never
        joined; no line is left out and none is given to a clinic."""
        names = list(EVENT_VIEWS)
        ledger = "pres.recon_unit_ledger"
        assert names.index("pres.event_purchase") < names.index(ledger)
        assert names.index("pres.event_administration") < names.index(ledger)
        needs, body = EVENT_VIEWS[ledger]
        assert set(needs) == {"pres.event_purchase", "pres.event_administration"}
        assert body.count("UNION ALL") == 1 and "JOIN" not in body and "WHERE" not in body
        purchase, administration = body.split("UNION ALL")
        assert "DATEFROMPARTS(YEAR(p.invoice_date), MONTH(p.invoice_date), 1)" in purchase
        for column in ("p.account_number", "p.site AS place", "p.covered_entity", "p.program"):
            assert column in purchase
        for column in ("a.clinic", "a.covered_entity", "a.inventory_type", "a.drug_source"):
            assert column in administration
        # a line without units still counts
        assert body.count("IS NULL THEN 1 ELSE 0 END") == 2
        # it stands inside another query as it is
        assert not body.lstrip().startswith("WITH")

    def test_the_comparison_counts_clinic_stock_against_buy_and_bill_without_fpcc(self):
        """Bought is what the clinic accounts bought. Administered is
        buy-and-bill inventory less the rows whose drug was FPCC's; drug a
        pharmacy sent for a named patient was never bought by the clinic."""
        names = list(EVENT_VIEWS)
        view = "pres.recon_units_by_code_month"
        assert names.index("pres.recon_unit_ledger") < names.index(view)
        _needs, body = EVENT_VIEWS[view]
        bought = "l.side = 'purchase' AND l.site_type = 'clinic'"
        given = "l.side = 'administration' AND l.inventory_type = 'Buy & Bill'"
        assert f"SUM(CASE WHEN {bought} THEN l.billing_units ELSE 0 END) AS bought," in body
        assert (
            f"SUM(CASE WHEN {given} AND l.drug_source <> 'FPCC' THEN l.billing_units ELSE 0 END)"
            " AS administered," in body
        )
        assert f"{given} AND l.drug_source = 'FPCC' THEN l.billing_units ELSE 0 END)" in body
        assert "l.inventory_type <> 'Buy & Bill'" in body
        assert "(l.site_type IS NULL OR l.site_type <> 'clinic')" in body
        assert "GROUP BY l.month, l.hcpcs_code, d.description" in body

    def test_bought_is_split_by_program_and_the_three_parts_are_the_whole(self):
        _needs, body = EVENT_VIEWS["pres.recon_units_by_code_month"]
        assert "l.program = '340B'" in body and "l.program = 'WAC'" in body
        assert "(l.program IS NULL OR l.program NOT IN ('340B', 'WAC'))" in body
        order = [
            body.index(f"AS {c}")
            for c in ("bought_340b", "bought_wac", "bought_program_not_stated")
        ]
        assert order == sorted(order)

    def test_an_administration_is_given_an_invoice_of_its_own_clinic(self):
        """Developer, 2026-12-04: the right account, its entity and the
        patient, not the exact vial. One row per administration."""
        needs, body = EVENT_VIEWS["pres.recon_administration_cost"]
        assert {"pres.event_purchase", "pres.event_administration"} <= set(needs)
        assert "pres.ehr_athena_eligibility" in needs
        # every administration, with or without an invoice
        final = body[body.rindex("SELECT a.administration_date") :]
        assert "FROM pres.event_administration AS a\nLEFT HASH JOIN pick AS x" in final
        assert "WHERE" not in final
        # candidates: sale lines of clinic accounts that can be priced per unit
        assert "p.site_type = 'clinic' AND p.billing_units > 0 AND p.amount > 0" in body
        # the account's site names the clinic
        assert "ON b.site LIKE '%' + c.clinic + '%'" in body
        for column in (
            "athena_department",
            "qualified_std891132",
            "account_number",
            "account_covered_entity",
            "account_program",
            "invoice_number",
            "unit_cost",
            "estimated_drug_cost",
        ):
            assert re.search(rf"\b{column}\b", final)

    def test_the_invoice_is_preferred_by_program_then_date_then_ndc(self):
        _needs, body = EVENT_VIEWS["pres.recon_administration_cost"]
        best = body[body.index("best AS (") : body.index("pick AS (")]
        wanted = [
            f"MAX(CASE WHEN o.fit = {fit} THEN o.{column} END)"
            for fit in (1, 0)
            for column in ("ndc_before", "code_before", "ndc_after", "code_after")
        ]
        positions = [best.index(w) for w in wanted]
        assert positions == sorted(positions)
        # an invoice dated on the day is not behind it: administrations sort first
        assert "b.invoice_date AS day, 1 AS kind" in body
        assert "w.administration_date, 0, CAST(NULL AS BIGINT)" in body
        assert "WHERE o.kind = 0" in body
        assert body.count("ORDER BY v.day, v.kind ROWS UNBOUNDED PRECEDING") == 2
        assert body.count("ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING") == 2

    def test_fpcc_and_pharmacy_supplied_drug_get_no_invoice_of_ours(self):
        _needs, body = EVENT_VIEWS["pres.recon_administration_cost"]
        want = body[body.index("WITH want AS (") : body.index("buy AS (")]
        assert "e.inventory_type = 'Buy & Bill' AND e.drug_source <> 'FPCC'" in want
        case = body[body.index("CASE WHEN a.inventory_type <> 'Buy & Bill'") :]
        case = case[: case.index("AS purchase_match")]
        reasons = (
            "'not clinic stock: drug supplied by a pharmacy'",
            "'FPCC drug: bought by FPCC, no invoice of ours'",
            "'no billing code on the administration'",
            "'no purchase of this drug on an account of this clinic'",
            "'invoice assigned, account program does not fit the patient'",
            "'invoice assigned, dated on or after the administration'",
            "'invoice assigned'",
        )
        positions = [case.index(reason) for reason in reasons]
        assert positions == sorted(positions)

    def test_administrations_and_invoices_are_never_paired(self):
        # 5.8 million pairs took the view past ten minutes (2026-12-04)
        _needs, body = EVENT_VIEWS["pres.recon_administration_cost"]
        assert "ON b.hcpcs_code = w.hcpcs_code" not in body
        assert "UNION ALL" in body and "PARTITION BY v.clinic, v.hcpcs_code, v.pool" in body

    def test_a_credit_that_names_no_invoice_is_of_an_earlier_purchase(self):
        """CuraScript, March and April 2025: 228 credits at the 340B price
        and 228 sales at list on six accounts, none naming another invoice.
        Every 340B sale in the report that was taken back is taken back by
        a correction that names it, so these are of sales older than the
        report. Developer, 2026-12-08: out of the period. Both sides keep
        their line and lose their purchase date."""
        _needs, body = EVENT_VIEWS["pres.recon_purchase_order"]
        assert "c.is_correction = 0 AND c.amount < 0" in body
        assert "THEN 'credit of an earlier purchase'" in body
        assert "DATEADD(day, 15, u.last_credit)" in body
        assert "THEN 'rebill of an earlier purchase' END IS NOT NULL THEN NULL" in body
        assert "ON u.account = p.account AND u.ndc = p.ndc" in body
