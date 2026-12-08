"""The common event views: every source's purchases, claims and administrations
in one shape, each row carrying the covered entity the entity mapping gives it.

Decided 2026-12-01 with the developer. A purchase names a place by wholesaler
account; a claim by the entity or pharmacy name its administrator prints; an
administration by a clinic location. The two mapping sources
(``reference.entity.account_map`` and ``reference.entity.location_map``) turn
each of those into a clinic and a covered entity, and these views are where
that join happens, so a reconciliation query never has to know the five
wholesaler layouts or which column of which source names the place.

They are views over the ``pres`` views, and hold no data: a corrected mapping
workbook changes every row's entity the moment it is loaded, with no reload of
any source. The per-source ``pres`` views stay exactly as delivered.

What the views decide, and nothing more:

``pres.event_purchase``
    ABC, Cardinal, CuraScript and McKesson. McKesson has two reports that
    carry the same lines; the invoice report alone is the purchase source
    (developer, 2026-12-01: one source, so nothing depends on how two
    reports overlap). The Custom report stays loaded and is not read here;
    from March 2026 it omits two accounts the invoice report carries.
    Returns and credits are separate negative lines, as delivered.

    A wholesaler sells packages and a clinic bills units, so each line also
    carries its quantity in billing units (developer, 2026-12-04):
    ``billing_units`` = ``quantity`` x ``billunitspkg``, the factor the CMS
    crosswalk gives the line's NDC in the quarter the invoice is dated in.
    ``hcpcs_code`` is the code the units are counted under, which is what an
    administration is compared on, ``labeler_name`` the manufacturer as CMS
    prints it, and ``crosswalk_quarter`` the quarter the factor was read
    from. The package quantity, the NDC and the amount stay as delivered
    beside them: a manufacturer is answered per NDC in packages, an
    administration in units. ``conversion_status`` says what happened and
    nothing is guessed: ``converted``; ``converted, nearest quarter`` when
    the NDC is missing from the quarter in force and another quarter lists
    it (the nearest one, the earlier of two equally near); or the reason
    there are no units (no invoice date, no NDC, an NDC the crosswalk does
    not list, an NDC that bills under several codes). A credit converts to
    negative units.

``pres.reference_cms_asp_crosswalk_quarter``
    The crosswalk as it stood in each quarter: one row per quarter, billing
    code and NDC. The source's own view holds only the current rows, and a
    superseded row records when it was replaced in the database, not from
    which quarter, so "the factor in force on this date" is read from the
    ``typed`` layer, which keeps every file whole. The quarter is the month
    and year the file is named for; the as-of of a quarterly upload is its
    folder's date, which for October 2026 is 2026-11-17. A name that gives
    no month falls back to the quarter the as-of is in. When a quarter has
    two loaded files (CMS republishes one as "updated") the later as-of is
    the quarter.

``pres.event_claim``
    Pharmaforce, WellPartner, PRxP and the two Rosemont stores. A reversal is
    a row of its own with ``is_reversal`` set; nothing is netted here.

``pres.event_administration``
    WeInfuse's administered-drugs report. Its buy-and-bill report is a subset
    of the same lines (46,316 of 46,323 on 2026-12-01) and is left out.
    The two exports that cover administrations before March 2026 carry no
    date of birth, so it is taken from the patients report through
    WeInfuse's patient identifier, which is that report's key (one current
    row per patient, so the join adds no rows). On 2026-12-02 that gave
    every administration since 2025 a date of birth, and the two sources
    disagree on none.

    ``drug_source`` says whose drug an administration used, decided in the
    order the developer set (2026-12-02): ``FPCC`` when the finance team's
    FPCC list carries an order for that patient and drug that this
    administration answers (an infusion is often several rows, one per vial
    size, and every row of that patient, drug and day is marked with the
    one the order was matched to); otherwise ``340B`` when the patient is on the
    Athena qualification list; otherwise ``not 340B``. FPCC comes first
    because most FPCC patients are on the Athena list as well, and their
    drug was bought by FPCC, not by us. ``340B`` here means the patient
    qualifies; which entity, and whether the date is inside its eligibility
    period, are the audit's questions.

    ``qualified_std891132`` and ``qualified_std891281`` answer the second
    of those from the qualification team's work lists
    (``eligibility.qualification.*``, one workbook per covered entity, named
    for its HRSA id): 1 when that entity's list has the patient (name
    letters and date of birth) with a qualifying event on or before the
    administration date that had not expired by it. The two are independent;
    a patient is often qualified under both. They say nothing about whose
    drug was used, which is ``drug_source``.

``pres.fpcc_order_match``
    One row per order on the FPCC list (``finance.fee_analysis.bb_data``,
    client ``Sonani Partners``) with the Nevada administration it was
    matched to, or why it was matched to none. A match is the same patient
    (name letters and date of birth) and the same drug (NDC, or billing
    code through the crosswalk), and the nearest administration within
    seven days of the list's infusion date; an order with no infusion date
    takes the next administration within sixty days of the order date. An
    order the finance team marked ``include`` = 0 was never administered
    and matches nothing. Of the patient it carries only WeInfuse's
    identifier of the matched administration; join back to the list by
    file and line.

``pres.recon_unit_ledger``
    Both sides of the unit comparison stacked, summed by month and billing
    code (developer, 2026-12-04). A ``purchase`` row is one wholesaler
    account's lines for a code in a month, with the account's site, covered
    entity, site type and program (340B, WAC, not stated); an
    ``administration`` row is one clinic's administrations of a code in a
    month, by inventory type and ``drug_source``. Nothing is filtered and
    nothing is allocated: three of the largest clinic accounts are shared
    by two or three clinics (``place`` reads ``CT + SC + NV``), so a
    purchase is not given to a clinic here. Lines without units keep their
    count, packages and amount under a NULL code.

``pres.recon_units_by_code_month``
    One row per month and billing code: what the clinic accounts bought
    (in all and by program), what the clinics administered from their own
    stock, and the difference. ``bought`` is clinic accounts only;
    ``bought_on_other_accounts`` is the same code on a contract-pharmacy
    or unassigned account. ``administered`` is buy-and-bill inventory
    without the rows whose drug was FPCC's, which are in
    ``administered_fpcc_drug``; ``administered_other_inventory`` is drug
    that arrived from a pharmacy for a named patient and was never bought
    by the clinic. A purchase is dated by its invoice and an administration
    by its day, so a single month never balances: a vial bought in March
    is given in April. Sum a run of months.

``pres.recon_administration_cost``
    One row per administration with everything needed to cost it: the
    patient, the clinic and its covered entity, the Athena department, the
    two qualification flags, whose drug it was, and a wholesaler invoice
    with its account, the account's entity and program, and the price per
    billing unit (developer, 2026-12-04: "we don't have to match exactly
    which wholesaler invoice we used. As long as we pick up the right 340b
    account, its CE, patients and match them all"; the purpose is return
    per patient). The invoice is ASSIGNED, not traced: nothing in the data
    says which vial a patient received. It is the latest invoice line for
    the drug dated before the day of the administration, on a clinic account
    whose site names the administration's clinic, preferred in this order:
    an account whose program fits the patient (340B for a 340B patient,
    anything else for a patient who is not) before one that does not; an
    invoice dated before the day before one dated on or after it (developer:
    "assign the invoice from the day before the administration as much as
    possible"); the same NDC before
    another NDC of the same billing code. Only sale lines with units and
    an amount are candidates. ``purchase_match`` says which of those held,
    or why there is no invoice: drug a pharmacy supplied, FPCC's drug, no
    billing code, or no purchase of the drug on an account of that clinic.
    ``estimated_drug_cost`` is the administration's units at that line's
    price; one invoice line can be assigned to more units than it holds,
    so the costs do not add up to the purchases and are not meant to.
    ``athena_department`` is the patient's department on the Athena
    eligibility list by name letters and date of birth; when the list has
    several (``athena_departments`` > 1) it is the first in name order.

``pres.recon_order_link``
    One row per line of the logistics team's order log, linked both ways
    (developer and Dr. Raj, 2026-12-07: the log is what says which account
    and wholesaler each patient's drug was bought on). ``invoice_match``
    says whether the number the team wrote is on the wholesaler's report
    for the same account and brand (the invoice number; at CuraScript the
    order number), and the invoice columns are those lines summed. A line
    whose number is missing or not found takes the first invoice of the
    same account and brand dated within three days after the order, when
    no order line names that invoice by number (``invoice by account,
    brand and date``; ``invoices_near_the_order`` says how many there were
    to choose from, so anything above 1 is a choice and not a finding).
    ``administration_match`` says whether the patient on the line (name
    letters) was given that brand within 90 days of the arrival, or of the
    order when no arrival is written: the first such day is taken.
    ``qualified_under_account_entity`` is the qualification flag of the
    entity that owns the account, on the day of that administration. No
    qualification list exists for STD06489, and its accounts were ordered
    on directly for Connecticut, never shipped from Nevada (developer,
    2026-12-07): on an STD06489 account the flag is whether the drug was
    given at the CT clinic.
    ``fpcc_drug`` is set when the finance team's FPCC list claims that
    administration, in which case the drug was FPCC's and is not ours to
    reconcile. Nothing is paired line to line or allocated.

``pres.recon_purchase_order``
    One row per invoice line on a clinic account with what the order log
    says became of it: ``log_match`` and the counts of the order lines that
    name its number, account and brand. CuraScript corrects an invoice
    with a credit and a new bill dated on the day of the correction, each
    naming the invoice it corrects; such lines are a ``correction``, and
    every line carries its chain (the original invoice's lines for that
    NDC and all their corrections) netted: packages, amount, and the price
    it ended at. ``purchase_date`` is the date of the original sale, which
    is what places a purchase in a period: a 2024 invoice re-priced in
    2025 is a purchase of 2024 (developer, 2026-12-07: net them, and leave
    those out of the reconciliation). It is NULL when the original is not
    in the report. ``rebilled`` marks a chain that was corrected and ended
    at a price that is not a 340B price; it stays in the reconciliation,
    marked (developer, same day). A correction reads the order lines of
    the order it corrects. A line the log does not name is
    ``not in the order log``; ``pres.recon_administration_cost`` still
    assigns administrations an invoice by date for those.

A row whose account or place the mapping does not know, or knows without an
entity, has ``covered_entity`` NULL. It is counted for no entity and is found
with ``WHERE covered_entity IS NULL``.
"""

from __future__ import annotations

__all__ = ["EVENT_VIEWS", "event_statements"]

_ACCOUNT_MAP = "pres.reference_entity_account_map"
_LOCATION_MAP = "pres.reference_entity_location_map"

_CROSSWALK_QUARTER = "pres.reference_cms_asp_crosswalk_quarter"
_CROSSWALK_TYPED = "typed.reference_cms_asp_crosswalk"


def _quarter_start(expr: str) -> str:
    """The first day of the calendar quarter a date is in."""
    return f"DATEFROMPARTS(YEAR({expr}), ((MONTH({expr}) - 1) / 3) * 3 + 1, 1)"


# The month and year a crosswalk file is named for ("October 2026 ASP NDC-HCPCS
# Crosswalk 091126.xls"), as the first day of that month; NULL when the name
# does not start that way.
_NAMED_MONTH = (
    "TRY_CONVERT(DATE, CASE WHEN CHARINDEX(' ASP', s.file_name) > 1 "
    "THEN '1 ' + LEFT(s.file_name, CHARINDEX(' ASP', s.file_name) - 1) END)"
)

# Written without a WITH so the body can stand inside a query as it is. A file
# counts only when it has rows in `typed`: a held or refused file has a file
# record and nothing else, and must not become its quarter.
_CROSSWALK_BY_QUARTER = f"""
SELECT q.quarter_start, t.hcpcs_code, CAST(t.ndc AS CHAR(11)) AS ndc,
    t.short_description, t.labeler_name, t.drug_name, t.hcpcs_dosage, t.pkg_size, t.pkg_qty,
    t.billunits, t.billunitspkg,
    t.source_file_id, t.line_number
FROM (
    SELECT f.source_file_id, f.quarter_start,
        ROW_NUMBER() OVER (
            PARTITION BY f.quarter_start
            ORDER BY f.as_of DESC, f.source_file_id DESC) AS pick
    FROM (
        SELECT s.source_file_id, s.as_of,
            {_quarter_start(f"COALESCE({_NAMED_MONTH}, s.as_of)")} AS quarter_start
        FROM meta.source_file AS s
        WHERE s.source_key = 'reference.cms.asp_crosswalk'
            AND EXISTS (
                SELECT 1 FROM {_CROSSWALK_TYPED} AS e
                WHERE e.source_file_id = s.source_file_id)
    ) AS f
) AS q
JOIN {_CROSSWALK_TYPED} AS t
    ON t.source_file_id = q.source_file_id
WHERE q.pick = 1
"""

# An account number is compared as a number: ABC and CuraScript print leading
# zeros in one report and not in another. An account whose covered entity
# changed has one map row per period, and a line takes the row in force on its
# invoice date (both ends inclusive, an empty end open); a line with no
# invoice date matches only a row with no dates.
#
# The conversion picks one crosswalk quarter per (invoice quarter, NDC), not
# per line: a few thousand pairs against eight quarters, and the lines then
# join it on two plain columns, which the database can hash.
_PURCHASE = f"""
WITH p AS (
    SELECT 'wholesaler.abc.purchases' AS source_key, 'ABC' AS wholesaler,
        a.account AS account_number, a.account_name, a.invoice_date,
        a.invoice AS invoice_number, CAST(a.ndc AS CHAR(11)) AS ndc,
        a.product_description AS item_description, a.shipped_qty AS quantity,
        a.invoice_ext_amt AS amount, a.contract_abbrev_name AS price_agreement,
        CAST(NULL AS NVARCHAR(2000)) AS vendor_340b_id,
        CAST(NULL AS NVARCHAR(2000)) AS order_number,
        CAST(NULL AS NVARCHAR(2000)) AS original_invoice_number,
        CAST(NULL AS NVARCHAR(2000)) AS original_order_number, a.source_file_id, a.line_number
    FROM pres.wholesaler_abc_purchases AS a
    UNION ALL
    SELECT 'wholesaler.cardinal.invoice', 'Cardinal',
        c.account_number, c.account_name, c.invoice_date,
        c.invoice_number, CAST(c.ndc AS CHAR(11)),
        c.trade_name, c.shipped_quantity,
        c.purchase_amount, c.invoice_type,
        CAST(NULL AS NVARCHAR(2000)), CAST(NULL AS NVARCHAR(2000)),
        CAST(NULL AS NVARCHAR(2000)), CAST(NULL AS NVARCHAR(2000)),
        c.source_file_id, c.line_number
    FROM pres.wholesaler_cardinal_invoice AS c
    UNION ALL
    SELECT 'wholesaler.curascript.invoice', 'CuraScript',
        s.ship_to_number, s.ship_to_name, s.invoice_date,
        s.invoice_credit_number, CAST(s.ndc AS CHAR(11)),
        s.product_description, s.quantity_shipped_returned,
        s.extended_sell_price_inv, s.agreement_description_inv,
        CAST(NULL AS NVARCHAR(2000)), s.order_number,
        s.original_invoice_number, s.original_order_number, s.source_file_id, s.line_number
    FROM pres.wholesaler_curascript_invoice AS s
    UNION ALL
    SELECT 'wholesaler.mckesson.invoice', 'McKesson',
        i.account_number, i.account_name, i.invoice_credit_date,
        i.invoice_credit_number,
        CAST(CASE WHEN LEN(i.ndc_upc_current) = 11 AND i.ndc_upc_current NOT LIKE '%[^0-9]%'
             THEN i.ndc_upc_current END AS CHAR(11)),
        i.item_description, i.net_quantity,
        i.extended_price, i.contract_lead_name,
        CAST(NULL AS NVARCHAR(2000)), CAST(NULL AS NVARCHAR(2000)),
        CAST(NULL AS NVARCHAR(2000)), CAST(NULL AS NVARCHAR(2000)),
        i.source_file_id, i.line_number
    FROM pres.wholesaler_mckesson_invoice AS i
),
pq AS (
    SELECT p.*, {_quarter_start("p.invoice_date")} AS invoice_quarter FROM p
),
xn AS (
    SELECT k.quarter_start, k.ndc, COUNT(DISTINCT k.hcpcs_code) AS codes,
        MIN(k.hcpcs_code) AS hcpcs_code, MIN(k.labeler_name) AS labeler_name,
        MIN(k.billunitspkg) AS billunitspkg
    FROM {_CROSSWALK_QUARTER} AS k
    GROUP BY k.quarter_start, k.ndc
),
want AS (
    SELECT DISTINCT d.invoice_quarter, d.ndc FROM pq AS d
    WHERE d.invoice_quarter IS NOT NULL AND d.ndc IS NOT NULL
),
x AS (
    SELECT w.invoice_quarter, w.ndc, n.quarter_start, n.codes, n.hcpcs_code,
        n.labeler_name, n.billunitspkg,
        ROW_NUMBER() OVER (
            PARTITION BY w.invoice_quarter, w.ndc
            ORDER BY ABS(DATEDIFF(MONTH, w.invoice_quarter, n.quarter_start)),
                n.quarter_start) AS pick
    FROM want AS w
    JOIN xn AS n ON n.ndc = w.ndc
)
SELECT p.source_key, p.wholesaler, p.account_number, p.account_name, p.invoice_date,
    p.invoice_number, p.order_number, p.original_invoice_number, p.original_order_number,
    p.ndc, p.item_description, p.quantity, p.amount,
    p.price_agreement, p.vendor_340b_id,
    CASE WHEN x.codes = 1 THEN x.hcpcs_code END AS hcpcs_code,
    x.labeler_name,
    CASE WHEN x.codes = 1 THEN x.billunitspkg END AS billunitspkg,
    CAST(CASE WHEN x.codes = 1 THEN p.quantity * x.billunitspkg END
        AS DECIMAL(38, 6)) AS billing_units,
    x.quarter_start AS crosswalk_quarter,
    CASE WHEN p.invoice_date IS NULL THEN 'no invoice date'
         WHEN p.ndc IS NULL THEN 'no NDC on the line'
         WHEN x.ndc IS NULL THEN 'NDC not in the crosswalk'
         WHEN x.codes > 1 THEN 'NDC bills under several codes'
         WHEN x.quarter_start = p.invoice_quarter THEN 'converted'
         ELSE 'converted, nearest quarter' END AS conversion_status,
    m.site_type, m.site, m.covered_entity, m.program,
    p.source_file_id, p.line_number
FROM pq AS p
LEFT HASH JOIN x
    ON x.invoice_quarter = p.invoice_quarter AND x.ndc = p.ndc AND x.pick = 1
LEFT JOIN {_ACCOUNT_MAP} AS m
    ON m.wholesaler = p.wholesaler
    AND TRY_CAST(m.account_number AS BIGINT) = TRY_CAST(p.account_number AS BIGINT)
    AND (m.effective_from IS NULL OR p.invoice_date >= m.effective_from)
    AND (m.effective_to IS NULL OR p.invoice_date <= m.effective_to)
"""

# Each administrator names the entity its own way, and the location map has a
# row for each name. `place_1` and `place_2` are the value or pair of values
# the map is keyed on for that source; `place_columns` says which columns.
_CLAIM = f"""
WITH c AS (
    SELECT 'tpa.pharmaforce.claims' AS source_key, 'Pharmaforce' AS tpa,
        f.pharmacy, f.covered_entity AS entity_name, f.opaid AS vendor_340b_id,
        TRY_CAST(f.fill_date AS DATE) AS fill_date, f.prescription AS rx_number,
        CAST(f.refill AS NVARCHAR(50)) AS refill, CAST(f.ndc AS CHAR(11)) AS ndc,
        f.drug_name, TRY_CAST(f.qty_dispensed AS DECIMAL(18, 4)) AS quantity,
        TRY_CAST(f.days_supply AS DECIMAL(18, 4)) AS days_supply,
        CAST(NULL AS NVARCHAR(2000)) AS primary_payer, f.transaction_code AS status,
        CAST(CASE WHEN f.transaction_code = 'B2' THEN 1 ELSE 0 END AS BIT) AS is_reversal,
        CONCAT(f.last_name, ', ', f.first_name) AS patient_name,
        TRY_CAST(f.dob AS DATE) AS patient_dob,
        CAST('covered_entity' AS NVARCHAR(200)) AS place_columns,
        f.covered_entity AS place_1, CAST(NULL AS NVARCHAR(2000)) AS place_2,
        f.source_file_id, f.line_number
    FROM pres.tpa_pharmaforce_claims AS f
    UNION ALL
    SELECT 'tpa.wellpartner.claims', 'WellPartner',
        w.contract_pharmacy_name, w.entity_name, w.n340b_id,
        TRY_CAST(w.dispensed_date AS DATE), w.rx,
        CAST(w.fill AS NVARCHAR(50)), CAST(w.ndc AS CHAR(11)),
        w.drug_name, TRY_CAST(w.dispensed_qty AS DECIMAL(18, 4)),
        TRY_CAST(w.days_supply AS DECIMAL(18, 4)),
        w.primary_payer_name, w.transaction_status,
        CAST(0 AS BIT),
        w.patient_name,
        TRY_CAST(w.patient_dob AS DATE),
        'entity_name + n340b_id',
        w.entity_name, w.n340b_id,
        w.source_file_id, w.line_number
    FROM pres.tpa_wellpartner_claims AS w
    UNION ALL
    SELECT 'tpa.prxp.transactions', 'PRxP',
        x.pharmacy_name, x.covered_entity_name, CAST(NULL AS NVARCHAR(2000)),
        TRY_CAST(x.rx_fill_date AS DATE), x.rx_number,
        CAST(x.refill_number AS NVARCHAR(50)), CAST(x.ndc AS CHAR(11)),
        x.proprietary_name, TRY_CAST(x.qty_dispensed AS DECIMAL(18, 4)),
        TRY_CAST(x.days_supply AS DECIMAL(18, 4)),
        x.primary_payer_name, x.transaction_status,
        CAST(0 AS BIT),
        x.patient_full_name,
        TRY_CAST(x.patient_date_of_birth AS DATE),
        'covered_entity_name',
        x.covered_entity_name, CAST(NULL AS NVARCHAR(2000)),
        x.source_file_id, x.line_number
    FROM pres.tpa_prxp_transactions AS x
    UNION ALL
    SELECT 'tpa.rosemont.claims', 'Rosemont',
        'Rosemont Specialty Pharmacy', r.patient_primary_category, CAST(NULL AS NVARCHAR(2000)),
        r.date_filled, r.rx_number,
        CAST(r.refill_number AS NVARCHAR(50)), CAST(r.ndc AS CHAR(11)),
        r.dispensed_item_name, TRY_CAST(r.dispensed_quantity AS DECIMAL(18, 4)),
        TRY_CAST(r.days_supply AS DECIMAL(18, 4)),
        r.primary_third_party, r.current_transaction_status,
        CAST(CASE WHEN UPPER(r.current_transaction_status) = 'RETURNED' THEN 1 ELSE 0 END AS BIT),
        r.patient_full_name,
        r.patient_date_of_birth,
        'patient_primary_category',
        r.patient_primary_category, CAST(NULL AS NVARCHAR(2000)),
        r.source_file_id, r.line_number
    FROM pres.tpa_rosemont_claims AS r
    UNION ALL
    SELECT 'tpa.rosemontlv.claims', 'Rosemont',
        'Rosemont Specialty Pharmacy (Las Vegas)', v.patient_primary_category,
        CAST(NULL AS NVARCHAR(2000)),
        v.date_filled, v.rx_number,
        CAST(v.refill_number AS NVARCHAR(50)), CAST(v.ndc AS CHAR(11)),
        v.dispensed_item_name, TRY_CAST(v.dispensed_quantity AS DECIMAL(18, 4)),
        TRY_CAST(v.days_supply AS DECIMAL(18, 4)),
        v.primary_third_party, v.current_transaction_status,
        CAST(CASE WHEN UPPER(v.current_transaction_status) = 'RETURNED' THEN 1 ELSE 0 END AS BIT),
        v.patient_full_name,
        v.patient_date_of_birth,
        'patient_primary_category',
        v.patient_primary_category, CAST(NULL AS NVARCHAR(2000)),
        v.source_file_id, v.line_number
    FROM pres.tpa_rosemontlv_claims AS v
)
SELECT c.source_key, c.tpa, c.pharmacy, c.entity_name, c.vendor_340b_id, c.fill_date,
    c.rx_number, c.refill, c.ndc, c.drug_name, c.quantity, c.days_supply,
    c.primary_payer, c.status, c.is_reversal, c.patient_name, c.patient_dob,
    m.clinic, m.covered_entity,
    c.source_file_id, c.line_number
FROM c
LEFT JOIN {_LOCATION_MAP} AS m
    ON m.source = c.source_key
    AND m.source_columns = c.place_columns
    AND m.value_1 = c.place_1
    AND (m.value_2 = c.place_2 OR (m.value_2 IS NULL AND c.place_2 IS NULL))
"""

_FPCC_LIST = "pres.finance_fee_analysis_bb_data"
_FPCC_MATCH = "pres.fpcc_order_match"


def _name_key(expr: str) -> str:
    """A name reduced to its letters, upper case, so ``O'Neil-Smith, Ann``
    and ``ONEIL SMITH ANN`` compare equal."""
    for ch in (",", " ", "-", "'", "."):
        expr = f"REPLACE({expr}, '{ch * 2 if ch == chr(39) else ch}', '')"
    return f"UPPER({expr})"


# Administrations as the two patient matches need them: Nevada only for the
# FPCC list (every FPCC patient is a Nevada patient, developer 2026-12-02).
_ADM_PATIENT = f"""
    SELECT a.source_file_id, a.line_number, a.administration_date, a.patient_identifier,
        {_name_key("a.patient_last_name + a.patient_first_name")} AS name_key,
        COALESCE(a.date_of_birth, w.date_of_birth) AS dob,
        CAST(a.outer_ndc AS CHAR(11)) AS ndc, a.billing_code_hcpcs AS hcpcs_code
    FROM pres.dispense_weinfuse_administered AS a
    LEFT JOIN pres.dispense_weinfuse_patients AS w
        ON w.patient_identifier = a.patient_identifier
    JOIN {_LOCATION_MAP} AS n
        ON n.source = 'dispense.weinfuse.administered'
        AND n.source_columns = 'location_id + location'
        AND n.value_1 = a.location_id
        AND n.value_2 = a.location
        AND n.clinic = 'NV'"""

# The administration view joins this view with HASH hints: left to itself the
# optimiser looped over it once per administration (over ten minutes).
# Every join below is an equality on plain columns (date of birth, name key,
# drug key) so the database can hash it; an OR between NDC and billing code,
# or a correlated NOT EXISTS, took the view from seconds to minutes. The
# drug key is the billing code, or the NDC when there is none. The list's
# hand-kept name columns are tried in both orders.
_FPCC_ORDER_MATCH = f"""
WITH adm AS ({_ADM_PATIENT}
),
admk AS (
    SELECT d.source_file_id, d.line_number, d.administration_date, d.name_key, d.dob,
        d.patient_identifier, COALESCE(d.hcpcs_code, d.ndc) AS drug_key
    FROM adm AS d
    WHERE d.dob IS NOT NULL
),
patdrug AS (
    SELECT DISTINCT q.dob, q.name_key, q.drug_key FROM admk AS q
),
x AS (
    SELECT k.ndc, MIN(k.hcpcs_code) AS hcpcs_code
    FROM pres.reference_cms_asp_crosswalk AS k GROUP BY k.ndc
),
xa AS (
    SELECT d.ndc, MIN(d.hcpcs_code) AS hcpcs_code
    FROM adm AS d WHERE d.hcpcs_code IS NOT NULL GROUP BY d.ndc
),
lst AS (
    SELECT f.source_file_id, f.line_number, f.include, f.source_month, f.dob,
        {_name_key("f.last_name + f.first_name")} AS key_1,
        {_name_key("f.first_name + f.last_name")} AS key_2,
        f.infusion_date, f.order_date, COALESCE(f.infusion_date, f.order_date) AS from_date,
        f.ndc_11 AS ndc, COALESCE(x.hcpcs_code, xa.hcpcs_code) AS hcpcs_code,
        COALESCE(x.hcpcs_code, xa.hcpcs_code, f.ndc_11) AS drug_key, f.label_name, f.qty
    FROM {_FPCC_LIST} AS f
    LEFT JOIN x ON x.ndc = f.ndc_11
    LEFT JOIN xa ON xa.ndc = f.ndc_11
    WHERE f.client = 'Sonani Partners'
),
lk AS (
    SELECT l.source_file_id, l.line_number, l.dob, l.drug_key, l.include,
        l.infusion_date, l.order_date, l.from_date, v.name_key
    FROM lst AS l
    CROSS APPLY (VALUES (l.key_1), (l.key_2)) AS v(name_key)
),
hit AS (
    SELECT o.source_file_id, o.line_number,
        MAX(CASE WHEN q.drug_key = o.drug_key THEN 1 ELSE 0 END) AS drug_found
    FROM lk AS o
    JOIN patdrug AS q ON q.dob = o.dob AND q.name_key = o.name_key
    GROUP BY o.source_file_id, o.line_number
),
cand AS (
    SELECT o.source_file_id, o.line_number,
        a.source_file_id AS adm_file, a.line_number AS adm_line, a.administration_date,
        a.patient_identifier, a.drug_key,
        DATEDIFF(DAY, o.from_date, a.administration_date) AS day_difference,
        ROW_NUMBER() OVER (
            PARTITION BY o.source_file_id, o.line_number
            ORDER BY ABS(DATEDIFF(DAY, o.from_date, a.administration_date)),
                a.administration_date, a.source_file_id, a.line_number) AS pick
    FROM lk AS o
    JOIN admk AS a
        ON a.dob = o.dob AND a.name_key = o.name_key AND a.drug_key = o.drug_key
    WHERE o.include = 1
        AND ((o.infusion_date IS NOT NULL
                AND ABS(DATEDIFF(DAY, o.infusion_date, a.administration_date)) <= 7)
            OR (o.infusion_date IS NULL AND o.order_date IS NOT NULL
                AND DATEDIFF(DAY, o.order_date, a.administration_date) BETWEEN 0 AND 60))
)
SELECT l.source_file_id AS list_file_id, l.line_number AS list_line_number,
    l.source_month, l.include, l.infusion_date, l.order_date, l.ndc, l.hcpcs_code,
    l.label_name, l.qty,
    CASE
        WHEN l.include = 0 THEN 'not counted: include = 0'
        WHEN c.adm_line IS NOT NULL AND l.infusion_date IS NOT NULL AND c.day_difference = 0
            THEN 'administered on the same day'
        WHEN c.adm_line IS NOT NULL AND l.infusion_date IS NOT NULL
            THEN 'administered within 7 days'
        WHEN c.adm_line IS NOT NULL
            THEN 'no infusion date: next administration after the order'
        WHEN h.line_number IS NULL THEN 'patient not found in WeInfuse (Nevada)'
        WHEN h.drug_found = 0 THEN 'patient found, never this drug'
        ELSE 'patient and drug found, no administration near the date'
    END AS match_status,
    c.adm_file AS administration_file_id, c.adm_line AS administration_line_number,
    c.administration_date, c.day_difference,
    c.patient_identifier AS weinfuse_patient_identifier, c.drug_key AS administration_drug_key
FROM lst AS l
LEFT JOIN hit AS h
    ON h.source_file_id = l.source_file_id AND h.line_number = l.line_number
LEFT JOIN cand AS c
    ON c.source_file_id = l.source_file_id AND c.line_number = l.line_number AND c.pick = 1
"""

# `fpcc` reads only the match view's list and administration columns, never
# `match_status`: that column needs the view's patient-found branch, and with
# it a plain `SELECT *` of the administrations took eight minutes while a
# count took a second (2026-12-02).
_QUALIFICATION = {
    "STD891132": "pres.eligibility_qualification_std891132",
    "STD891281": "pres.eligibility_qualification_std891281",
}

_QUAL_WINDOWS = "\n    UNION\n".join(
    f"""    SELECT '{entity}' AS entity, {_name_key("q.last_name + q.first_name")} AS name_key,
        q.dob, q.qe_date, q.expiration_date
    FROM {view} AS q
    WHERE q.dob IS NOT NULL AND q.qe_date IS NOT NULL AND q.expiration_date IS NOT NULL"""
    for entity, view in _QUALIFICATION.items()
)

_ADMINISTRATION = f"""
WITH win AS (
{_QUAL_WINDOWS}
),
qual AS (
    SELECT a.source_file_id, a.line_number,
        MAX(CASE WHEN q.entity = 'STD891132' THEN 1 ELSE 0 END) AS std891132,
        MAX(CASE WHEN q.entity = 'STD891281' THEN 1 ELSE 0 END) AS std891281
    FROM pres.dispense_weinfuse_administered AS a
    LEFT JOIN pres.dispense_weinfuse_patients AS w
        ON w.patient_identifier = a.patient_identifier
    INNER HASH JOIN win AS q
        ON q.dob = COALESCE(a.date_of_birth, w.date_of_birth)
        AND q.name_key = {_name_key("a.patient_last_name + a.patient_first_name")}
    WHERE a.administration_date BETWEEN q.qe_date AND q.expiration_date
    GROUP BY a.source_file_id, a.line_number
),
fpcc AS (
    SELECT g.weinfuse_patient_identifier AS patient_identifier, g.administration_date,
        g.administration_drug_key AS drug_key, COUNT(*) AS list_rows,
        CASE MIN(CASE WHEN g.infusion_date IS NULL THEN 3
                 WHEN g.day_difference = 0 THEN 1 ELSE 2 END)
            WHEN 1 THEN 'same day' WHEN 2 THEN 'within 7 days'
            ELSE 'after the order, no infusion date' END AS match
    FROM pres.fpcc_order_match AS g
    WHERE g.administration_line_number IS NOT NULL
    GROUP BY g.weinfuse_patient_identifier, g.administration_date, g.administration_drug_key
),
ath AS (
    SELECT DISTINCT {_name_key("e.patient_lastname + e.patient_firstname")} AS name_key,
        e.patientdob AS dob
    FROM pres.ehr_athena_eligibility AS e
)
SELECT 'dispense.weinfuse.administered' AS source_key,
    a.location_id, a.location, a.administration_date, a.order_id, a.appointment_id,
    a.appointment_status, a.inventory_type, a.patient_identifier,
    CONCAT(a.patient_last_name, ', ', a.patient_first_name) AS patient_name,
    COALESCE(a.date_of_birth, w.date_of_birth) AS patient_dob,
    CAST(a.outer_ndc AS CHAR(11)) AS ndc, CAST(a.inner_ndc AS CHAR(11)) AS inner_ndc,
    a.label_name AS drug_name, a.billing_code_hcpcs AS hcpcs_code, a.billing_units,
    a.primary_insurance_plan AS primary_payer, a.secondary_insurance_plan AS secondary_payer,
    CASE WHEN fpcc.list_rows IS NOT NULL THEN 'FPCC'
         WHEN ath.name_key IS NOT NULL THEN '340B'
         ELSE 'not 340B' END AS drug_source,
    fpcc.match AS fpcc_match, fpcc.list_rows AS fpcc_list_rows,
    CAST(COALESCE(qual.std891132, 0) AS BIT) AS qualified_std891132,
    CAST(COALESCE(qual.std891281, 0) AS BIT) AS qualified_std891281,
    m.clinic, m.covered_entity,
    a.source_file_id, a.line_number
FROM pres.dispense_weinfuse_administered AS a
LEFT JOIN pres.dispense_weinfuse_patients AS w
    ON w.patient_identifier = a.patient_identifier
LEFT HASH JOIN fpcc
    ON fpcc.patient_identifier = a.patient_identifier
    AND fpcc.administration_date = a.administration_date
    AND fpcc.drug_key = COALESCE(a.billing_code_hcpcs, CAST(a.outer_ndc AS CHAR(11)))
LEFT HASH JOIN ath
    ON ath.dob = COALESCE(a.date_of_birth, w.date_of_birth)
    AND ath.name_key = {_name_key("a.patient_last_name + a.patient_first_name")}
LEFT HASH JOIN qual
    ON qual.source_file_id = a.source_file_id AND qual.line_number = a.line_number
LEFT JOIN {_LOCATION_MAP} AS m
    ON m.source = 'dispense.weinfuse.administered'
    AND m.source_columns = 'location_id + location'
    AND m.value_1 = a.location_id
    AND m.value_2 = a.location
"""

_UNIT_LEDGER = "pres.recon_unit_ledger"
_NO_TEXT = "CAST(NULL AS NVARCHAR(2000))"


def _month_start(expr: str) -> str:
    """The first day of the month a date is in."""
    return f"DATEFROMPARTS(YEAR({expr}), MONTH({expr}), 1)"


# Written without a WITH so the body can stand inside a query as it is. Both
# sides are summed before they meet: the two event views are never joined
# to each other, only stacked.
_UNIT_LEDGER_BODY = f"""
SELECT 'purchase' AS side, {_month_start("p.invoice_date")} AS month,
    p.hcpcs_code, p.wholesaler, p.account_number, p.site AS place, p.covered_entity,
    p.site_type, p.program, {_NO_TEXT} AS inventory_type, {_NO_TEXT} AS drug_source,
    COUNT(*) AS lines,
    SUM(CASE WHEN p.billing_units IS NULL THEN 1 ELSE 0 END) AS lines_without_units,
    SUM(p.quantity) AS packages, SUM(p.amount) AS amount,
    SUM(p.billing_units) AS billing_units
FROM pres.event_purchase AS p
GROUP BY {_month_start("p.invoice_date")}, p.hcpcs_code, p.wholesaler, p.account_number,
    p.site, p.covered_entity, p.site_type, p.program
UNION ALL
SELECT 'administration', {_month_start("a.administration_date")},
    a.hcpcs_code, {_NO_TEXT}, {_NO_TEXT}, a.clinic, a.covered_entity,
    {_NO_TEXT}, {_NO_TEXT}, a.inventory_type, a.drug_source,
    COUNT(*),
    SUM(CASE WHEN a.billing_units IS NULL THEN 1 ELSE 0 END),
    CAST(NULL AS DECIMAL(38, 6)), CAST(NULL AS DECIMAL(38, 4)),
    SUM(a.billing_units)
FROM pres.event_administration AS a
GROUP BY {_month_start("a.administration_date")}, a.hcpcs_code, a.clinic, a.covered_entity,
    a.inventory_type, a.drug_source
"""


def _units(where: str, column: str = "billing_units") -> str:
    return f"SUM(CASE WHEN {where} THEN l.{column} ELSE 0 END)"


_BOUGHT = "l.side = 'purchase' AND l.site_type = 'clinic'"
_GIVEN = "l.side = 'administration' AND l.inventory_type = 'Buy & Bill'"
_OURS = f"{_GIVEN} AND l.drug_source <> 'FPCC'"

_UNITS_BY_CODE_MONTH = f"""
WITH d AS (
    SELECT k.hcpcs_code, MIN(k.short_description) AS description
    FROM {_CROSSWALK_QUARTER} AS k
    GROUP BY k.hcpcs_code
)
SELECT l.month, l.hcpcs_code, d.description,
    {_units(f"{_BOUGHT} AND l.program = '340B'")} AS bought_340b,
    {_units(f"{_BOUGHT} AND l.program = 'WAC'")} AS bought_wac,
    {_units(f"{_BOUGHT} AND (l.program IS NULL OR l.program NOT IN ('340B', 'WAC'))")}
        AS bought_program_not_stated,
    {_units(_BOUGHT)} AS bought,
    {_units(_BOUGHT, "packages")} AS bought_packages,
    {_units(_BOUGHT, "amount")} AS bought_amount,
    {_units(_BOUGHT, "lines_without_units")} AS bought_lines_without_units,
    {_units("l.side = 'purchase' AND (l.site_type IS NULL OR l.site_type <> 'clinic')")}
        AS bought_on_other_accounts,
    {_units(_OURS)} AS administered,
    {_units(f"{_GIVEN} AND l.drug_source = '340B'")} AS administered_340b_patient,
    {_units(f"{_GIVEN} AND l.drug_source = 'not 340B'")} AS administered_not_340b_patient,
    {_units(f"{_GIVEN} AND l.drug_source = 'FPCC'")} AS administered_fpcc_drug,
    {_units("l.side = 'administration' AND l.inventory_type <> 'Buy & Bill'")}
        AS administered_other_inventory,
    {_units(_BOUGHT)} - {_units(_OURS)} AS bought_less_administered
FROM {_UNIT_LEDGER} AS l
LEFT JOIN d ON d.hcpcs_code = l.hcpcs_code
GROUP BY l.month, l.hcpcs_code, d.description
"""

_ATHENA = "pres.ehr_athena_eligibility"

# How an administration is given an invoice. Pairing every administration
# with every invoice line of its drug is 5.8 million pairs, and ranking them
# took the view from seconds to over ten minutes (2026-12-04: 76 seconds for
# the sort alone, 30 still with the sort replaced by an aggregate and the
# keys cast narrow). So nothing is paired. Invoice lines and administrations
# of one clinic and billing code are laid on one line of dates, and each
# administration reads the latest invoice line behind it and the earliest
# ahead of it with a running MAX and MIN: tens of thousands of rows, sorted
# once per window. On a shared day the administration sorts ahead of the
# invoice (`kind`), so an invoice dated the same day is not behind it: the
# drug given that morning was not the drug invoiced that day (developer,
# 2026-12-04: "assign the invoice from the day before the administration as
# much as possible").
#
# A `stamp` is an invoice line as one number that sorts by date: the day
# count times a step, plus the line's own number. A `pool` is the kind of
# account, 1 for 340B and 0 for anything else. An administration stands in
# both pools, once as `fit` = 1 (the pool its patient calls for) and once as
# `fit` = 0, so the account that fits is always preferred and the other is
# still found. An account's site names the clinics it buys for
# ("CT + SC + NV"); that text is compared with each clinic once per invoice
# line, and the keys are cast narrow, because hashing the views'
# NVARCHAR(2000) columns was a cost of its own.
_STAMP_STEP = 10_000_000  # more invoice lines than the purchases will ever hold
_PROGRAM_FITS = (
    "(w.drug_source = '340B' AND b.program = '340B')"
    " OR (w.drug_source = 'not 340B' AND (b.program IS NULL OR b.program <> '340B'))"
)
_LINE = "PARTITION BY v.clinic, v.hcpcs_code, v.pool"
_BEHIND = "ORDER BY v.day, v.kind ROWS UNBOUNDED PRECEDING"
_AHEAD = "ORDER BY v.day, v.kind ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING"


def _first_stamp(fit: int) -> str:
    """The stamps one administration read, in the order they are preferred:
    an invoice dated before the day before one dated on or after it, and
    the same NDC before another NDC of the same billing code."""
    columns = ("ndc_before", "code_before", "ndc_after", "code_after")
    return ", ".join(f"MAX(CASE WHEN o.fit = {fit} THEN o.{c} END)" for c in columns)


_ADMINISTRATION_COST = f"""
WITH want AS (
    SELECT DISTINCT CAST(e.clinic AS VARCHAR(100)) AS clinic,
        CAST(e.drug_source AS VARCHAR(8)) AS drug_source,
        CAST(e.hcpcs_code AS VARCHAR(20)) AS hcpcs_code, e.ndc, e.administration_date
    FROM pres.event_administration AS e
    WHERE e.inventory_type = 'Buy & Bill' AND e.drug_source <> 'FPCC'
        AND e.hcpcs_code IS NOT NULL AND e.clinic IS NOT NULL
        AND e.administration_date IS NOT NULL
),
buy AS (
    SELECT p.wholesaler, p.account_number, p.site, p.covered_entity, p.program,
        p.invoice_number, p.invoice_date, p.ndc, p.hcpcs_code,
        CAST(p.amount / p.billing_units AS DECIMAL(38, 6)) AS unit_cost,
        p.source_file_id, p.line_number,
        ROW_NUMBER() OVER (
            ORDER BY p.invoice_date, p.wholesaler, p.invoice_number,
                p.source_file_id, p.line_number) AS buy_id
    FROM pres.event_purchase AS p
    WHERE p.site_type = 'clinic' AND p.billing_units > 0 AND p.amount > 0
        AND p.invoice_date IS NOT NULL
),
ev AS (
    SELECT CAST(c.clinic AS VARCHAR(100)) AS clinic,
        CAST(b.hcpcs_code AS VARCHAR(20)) AS hcpcs_code, b.ndc,
        CASE WHEN b.program = '340B' THEN 1 ELSE 0 END AS pool,
        b.invoice_date AS day, 1 AS kind,
        CAST(DATEDIFF(DAY, '19000101', b.invoice_date) AS BIGINT) * {_STAMP_STEP}
            + b.buy_id AS stamp,
        CAST(NULL AS VARCHAR(8)) AS drug_source, CAST(NULL AS INT) AS fit
    FROM buy AS b
    JOIN (
        SELECT DISTINCT m.clinic FROM {_LOCATION_MAP} AS m WHERE m.clinic IS NOT NULL
    ) AS c ON b.site LIKE '%' + c.clinic + '%'
    UNION ALL
    SELECT w.clinic, w.hcpcs_code, w.ndc,
        CASE WHEN (w.drug_source = '340B' AND f.fit = 1)
                OR (w.drug_source <> '340B' AND f.fit = 0) THEN 1 ELSE 0 END,
        w.administration_date, 0, CAST(NULL AS BIGINT), w.drug_source, f.fit
    FROM want AS w
    CROSS JOIN (VALUES (1), (0)) AS f(fit)
),
asof AS (
    SELECT v.clinic, v.hcpcs_code, v.ndc, v.day, v.kind, v.drug_source, v.fit,
        MAX(v.stamp) OVER ({_LINE}, v.ndc {_BEHIND}) AS ndc_before,
        MIN(v.stamp) OVER ({_LINE}, v.ndc {_AHEAD}) AS ndc_after,
        MAX(v.stamp) OVER ({_LINE} {_BEHIND}) AS code_before,
        MIN(v.stamp) OVER ({_LINE} {_AHEAD}) AS code_after
    FROM ev AS v
),
best AS (
    SELECT o.clinic, o.drug_source, o.hcpcs_code, o.ndc, o.day AS administration_date,
        COALESCE({_first_stamp(1)},
            {_first_stamp(0)}) AS stamp
    FROM asof AS o
    WHERE o.kind = 0
    GROUP BY o.clinic, o.drug_source, o.hcpcs_code, o.ndc, o.day
),
pick AS (
    SELECT w.clinic, w.drug_source, w.hcpcs_code, w.ndc, w.administration_date,
        b.wholesaler, b.account_number, b.site, b.covered_entity, b.program,
        b.invoice_number, b.invoice_date, b.ndc AS invoice_ndc, b.unit_cost,
        b.source_file_id, b.line_number,
        CAST(CASE WHEN {_PROGRAM_FITS} THEN 1 ELSE 0 END AS BIT) AS program_fits
    FROM best AS w
    INNER HASH JOIN buy AS b ON b.buy_id = w.stamp % {_STAMP_STEP}
),
ath AS (
    SELECT {_name_key("t.patient_lastname + t.patient_firstname")} AS name_key,
        t.patientdob AS dob, MIN(t.curr_dprtmnt) AS department,
        COUNT(DISTINCT t.curr_dprtmnt) AS departments
    FROM {_ATHENA} AS t
    GROUP BY {_name_key("t.patient_lastname + t.patient_firstname")}, t.patientdob
)
SELECT a.administration_date, a.clinic, a.covered_entity,
    a.patient_identifier, a.patient_name, a.patient_dob,
    ath.department AS athena_department,
    COALESCE(ath.departments, 0) AS athena_departments,
    a.primary_payer, a.secondary_payer,
    a.inventory_type, a.drug_source, a.fpcc_match,
    a.qualified_std891132, a.qualified_std891281,
    a.ndc, a.drug_name, a.hcpcs_code, a.billing_units,
    CASE WHEN a.inventory_type <> 'Buy & Bill' THEN 'not clinic stock: drug supplied by a pharmacy'
         WHEN a.drug_source = 'FPCC' THEN 'FPCC drug: bought by FPCC, no invoice of ours'
         WHEN a.hcpcs_code IS NULL THEN 'no billing code on the administration'
         WHEN x.invoice_number IS NULL THEN 'no purchase of this drug on an account of this clinic'
         WHEN x.program_fits = 0 THEN 'invoice assigned, account program does not fit the patient'
         WHEN x.invoice_date >= a.administration_date
             THEN 'invoice assigned, dated on or after the administration'
         ELSE 'invoice assigned' END AS purchase_match,
    x.wholesaler, x.account_number, x.site AS account_site,
    x.covered_entity AS account_covered_entity, x.program AS account_program,
    x.invoice_number, x.invoice_date, x.invoice_ndc,
    DATEDIFF(DAY, x.invoice_date, a.administration_date) AS invoice_days_before,
    x.unit_cost,
    CAST(a.billing_units * x.unit_cost AS DECIMAL(38, 4)) AS estimated_drug_cost,
    x.source_file_id AS invoice_file_id, x.line_number AS invoice_line_number,
    a.source_file_id, a.line_number
FROM pres.event_administration AS a
LEFT HASH JOIN pick AS x
    ON x.clinic = a.clinic AND x.drug_source = a.drug_source
    AND x.hcpcs_code = a.hcpcs_code AND x.ndc = a.ndc
    AND x.administration_date = a.administration_date
    AND a.inventory_type = 'Buy & Bill'
LEFT HASH JOIN ath
    ON ath.dob = a.patient_dob AND ath.name_key = {_name_key("a.patient_name")}
"""

# The order log is read from `curated`, not from its current view: a period
# that has been signed off reads the rows that were current at the sign-off.
_ORDERS = "curated.logistics_buybill_orders"
_ORDERS_ARCHIVE = "curated.logistics_buybill_orders_archive"
_SIGNOFF = "meta.recon_signoff"
_ORDER_LOG_CHANGE = "pres.recon_order_log_change"

# The sign-offs in force: one row per signed-off month, none for an open one.
_SIGNED_OFF = (
    "SELECT s.period_start, s.period_end, s.signed_off_at, s.signed_off_by"
    f" FROM {_SIGNOFF} AS s WHERE s.reopened_at IS NULL"
)


def _as_signed_off(alias: str) -> str:
    """Which version of an order line is read (developer, 2026-12-07): in an
    open month the current one, in a signed-off month the one that was
    current at the sign-off. A line belongs to the month of its order date;
    a line with no order date is always open."""
    a = alias
    return (
        f"LEFT JOIN so ON {a}.order_date BETWEEN so.period_start AND so.period_end\n"
        f"    WHERE ((so.period_start IS NULL AND {a}.superseded_by IS NULL)\n"
        f"        OR (so.period_start IS NOT NULL AND {a}.created_at <= so.signed_off_at\n"
        f"            AND ({a}.superseded_at IS NULL OR {a}.superseded_at > so.signed_off_at)))"
    )


#: The first order date the current workbook answers for. January and
#: February 2026 are in both workbooks; from this date the archive is not read.
_ORDER_LOG_HANDOVER = "2026-01-01"


def _first_word(expr: str) -> str:
    """The leading run of letters of a product name, upper case: the brand as
    the team types it (``ORENCIA 250MG`` and ``Orencia`` compare equal)."""
    return f"UPPER(LEFT(LTRIM({expr}), PATINDEX('%[^A-Za-z]%', LTRIM({expr}) + ' ') - 1))"


# The logistics team's order log, both workbooks as one list. The wholesaler
# is spelled as the purchases spell it, and the account is the number alone:
# the archive sometimes gives a CuraScript account by its last five digits
# (95824 for 0120095824). A cell that holds a remark instead of an account or
# an arrival date leaves that column empty; the text stays in the `_as_written`
# column beside it. For CuraScript the log's invoice number is the wholesaler's
# order number, so `invoice_number` is compared with one or the other
# according to the wholesaler. The covered entity is the account's on the
# order date, from the same map the purchases use.
_ORDER = f"""
WITH so AS (
    {_SIGNED_OFF}
),
o AS (
    SELECT 'logistics.buybill.orders' AS source_key, n.wholesaler, n.account_number,
        n.order_date, n.order_number, n.clinic_name, n.product_name, n.quantity, n.arrival,
        n.invoice_number, n.patient_name, n.patient_number, n.encounter_number,
        n.source_file_id, n.line_number
    FROM {_ORDERS} AS n
    {_as_signed_off("n")}
    UNION ALL
    SELECT 'logistics.buybill.orders_archive', a.wholesaler, a.account_number,
        a.order_date, a.order_number, a.clinic_name, a.product_name, a.quantity, a.arrival,
        a.invoice_number, a.patient_name, CAST(NULL AS NVARCHAR(1000)),
        CAST(NULL AS NVARCHAR(1000)), a.source_file_id, a.line_number
    FROM {_ORDERS_ARCHIVE} AS a
    {_as_signed_off("a")}
        AND (a.order_date IS NULL OR a.order_date < '{_ORDER_LOG_HANDOVER}')
),
k AS (
    SELECT o.*, UPPER(LTRIM(RTRIM(o.wholesaler))) AS w,
        TRY_CAST(o.account_number AS BIGINT) AS acct
    FROM o
),
n AS (
    SELECT k.*,
        CASE k.w WHEN 'CSD' THEN 'CuraScript' WHEN 'ABC' THEN 'ABC'
            WHEN 'CARDINAL' THEN 'Cardinal' END AS wholesaler_name,
        CASE WHEN k.w = 'CSD' AND k.acct BETWEEN 10000 AND 99999 THEN 120000000 + k.acct
             ELSE k.acct END AS account
    FROM k
)
SELECT n.source_key, n.order_date, n.wholesaler_name AS wholesaler,
    n.wholesaler AS wholesaler_as_written,
    n.account AS account_number, n.account_number AS account_as_written,
    n.order_number, n.clinic_name, n.product_name,
    {_first_word("n.product_name")} AS product_word,
    n.quantity,
    COALESCE(TRY_CONVERT(DATE, n.arrival, 120), TRY_CONVERT(DATE, n.arrival, 101)) AS arrival_date,
    n.arrival AS arrival_as_written,
    NULLIF(LTRIM(RTRIM(n.invoice_number)), '') AS invoice_number,
    n.patient_name, {_name_key("n.patient_name")} AS name_key,
    n.patient_number, n.encounter_number,
    m.site_type, m.site, m.covered_entity, m.program,
    n.source_file_id, n.line_number
FROM n
LEFT JOIN {_ACCOUNT_MAP} AS m
    ON m.wholesaler = n.wholesaler_name
    AND TRY_CAST(m.account_number AS BIGINT) = n.account
    AND (m.effective_from IS NULL OR n.order_date >= m.effective_from)
    AND (m.effective_to IS NULL OR n.order_date <= m.effective_to)
"""

# What happened to a signed-off month's order lines after the sign-off. The
# reconciliation does not read these rows; a person does. An edited line is
# two rows here: the version that was removed and the one written in its
# place (the log has no line identifier to pair them by).
_ORDER_LOG_CHANGE_BODY = f"""
WITH so AS (
    {_SIGNED_OFF}
),
v AS (
    SELECT 'logistics.buybill.orders' AS source_key, n.wholesaler, n.account_number,
        n.order_date, n.order_number, n.clinic_name, n.product_name, n.quantity, n.arrival,
        n.invoice_number, n.patient_name, n.as_of, n.created_at, n.superseded_at,
        n.superseded_by, n.supersede_reason, n.source_file_id, n.line_number
    FROM {_ORDERS} AS n
    UNION ALL
    SELECT 'logistics.buybill.orders_archive', a.wholesaler, a.account_number,
        a.order_date, a.order_number, a.clinic_name, a.product_name, a.quantity, a.arrival,
        a.invoice_number, a.patient_name, a.as_of, a.created_at, a.superseded_at,
        a.superseded_by, a.supersede_reason, a.source_file_id, a.line_number
    FROM {_ORDERS_ARCHIVE} AS a
    WHERE a.order_date < '{_ORDER_LOG_HANDOVER}'
)
SELECT so.period_start, so.period_end, so.signed_off_at, so.signed_off_by,
    CASE WHEN v.created_at > so.signed_off_at THEN 'written after the sign-off'
         ELSE 'removed after the sign-off' END AS change,
    CASE WHEN v.created_at > so.signed_off_at THEN v.created_at
         ELSE v.superseded_at END AS changed_at,
    v.source_key, v.wholesaler, v.account_number, v.order_date, v.order_number,
    v.clinic_name, v.product_name, v.quantity, v.arrival, v.invoice_number, v.patient_name,
    v.as_of, v.supersede_reason, v.source_file_id, v.line_number
FROM v
INNER JOIN so ON v.order_date BETWEEN so.period_start AND so.period_end
WHERE (v.created_at > so.signed_off_at AND v.superseded_by IS NULL)
    OR (v.created_at <= so.signed_off_at AND v.superseded_at > so.signed_off_at)
"""

_ORDER_LINK = "pres.recon_order_link"

#: How long after the order its invoice may be dated when the log gives no
#: usable number. Of the 4,767 lines linked by number on 2026-12-07, all but
#: 17 were invoiced within three days of the order.
_INVOICED_WITHIN_DAYS = 3

#: How long after it arrived (or was ordered) a logged drug may be given and
#: still be the drug of that order line.
_GIVEN_WITHIN_DAYS = 90


def _reference(expr: str) -> str:
    """An invoice or order number as two reports can be compared on it: trimmed,
    upper case, without leading zeros."""
    t = f"LTRIM(RTRIM({expr}))"
    return f"CAST(UPPER(SUBSTRING({t}, PATINDEX('%[^0]%', {t} + '.'), 100)) AS VARCHAR(100))"


# The log's number for a line is the wholesaler's invoice number, except at
# CuraScript, where the team writes the order number. `ref` is whichever the
# wholesaler is known by, on both sides.
_PURCHASE_REF = _reference(
    "CASE WHEN p.wholesaler = 'CuraScript' THEN COALESCE(p.original_order_number, p.order_number)"
    " ELSE p.invoice_number END"
)
# CuraScript never edits an invoice: a re-pricing is a credit and a new bill,
# dated on the day of the correction and naming the invoice they correct. A
# `chain` is an original invoice's lines for one NDC with every correction of
# them. Only CuraScript names an original; elsewhere a line is its own chain.
_IS_CORRECTION = (
    "p.wholesaler = 'CuraScript' AND p.original_invoice_number IS NOT NULL"
    " AND p.original_invoice_number <> p.invoice_number"
)
_CHAIN_REF = _reference(
    "CASE WHEN p.wholesaler = 'CuraScript'"
    " THEN COALESCE(p.original_invoice_number, p.invoice_number) ELSE p.invoice_number END"
)
# CuraScript prints the price agreement of every line; a 340B price names the
# program (340B, PHS) or its prime vendor (Apexus). Five characters wide, so
# it can ride behind a date in one sortable string.
_PRICE = (
    "CASE WHEN p.wholesaler <> 'CuraScript' THEN NULL"
    " WHEN p.price_agreement IS NULL THEN 'none '"
    " WHEN p.price_agreement LIKE '%340B%' OR p.price_agreement LIKE '%PHS%'"
    " OR p.price_agreement LIKE '%APEXUS%' THEN '340B ' ELSE 'other' END"
)
_PURCHASE_WORD = f"CAST({_first_word('p.item_description')} AS VARCHAR(100))"

# One order line of the log, linked both ways: to the wholesaler's invoice
# lines it names, and to the administration the drug was ordered for. Nothing
# is paired line to line: the invoice side is the lines of that number,
# account and brand summed, and the administration side is one patient, brand
# and day (an infusion is several rows, one per vial size). Every join is an
# equality on narrow columns so the database can hash it.
_ORDER_LINK_BODY = f"""
WITH o AS (
    SELECT e.*, {_reference("e.invoice_number")} AS ref,
        CAST(e.product_word AS VARCHAR(100)) AS word,
        CAST(e.name_key AS VARCHAR(200)) AS patient_key,
        COALESCE(e.arrival_date, e.order_date) AS from_date
    FROM pres.event_order AS e
),
pl AS (
    SELECT CAST(p.wholesaler AS VARCHAR(20)) AS wholesaler,
        TRY_CAST(p.account_number AS BIGINT) AS account,
        {_PURCHASE_REF} AS ref, {_PURCHASE_WORD} AS word,
        p.invoice_number, p.invoice_date, p.ndc, p.hcpcs_code, p.quantity, p.amount,
        p.billing_units
    FROM pres.event_purchase AS p
    WHERE p.wholesaler IN ('ABC', 'Cardinal', 'CuraScript')
),
inv AS (
    SELECT l.wholesaler, l.account, l.ref, l.word,
        MIN(l.invoice_number) AS invoice_number, MIN(l.invoice_date) AS invoice_date,
        COUNT(*) AS invoice_lines, SUM(l.quantity) AS invoice_quantity,
        SUM(l.amount) AS invoice_amount, SUM(l.billing_units) AS invoice_billing_units,
        MIN(l.ndc) AS invoice_ndc, MIN(l.hcpcs_code) AS invoice_hcpcs_code
    FROM pl AS l
    WHERE l.ref <> ''
    GROUP BY l.wholesaler, l.account, l.ref, l.word
),
seen AS (
    SELECT DISTINCT l.wholesaler, l.ref FROM pl AS l WHERE l.ref <> ''
),
named AS (
    SELECT DISTINCT i.wholesaler, i.account, i.ref, i.word
    FROM o
    INNER HASH JOIN inv AS i
        ON i.wholesaler = o.wholesaler AND i.account = o.account_number
        AND i.ref = o.ref AND i.word = o.word
),
free AS (
    SELECT i.*
    FROM inv AS i
    LEFT HASH JOIN named AS t
        ON t.wholesaler = i.wholesaler AND t.account = i.account
        AND t.ref = i.ref AND t.word = i.word
    WHERE t.ref IS NULL AND i.invoice_quantity > 0 AND i.invoice_date IS NOT NULL
),
near AS (
    SELECT o.source_file_id, o.line_number, f.ref, f.invoice_number, f.invoice_date,
        f.invoice_lines, f.invoice_quantity, f.invoice_amount, f.invoice_billing_units,
        f.invoice_ndc, f.invoice_hcpcs_code,
        COUNT(*) OVER (PARTITION BY o.source_file_id, o.line_number) AS candidates,
        ROW_NUMBER() OVER (
            PARTITION BY o.source_file_id, o.line_number
            ORDER BY f.invoice_date, f.ref) AS pick
    FROM o
    INNER HASH JOIN free AS f
        ON f.wholesaler = o.wholesaler AND f.account = o.account_number AND f.word = o.word
    WHERE f.invoice_date BETWEEN o.order_date
        AND DATEADD(DAY, {_INVOICED_WITHIN_DAYS}, o.order_date)
),
adm AS (
    SELECT CAST({_name_key("a.patient_name")} AS VARCHAR(200)) AS patient_key,
        CAST({_first_word("a.drug_name")} AS VARCHAR(100)) AS word,
        a.administration_date, a.patient_identifier, a.clinic,
        COUNT(*) AS administration_rows, SUM(a.billing_units) AS billing_units,
        MAX(CASE WHEN a.drug_source = 'FPCC' THEN 1 ELSE 0 END) AS fpcc,
        MAX(CAST(a.qualified_std891132 AS INT)) AS std891132,
        MAX(CAST(a.qualified_std891281 AS INT)) AS std891281
    FROM pres.event_administration AS a
    WHERE a.administration_date IS NOT NULL
    GROUP BY {_name_key("a.patient_name")}, {_first_word("a.drug_name")},
        a.administration_date, a.patient_identifier, a.clinic
),
hit AS (
    SELECT o.source_file_id, o.line_number,
        MAX(CASE WHEN q.word = o.word THEN 1 ELSE 0 END) AS drug_found
    FROM o
    INNER HASH JOIN (SELECT DISTINCT d.patient_key, d.word FROM adm AS d) AS q
        ON q.patient_key = o.patient_key
    WHERE o.patient_key <> ''
    GROUP BY o.source_file_id, o.line_number
),
cand AS (
    SELECT o.source_file_id, o.line_number, d.administration_date, d.patient_identifier,
        d.clinic, d.administration_rows, d.billing_units, d.fpcc, d.std891132, d.std891281,
        ROW_NUMBER() OVER (
            PARTITION BY o.source_file_id, o.line_number
            ORDER BY d.administration_date, d.patient_identifier, d.clinic) AS pick
    FROM o
    INNER HASH JOIN adm AS d ON d.patient_key = o.patient_key AND d.word = o.word
    WHERE o.patient_key <> ''
        AND DATEDIFF(DAY, o.from_date, d.administration_date)
            BETWEEN 0 AND {_GIVEN_WITHIN_DAYS}
)
SELECT o.source_key, o.order_date, o.arrival_date, o.wholesaler, o.account_number,
    o.site AS account_site, o.covered_entity, o.program,
    o.order_number, o.clinic_name, o.product_name, o.product_word, o.quantity,
    o.invoice_number AS invoice_as_written, o.ref AS invoice_ref,
    CASE WHEN o.wholesaler IS NULL THEN 'wholesaler not recognised'
         WHEN i.ref IS NOT NULL THEN 'invoice found'
         WHEN n.ref IS NOT NULL THEN 'invoice by account, brand and date'
         WHEN o.ref IS NULL OR o.ref = '' THEN 'no invoice number on the line'
         WHEN s.ref IS NOT NULL THEN 'number found, another account or drug'
         ELSE 'number not on the wholesaler report' END AS invoice_match,
    CASE WHEN i.ref IS NULL THEN n.candidates END AS invoices_near_the_order,
    COALESCE(i.ref, n.ref) AS matched_ref,
    COALESCE(i.invoice_number, n.invoice_number) AS invoice_number,
    COALESCE(i.invoice_date, n.invoice_date) AS invoice_date,
    COALESCE(i.invoice_lines, n.invoice_lines) AS invoice_lines,
    COALESCE(i.invoice_quantity, n.invoice_quantity) AS invoice_quantity,
    COALESCE(i.invoice_amount, n.invoice_amount) AS invoice_amount,
    COALESCE(i.invoice_billing_units, n.invoice_billing_units) AS invoice_billing_units,
    COALESCE(i.invoice_ndc, n.invoice_ndc) AS invoice_ndc,
    COALESCE(i.invoice_hcpcs_code, n.invoice_hcpcs_code) AS invoice_hcpcs_code,
    o.patient_name, o.patient_number, o.encounter_number,
    CASE WHEN o.patient_key IS NULL OR o.patient_key = '' THEN 'no patient on the line'
         WHEN c.line_number IS NOT NULL THEN 'administered'
         WHEN h.line_number IS NULL THEN 'patient not found in WeInfuse'
         WHEN h.drug_found = 0 THEN 'patient found, never this drug'
         ELSE 'patient and drug found, no administration within {_GIVEN_WITHIN_DAYS} days'
         END AS administration_match,
    c.administration_date,
    DATEDIFF(DAY, o.from_date, c.administration_date) AS days_to_administration,
    c.patient_identifier, c.clinic, c.administration_rows,
    c.billing_units AS administered_billing_units,
    CAST(c.fpcc AS BIT) AS fpcc_drug,
    CAST(c.std891132 AS BIT) AS qualified_std891132,
    CAST(c.std891281 AS BIT) AS qualified_std891281,
    CAST(CASE o.covered_entity WHEN 'STD891132' THEN c.std891132
        WHEN 'STD891281' THEN c.std891281
        WHEN 'STD06489' THEN CASE WHEN c.clinic = 'CT' THEN 1 ELSE 0 END
        END AS BIT) AS qualified_under_account_entity,
    o.source_file_id, o.line_number
FROM o
LEFT HASH JOIN inv AS i
    ON i.wholesaler = o.wholesaler AND i.account = o.account_number
    AND i.ref = o.ref AND i.word = o.word
LEFT HASH JOIN near AS n
    ON n.source_file_id = o.source_file_id AND n.line_number = o.line_number AND n.pick = 1
LEFT HASH JOIN seen AS s
    ON s.wholesaler = o.wholesaler AND s.ref = o.ref
LEFT HASH JOIN hit AS h
    ON h.source_file_id = o.source_file_id AND h.line_number = o.line_number
LEFT HASH JOIN cand AS c
    ON c.source_file_id = o.source_file_id AND c.line_number = o.line_number AND c.pick = 1
"""

#: How long after the last credit of a batch its re-billing may be dated.
_REBILLED_WITHIN_DAYS = 15

# A CuraScript credit at a 340B price that names no other invoice takes back
# a sale the report does not hold: the report starts 2024-08-06, and every
# 340B sale in it that was taken back is taken back by a correction that
# names it (measured 2026-12-08 on the one drug this happened to at scale).
# The sale is therefore older than the report and so than the period. The
# drug was billed again at list in the same days, on new invoices that name
# nothing either: on 2026-12-08, 228 such credits stood beside 228 such
# sales on six accounts, package for package on all but one. Both sides
# belong to a purchase before the period (developer, 2026-12-08: "if they
# are in 2024, yes") and carry no purchase date.
_EARLIER = (
    "CASE WHEN u.account IS NULL THEN NULL"
    " WHEN p.amount < 0 AND p.price = '340B ' THEN 'credit of an earlier purchase'"
    " WHEN p.amount > 0 AND p.price <> '340B ' AND p.invoice_date BETWEEN u.first_credit"
    f" AND DATEADD(day, {_REBILLED_WITHIN_DAYS}, u.last_credit)"
    " THEN 'rebill of an earlier purchase' END"
)

# One clinic invoice line with what the order log says became of it. The
# log's lines for that number, account and brand are counted, not allocated:
# two invoice lines of one brand on one invoice (two vial sizes) read the
# same order lines.
_PURCHASE_ORDER = f"""
WITH lk AS (
    SELECT CAST(k.wholesaler AS VARCHAR(20)) AS wholesaler, k.account_number AS account,
        k.matched_ref AS ref, CAST(k.product_word AS VARCHAR(100)) AS word,
        MIN(CASE WHEN k.invoice_match = 'invoice found' THEN 'number'
            ELSE 'account, brand and date' END) AS linked_by,
        COUNT(*) AS order_lines, SUM(k.quantity) AS ordered_quantity,
        SUM(CASE WHEN k.administration_match <> 'no patient on the line' THEN 1 ELSE 0 END)
            AS order_lines_with_patient,
        SUM(CASE WHEN k.administration_match = 'administered' THEN 1 ELSE 0 END)
            AS order_lines_administered,
        SUM(CASE WHEN k.qualified_under_account_entity = 1 THEN 1 ELSE 0 END)
            AS order_lines_qualified,
        SUM(CASE WHEN k.fpcc_drug = 1 THEN 1 ELSE 0 END) AS order_lines_fpcc,
        COUNT(DISTINCT k.patient_identifier) AS patients,
        MIN(k.administration_date) AS first_administration,
        MAX(k.administration_date) AS last_administration
    FROM {_ORDER_LINK} AS k
    WHERE k.matched_ref IS NOT NULL
    GROUP BY k.wholesaler, k.account_number, k.matched_ref, k.product_word
)
,
c AS (
    SELECT p.*, TRY_CAST(p.account_number AS BIGINT) AS account,
        CASE WHEN {_IS_CORRECTION} THEN 1 ELSE 0 END AS is_correction,
        {_CHAIN_REF} AS chain_ref, {_PURCHASE_REF} AS log_ref, {_PURCHASE_WORD} AS word,
        {_PRICE} AS price
    FROM pres.event_purchase AS p
    WHERE p.site_type = 'clinic'
),
ch AS (
    SELECT c.wholesaler, c.account, c.chain_ref, c.ndc,
        COUNT(*) AS chain_lines, SUM(c.is_correction) AS corrections,
        SUM(c.quantity) AS net_quantity, SUM(c.amount) AS net_amount,
        SUM(c.billing_units) AS net_billing_units,
        MIN(CASE WHEN c.is_correction = 0 THEN c.invoice_date END) AS purchase_date,
        RIGHT(MAX(CASE WHEN c.amount > 0
            THEN CONVERT(CHAR(8), c.invoice_date, 112) + c.price END), 5) AS final_price
    FROM c
    GROUP BY c.wholesaler, c.account, c.chain_ref, c.ndc
),
u AS (
    SELECT c.account, c.ndc, MIN(c.invoice_date) AS first_credit,
        MAX(c.invoice_date) AS last_credit
    FROM c
    WHERE c.wholesaler = 'CuraScript' AND c.is_correction = 0 AND c.amount < 0
        AND c.price = '340B '
    GROUP BY c.account, c.ndc
)
SELECT p.wholesaler, p.account_number, p.site AS account_site, p.covered_entity, p.program,
    p.invoice_date, p.invoice_number, p.order_number, p.ndc, p.item_description, p.hcpcs_code,
    p.quantity, p.amount, p.billing_units, p.price_agreement,
    COALESCE({_EARLIER},
        CASE WHEN p.is_correction = 1 THEN 'correction' ELSE 'sale' END) AS line_kind,
    p.original_invoice_number,
    CASE WHEN {_EARLIER} IS NOT NULL THEN NULL
        WHEN p.wholesaler = 'CuraScript' THEN ch.purchase_date ELSE p.invoice_date END
        AS purchase_date,
    ch.chain_lines, ch.corrections AS chain_corrections, ch.net_quantity AS chain_net_quantity,
    ch.net_amount AS chain_net_amount, ch.net_billing_units AS chain_net_billing_units,
    CASE ch.final_price WHEN '340B ' THEN '340B price' WHEN 'other' THEN 'other price'
        WHEN 'none ' THEN 'no agreement' END AS chain_final_price,
    CAST(CASE WHEN ch.corrections > 0 AND ch.final_price = 'other' THEN 1 ELSE 0 END AS BIT)
        AS rebilled,
    CASE WHEN lk.order_lines IS NULL THEN 'not in the order log'
         WHEN lk.order_lines_with_patient = 0 THEN 'logged without a patient'
         WHEN lk.order_lines_administered = 0 THEN 'logged to a patient, no administration found'
         WHEN lk.order_lines_administered < lk.order_lines
             THEN 'logged, some lines administered'
         WHEN lk.order_lines_qualified < lk.order_lines_administered
             THEN 'administered, a patient not qualified under the account''s entity'
         ELSE 'administered to qualified patients' END AS log_match,
    lk.linked_by, lk.order_lines, lk.ordered_quantity, lk.order_lines_with_patient,
    lk.order_lines_administered, lk.order_lines_qualified, lk.order_lines_fpcc, lk.patients,
    lk.first_administration, lk.last_administration,
    p.source_file_id, p.line_number
FROM c AS p
INNER HASH JOIN ch
    ON ch.wholesaler = p.wholesaler AND ch.account = p.account
    AND ch.chain_ref = p.chain_ref
    AND (ch.ndc = p.ndc OR (ch.ndc IS NULL AND p.ndc IS NULL))
LEFT HASH JOIN lk
    ON lk.wholesaler = p.wholesaler AND lk.account = p.account
    AND lk.ref = p.log_ref AND lk.word = p.word
LEFT HASH JOIN u
    ON u.account = p.account AND u.ndc = p.ndc
    AND p.wholesaler = 'CuraScript' AND p.is_correction = 0
"""

#: name -> (the objects that must exist before the view can be created, body)
EVENT_VIEWS: dict[str, tuple[tuple[str, ...], str]] = {
    # Before the purchases, which read it.
    _CROSSWALK_QUARTER: (
        (_CROSSWALK_TYPED, "meta.source_file"),
        _CROSSWALK_BY_QUARTER,
    ),
    "pres.event_purchase": (
        (
            "pres.wholesaler_abc_purchases",
            "pres.wholesaler_cardinal_invoice",
            "pres.wholesaler_curascript_invoice",
            "pres.wholesaler_mckesson_invoice",
            _CROSSWALK_QUARTER,
            _ACCOUNT_MAP,
        ),
        _PURCHASE,
    ),
    "pres.event_claim": (
        (
            "pres.tpa_pharmaforce_claims",
            "pres.tpa_wellpartner_claims",
            "pres.tpa_prxp_transactions",
            "pres.tpa_rosemont_claims",
            "pres.tpa_rosemontlv_claims",
            _LOCATION_MAP,
        ),
        _CLAIM,
    ),
    "pres.event_order": ((_ORDERS, _ORDERS_ARCHIVE, _SIGNOFF, _ACCOUNT_MAP), _ORDER),
    _ORDER_LOG_CHANGE: ((_ORDERS, _ORDERS_ARCHIVE, _SIGNOFF), _ORDER_LOG_CHANGE_BODY),
    # Before the administrations, which read it.
    _FPCC_MATCH: (
        (
            _FPCC_LIST,
            "pres.dispense_weinfuse_administered",
            "pres.dispense_weinfuse_patients",
            "pres.reference_cms_asp_crosswalk",
            _LOCATION_MAP,
        ),
        _FPCC_ORDER_MATCH,
    ),
    "pres.event_administration": (
        (
            "pres.dispense_weinfuse_administered",
            "pres.dispense_weinfuse_patients",
            "pres.ehr_athena_eligibility",
            *_QUALIFICATION.values(),
            _FPCC_MATCH,
            _LOCATION_MAP,
        ),
        _ADMINISTRATION,
    ),
    # After both event views, which it stacks.
    _UNIT_LEDGER: (
        ("pres.event_purchase", "pres.event_administration"),
        _UNIT_LEDGER_BODY,
    ),
    "pres.recon_administration_cost": (
        ("pres.event_purchase", "pres.event_administration", _ATHENA, _LOCATION_MAP),
        _ADMINISTRATION_COST,
    ),
    "pres.recon_units_by_code_month": (
        (_UNIT_LEDGER, _CROSSWALK_QUARTER),
        _UNITS_BY_CODE_MONTH,
    ),
    # After the three event views it reads.
    _ORDER_LINK: (
        ("pres.event_order", "pres.event_purchase", "pres.event_administration"),
        _ORDER_LINK_BODY,
    ),
    "pres.recon_purchase_order": (("pres.event_purchase", _ORDER_LINK), _PURCHASE_ORDER),
}


def event_statements() -> list[str]:
    """One guarded ``CREATE OR ALTER VIEW`` per event view.

    Run after every source's own views exist. The guard is the existence of
    everything the view reads, so a database that lacks one of the sources
    simply has no such view rather than a failed migration; re-running
    replaces the view, which is how an edit here reaches the readers.
    """
    statements = []
    for name, (needs, body) in EVENT_VIEWS.items():
        guard = " AND ".join(f"OBJECT_ID('{obj}') IS NOT NULL" for obj in needs)
        sql = f"CREATE OR ALTER VIEW {name} AS{body.rstrip()}".replace("'", "''")
        statements.append(f"IF {guard} EXEC(N'{sql}')")
    return statements
