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

A row whose account or place the mapping does not know, or knows without an
entity, has ``covered_entity`` NULL. It is counted for no entity and is found
with ``WHERE covered_entity IS NULL``.
"""

from __future__ import annotations

__all__ = ["EVENT_VIEWS", "event_statements"]

_ACCOUNT_MAP = "pres.reference_entity_account_map"
_LOCATION_MAP = "pres.reference_entity_location_map"

# An account number is compared as a number: ABC and CuraScript print leading
# zeros in one report and not in another.
_PURCHASE = f"""
WITH p AS (
    SELECT 'wholesaler.abc.purchases' AS source_key, 'ABC' AS wholesaler,
        a.account AS account_number, a.account_name, a.invoice_date,
        a.invoice AS invoice_number, CAST(a.ndc AS CHAR(11)) AS ndc,
        a.product_description AS item_description, a.shipped_qty AS quantity,
        a.invoice_ext_amt AS amount, a.contract_abbrev_name AS price_agreement,
        CAST(NULL AS NVARCHAR(2000)) AS vendor_340b_id, a.source_file_id, a.line_number
    FROM pres.wholesaler_abc_purchases AS a
    UNION ALL
    SELECT 'wholesaler.cardinal.invoice', 'Cardinal',
        c.account_number, c.account_name, c.invoice_date,
        c.invoice_number, CAST(c.ndc AS CHAR(11)),
        c.trade_name, c.shipped_quantity,
        c.purchase_amount, c.invoice_type,
        CAST(NULL AS NVARCHAR(2000)), c.source_file_id, c.line_number
    FROM pres.wholesaler_cardinal_invoice AS c
    UNION ALL
    SELECT 'wholesaler.curascript.invoice', 'CuraScript',
        s.ship_to_number, s.ship_to_name, s.invoice_date,
        s.invoice_credit_number, CAST(s.ndc AS CHAR(11)),
        s.product_description, s.quantity_shipped_returned,
        s.extended_sell_price_inv, s.agreement_description_inv,
        CAST(NULL AS NVARCHAR(2000)), s.source_file_id, s.line_number
    FROM pres.wholesaler_curascript_invoice AS s
    UNION ALL
    SELECT 'wholesaler.mckesson.invoice', 'McKesson',
        i.account_number, i.account_name, i.invoice_credit_date,
        i.invoice_credit_number,
        CAST(CASE WHEN LEN(i.ndc_upc_current) = 11 AND i.ndc_upc_current NOT LIKE '%[^0-9]%'
             THEN i.ndc_upc_current END AS CHAR(11)),
        i.item_description, i.net_quantity,
        i.extended_price, i.contract_lead_name,
        CAST(NULL AS NVARCHAR(2000)), i.source_file_id, i.line_number
    FROM pres.wholesaler_mckesson_invoice AS i
)
SELECT p.source_key, p.wholesaler, p.account_number, p.account_name, p.invoice_date,
    p.invoice_number, p.ndc, p.item_description, p.quantity, p.amount,
    p.price_agreement, p.vendor_340b_id,
    m.site_type, m.site, m.covered_entity, m.program,
    p.source_file_id, p.line_number
FROM p
LEFT JOIN {_ACCOUNT_MAP} AS m
    ON m.wholesaler = p.wholesaler
    AND TRY_CAST(m.account_number AS BIGINT) = TRY_CAST(p.account_number AS BIGINT)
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

#: name -> (the objects that must exist before the view can be created, body)
EVENT_VIEWS: dict[str, tuple[tuple[str, ...], str]] = {
    "pres.event_purchase": (
        (
            "pres.wholesaler_abc_purchases",
            "pres.wholesaler_cardinal_invoice",
            "pres.wholesaler_curascript_invoice",
            "pres.wholesaler_mckesson_invoice",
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
