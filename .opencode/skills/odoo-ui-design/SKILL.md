---
name: Odoo UI Design
description: Improve Odoo 17 backend screens (menus, forms, lists, kanban, dashboards, SCSS assets) while respecting Odoo's design language and upgrade safety.
---

# Odoo UI Design

Use this skill for any visual/UX change inside an Odoo 17 addon: dashboard,
form, list, kanban, menu, badge, status bar, or custom SCSS.

## First: understand Odoo's design language

- Odoo backend uses Bootstrap 4, its own `o_*` classes, and CSS variables such
  as `--o-brand-primary`, `--o-cta-color`, `--o-surface-*`, `--o-border-*`.
- Prefer native widgets (`badge`, `statusbar`, `monetary`, `many2one`,
  `progressbar`, `activity`, `kanban`) over custom HTML.
- Do not override global Bootstrap or Odoo selectors. Scope custom CSS under a
  unique class, for example `.o_fleetiq_dashboard`.
- Keep the user's existing theme. If you introduce an accent, derive it from
  the brand color instead of hardcoding a second unrelated palette.

## Assets and SCSS

1. Put styles in `static/src/scss/<name>.scss`.
2. Register them in the addon manifest:

```python
"assets": {
    "web.assets_backend": [
        "my_addon/static/src/scss/my_addon.scss",
    ],
},
```

3. Use CSS variables for theme compatibility and `rem` for spacing.
4. Keep selectors shallow and scoped. Avoid `!important`.
5. Test with the default Odoo theme and with a dark/alternate theme if one is
   installed.

## Dashboard patterns

- Use a compact **KPI card** with a label, a large value, and a short delta or
  context line. Add an icon only if it aids scanning.
- Group KPIs by decision area (Fleet, Missions, Stock, Billing, Sync).
- Use one accent for the primary KPI and neutral surfaces for the rest.
- Provide a visible **Refresh** action when figures are live or computed.
- Show a short explanatory line when data comes from another system
  (for example MongoDB) so users understand freshness and scope.
- Prefer Odoo's `graph`/`pivot` views for explorable data; use custom HTML
  only for a curated overview.

## Forms and lists

- In forms, keep the title block (`oe_title`) for the record identity, then
  group related fields. Use notebooks for secondary detail.
- Put the primary action in the header; secondary actions in a menu.
- In lists, use `decoration-*` at tree level, not per field. Use
  `sum`/`avg` on numeric columns. Mark technical fields `optional="hide"`.
- Use `widget="badge"` for states and keep label wording short.
- Make empty states useful through `help` text or a placeholder.

## Menus

- Give the app a clear root menu and a short, stable sequence.
- A single root menu with a dashboard and data sections is easier to discover
  than several unrelated roots.
- Keep action names in the user's language; keep technical model names in
  English.
- If you add an app icon, use a simple SVG/PNG that reads at 32 px.

## Safety checklist

- [ ] No global CSS override.
- [ ] No inline `style` unless strictly necessary for print.
- [ ] Fields used in views exist in the model and are in the manifest data.
- [ ] Views upgraded with `-u <addon>` and tested in the browser.
- [ ] Long labels, empty values, and narrow screens checked.
- [ ] No color-only meaning; states also have labels.
- [ ] Existing views from other addons are extended with `inherit_id` and
      `xpath`, not replaced.

## Verification commands

```bash
python -m py_compile odoo/addons/<addon>/models/*.py
python -c "import xml.etree.ElementTree as ET; ET.parse('odoo/addons/<addon>/views/views.xml')"
docker compose run --rm odoo odoo -d fleetiq -u <addon> --stop-after-init
docker compose restart odoo
```
