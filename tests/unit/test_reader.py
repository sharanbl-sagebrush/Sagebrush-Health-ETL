"""The workbook reader's handling of the legacy .xls format (``ingest.reader``)."""

from __future__ import annotations


class TestLegacyWorkbookCells:
    """The old .xls format (the CMS ASP crosswalk, 2026-11-17) stores every
    number as a float. A whole number must come back without the ".0" the
    file never showed, or a HCPCS code of 90371 lands as "90371.0"."""

    def test_a_whole_number_is_an_int_and_the_rest_is_left_alone(self):
        import datetime as dt
        from types import SimpleNamespace as Cell

        import xlrd

        from sbh_data_bank.ingest.reader import _xls_cell

        assert _xls_cell(Cell(ctype=xlrd.XL_CELL_NUMBER, value=90371.0), 0) == 90371
        assert isinstance(_xls_cell(Cell(ctype=xlrd.XL_CELL_NUMBER, value=90371.0), 0), int)
        assert _xls_cell(Cell(ctype=xlrd.XL_CELL_NUMBER, value=0.5), 0) == 0.5
        assert _xls_cell(Cell(ctype=xlrd.XL_CELL_TEXT, value="J0129"), 0) == "J0129"
        assert _xls_cell(Cell(ctype=xlrd.XL_CELL_EMPTY, value=""), 0) is None
        assert _xls_cell(Cell(ctype=xlrd.XL_CELL_BLANK, value=""), 0) is None
        assert _xls_cell(Cell(ctype=xlrd.XL_CELL_DATE, value=46296.0), 0) == dt.datetime(
            2026, 10, 1
        )


class TestEndsAtBlankRow:
    """Rosemont's claim sheets carry totals and notes under the claims, after
    a run of empty rows. A spec that says so stops reading at the gap."""

    def _csv(self, tmp_path):
        path = tmp_path / "claims.csv"
        path.write_text("Rx,Paid\n1,10\n2,20\n,\n,\n,30\n", encoding="utf-8")
        return path

    def test_off_the_gap_and_the_totals_line_come_through(self, tmp_path):
        from sbh_data_bank.ingest.reader import open_source
        from sbh_data_bank.registry.spec import ReadSpec

        _, rows = open_source(self._csv(tmp_path), ReadSpec())
        assert len(list(rows)) == 5

    def test_on_the_read_stops_at_the_first_blank_row(self, tmp_path):
        from sbh_data_bank.ingest.reader import open_source
        from sbh_data_bank.registry.spec import ReadSpec

        _, rows = open_source(self._csv(tmp_path), ReadSpec(ends_at_blank_row=True))
        assert [r.values[0] for r in rows] == ["1", "2"]


class TestRepeatedHeaders:
    """CuraScript's sales audit report has `Payment Terms` twice (the code,
    then its description). The header index refuses a repeated header, so a
    spec that opts in gets the later occurrences numbered and names each."""

    def _csv(self, tmp_path):
        path = tmp_path / "cura.csv"
        path.write_text(
            "Invoice,Payment Terms,Payment Terms,Qty\nA1,Z030,Net 30,2\n", encoding="utf-8"
        )
        return path

    def test_off_the_header_comes_back_as_delivered(self, tmp_path):
        from sbh_data_bank.ingest.reader import open_source
        from sbh_data_bank.registry.spec import ReadSpec

        header, _ = open_source(self._csv(tmp_path), ReadSpec())
        assert header == ["Invoice", "Payment Terms", "Payment Terms", "Qty"]

    def test_on_the_second_occurrence_is_numbered_and_the_index_builds(self, tmp_path):
        from sbh_data_bank.ingest.reader import open_source
        from sbh_data_bank.registry.headers import HeaderIndex
        from sbh_data_bank.registry.spec import ReadSpec

        header, rows = open_source(self._csv(tmp_path), ReadSpec(number_repeated_headers=True))
        assert header == ["Invoice", "Payment Terms", "Payment Terms (2)", "Qty"]
        index = HeaderIndex(header)
        assert index.find("terms", ["Payment Terms"]).position == 1
        assert index.find("terms_description", ["Payment Terms (2)"]).position == 2
        assert len(list(rows)) == 1

    def test_occurrences_are_counted_on_the_normalized_name(self):
        from sbh_data_bank.ingest.reader import _number_repeated

        assert _number_repeated(["Payment Terms", "payment  terms", "", ""]) == [
            "Payment Terms",
            "payment  terms (2)",
            "",
            "",
        ]
