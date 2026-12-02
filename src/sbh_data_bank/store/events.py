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

_ADMINISTRATION = f"""
SELECT 'dispense.weinfuse.administered' AS source_key,
    a.location_id, a.location, a.administration_date, a.order_id, a.appointment_id,
    a.appointment_status, a.inventory_type, a.patient_identifier,
    CONCAT(a.patient_last_name, ', ', a.patient_first_name) AS patient_name,
    COALESCE(a.date_of_birth, w.date_of_birth) AS patient_dob,
    CAST(a.outer_ndc AS CHAR(11)) AS ndc, CAST(a.inner_ndc AS CHAR(11)) AS inner_ndc,
    a.label_name AS drug_name, a.billing_code_hcpcs AS hcpcs_code, a.billing_units,
    a.primary_insurance_plan AS primary_payer, a.secondary_insurance_plan AS secondary_payer,
    m.clinic, m.covered_entity,
    a.source_file_id, a.line_number
FROM pres.dispense_weinfuse_administered AS a
LEFT JOIN pres.dispense_weinfuse_patients AS w
    ON w.patient_identifier = a.patient_identifier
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
    "pres.event_administration": (
        (
            "pres.dispense_weinfuse_administered",
            "pres.dispense_weinfuse_patients",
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
