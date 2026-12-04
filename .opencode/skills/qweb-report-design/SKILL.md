---
name: QWeb Report Design
description: Build and polish Odoo 17 QWeb PDF reports such as invoices, delivery notes, mission statements, and printable summaries.
---

# QWeb Report Design

Use this skill when creating or restyling a PDF report in Odoo 17.

## Report anatomy

A report needs all of these:

1. **Paper format** (`report.paperformat`): A4/Letter, orientation, margins, DPI,
   header spacing.
2. **Report action** (`ir.actions.report`): `model`, `report_type` (`qweb-pdf`
   or `qweb-html`), `report_name`, `print_report_name`, optional
   `binding_model_id` + `binding_type="report"`.
3. **QWeb template**: `web.html_container`, then `web.external_layout` for the
   company header/footer, then the document body.
4. **Optional print CSS**: page breaks, repeated table headers, hidden columns.
5. **Data test**: render with real records, long names, zero tax, multiple
   lines, and a second page.

## Invoice layout that looks professional

- Header band: company identity from `web.external_layout`; document title
  ("FACTURE") and number/date clearly separated.
- Two-column block: **Facturé à** (client name, address, VAT, contact) and
  **Détails** (mission/reference, vehicle, driver, dates).
- Line item table: description, quantity/unit, unit price, total. Right-align
  money; use `font-variant-numeric: tabular-nums`.
- Totals block aligned right: Total HT, TVA, Total TTC with a strong final row.
- Conditions: payment term, validity, thank-you line, legal mention if relevant.
- Draft watermark/banner when the document is not validated.
- Keep enough white space; do not fill the page edge to edge.

## QWeb rules

- Use `t-call="web.external_layout"`; do not rebuild the company header by hand.
- Use `t-field` with the `monetary` widget for money:

```xml
<span t-field="doc.amount_total"
      t-options='{"widget": "monetary", "display_currency": doc.currency_id}'/>
```

- Use `t-out`/`t-esc` for computed strings; never concatenate untrusted text into
  markup.
- For long tables, let the table flow across pages. `thead` is repeated by
  wkhtmltopdf; avoid flex/grid for the main document flow.
- Use inline styles sparingly and only for print-safe properties (color,
  border, padding). Prefer Bootstrap classes already shipped by Odoo.
- Use a stable `report_name` (`<addon>.<template_id>`) and a readable
  `print_report_name` (`'Facture-%s' % object.name`).
- Bind the report to the model so it appears under **Print** on the form.

## Multi-company and currency

- Read `doc.company_id` for company-specific text.
- Use `doc.currency_id` in the monetary widget.
- If the record has no currency, fall back to `doc.company_id.currency_id`.
- Do not hardcode a currency symbol or a tax rate in the template.

## Test checklist

- [ ] `docker compose run --rm odoo odoo -d fleetiq -u <addon> --stop-after-init`
- [ ] Render one record to PDF without error.
- [ ] Check header/footer, page margins, totals, and currency.
- [ ] Check a record with a long client name and a long mission description.
- [ ] Check a draft record and a validated record.
- [ ] Check a second page if the line table is long.
- [ ] Confirm the report appears in the **Print** menu.

If `wkhtmltopdf` is unavailable, verify the HTML rendering first, then fix the
PDF dependency rather than rewriting the template.
