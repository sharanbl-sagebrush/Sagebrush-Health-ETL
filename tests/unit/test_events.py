"""The common event views (``store.events``)."""

from __future__ import annotations

import re

from sbh_data_bank.store.events import EVENT_VIEWS, event_statements


class TestEventStatements:
    """Three views over the per-source views. No database here: what is
    checked is the shape of the DDL the migration will run."""

    def test_one_guarded_statement_per_view(self):
        statements = event_statements()
        assert len(statements) == len(EVENT_VIEWS) == 4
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
            read = set(re.findall(r"(?:FROM|JOIN)\s+(pres\.\w+)", body))
            assert read <= set(needs)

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
