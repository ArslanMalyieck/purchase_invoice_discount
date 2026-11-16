# Purchase Invoice Discount Without Tax Impact

A custom Frappe/ERPNext application that adds a **post-tax commercial discount** to Purchase Invoice without changing:

- item net rate
- item net amount
- individual VAT/tax rows
- stock valuation

The discount reduces the supplier payable and is posted to a finance-selected Discount Account.

Tested on this bench:

- Frappe `16.27.1`
- ERPNext `16.28.0`
- Python `3.14.6`
- MariaDB `10.11.14`
- Site: `localhost` (`erpnext.localhost`)
- Company: `BOT Solutions`
- Currency: `SAR`

## Contents

- [Business Result](#business-result)
- [Installation](#installation)
- [Configuration in the UI](#configuration-in-the-ui)
- [Calculation Rules](#calculation-rules)
- [Accounting and GL](#accounting-and-gl)
- [Architecture](#architecture)
- [Automated Tests](#automated-tests)
- [Saudi VAT / ZATCA Notes](#saudi-vat--zatca-notes)
- [v15 / v16 Compatibility](#v15--v16-compatibility)
- [Deployment and Rollback](#deployment-and-rollback)
- [Known Limitations](#known-limitations)

## Business Result

Example:

```text
Net Total                     10,000.00
VAT 15%                        1,500.00
Grand Total before discount   11,500.00
Special Discount               1,000.00
Final Grand Total             10,500.00
Outstanding Payable           10,500.00
```

The VAT row remains `1,500.00`. The item net rate remains `10,000.00`.

## Installation

The app source is in this bench at:

```text
/home/arslan/frappe-bench/apps/purchase_invoice_discount
```

For a new bench/site:

```bash
cd /home/arslan/frappe-bench
bench get-app /path/to/purchase_invoice_discount
bench --site your.site install-app purchase_invoice_discount
bench --site your.site migrate
bench build --app purchase_invoice_discount
bench --site your.site clear-cache
```

On this site it is already installed:

```text
purchase_invoice_discount 0.1.0
```

Before deployment, take a backup:

```bash
bench --site your.site backup
```

This implementation was deployed to `localhost` after taking:

```text
sites/localhost/private/backups/20261116_102633-localhost-database.sql.gz
```

## Configuration in the UI

Open a Purchase Invoice and find the field near Additional Discount:

**Discount Without Tax Impact** (`custom_discount_without_tax_impact`)

When checked, these fields appear:

- Discount Type: `Amount` or `Percentage`
- Discount Percentage
- Discount Amount
- Special Discount Amount (read-only, calculated)
- Discount Account (required if discount > 0)
- Final Payable (read-only)

The app writes one hidden generated row into **Purchase Taxes and Charges**:

```text
Charge Type       : Actual
Category          : Total
Add/Deduct Tax    : Deduct
Account Head      : selected Discount Account
Description       : Purchase Invoice Special Discount
Amount            : calculated discount
Marker field      : custom_is_purchase_invoice_discount = 1
```

The marker field is the reliable identity of the generated row. Description matching is not used.

The discount controls do not affect a normal invoice until the checkbox is enabled.

## Calculation Rules

### Fixed Amount

```text
Discount = entered amount
Final Grand Total = pre-discount post-tax Grand Total - discount
```

### Percentage

```text
Discount = pre-discount post-tax Grand Total × percentage / 100
Final Grand Total = pre-discount post-tax Grand Total - discount
```

The percentage is calculated against the **pre-discount post-tax Grand Total**, not Net Total. For an invoice with standard Additional Discount, the special discount is applied after the standard discount and after all tax rows.

Rules enforced server-side:

- Discount Type must be Amount or Percentage.
- Discount cannot be negative.
- Percentage cannot exceed 100%.
- Discount cannot exceed the pre-discount Grand Total.
- Discount Account must exist, be a non-group account, be enabled, and belong to the invoice Company.
- Exactly one generated marker row is allowed.
- No other tax row may be added, removed, duplicated or changed in value.
- If the checkbox is disabled, the generated row is removed and standard ERPNext totals are restored.
- A submitted invoice's generated row and special-discount values cannot be changed.

Supporting cases implemented and tested:

- returns / Debit Note
- cancellation
- amendment
- repeated save
- item rate changes
- tax rate changes
- discount account changes
- multiple tax rows
- inclusive VAT
- Actual tax rows
- existing deduction rows
- foreign currency
- stock and non-stock items
- Purchase Invoice from Purchase Order
- Purchase Invoice from Purchase Receipt
- advances
- payment terms
- multi-company
- rounding

## Accounting and GL

For the example above, ERPNext posts:

| Account | Debit | Credit |
|---|---:|---:|
| Purchase / Expense / Stock | 10,000.00 | |
| VAT Input Account | 1,500.00 | |
| Discount Received Account | | 1,000.00 |
| Supplier Payable | | 10,500.00 |

The total is balanced: `Debit 11,500.00 = Credit 11,500.00`.

**Important correction to the illustrative table in the requirement:** For a Purchase Invoice, ERPNext posts an `Add` tax row (including input VAT) as a **debit** to the tax account, not a credit. The installed v16 source does this in `PurchaseInvoice.make_tax_gl_entries()`:

```python
dr_or_cr = "debit" if tax.add_deduct_tax == "Add" else "credit"
```

A `Deduct` row is therefore a **credit** to the Discount Account. This is the correct ERPNext behavior and the app preserves it.

The generated discount row has `category = Total`, not `Valuation`, so it does **not** change stock valuation. A stock Purchase Invoice test confirmed:

- Stock value difference remains `10,000`
- Discount Account credit is `1,000`
- Supplier payable is `10,500`

### `total_taxes_and_charges` behavior

Native ERPNext recalculates:

```text
total_taxes_and_charges = Grand Total - Net Total = 500
taxes_and_charges_added = 1,500
taxes_and_charges_deducted = 1,000
```

The individual VAT row remains `1,500`. Any downstream report that interprets `total_taxes_and_charges` as the VAT amount should be reviewed and should instead use the tax rows or the VAT account GL. This is a native consequence of using an actual deduction row and is documented rather than hidden.

## Architecture

```text
purchase_invoice_discount/
├── LICENSE
├── README.md
├── pyproject.toml
└── purchase_invoice_discount/
    ├── __init__.py
    ├── hooks.py
    ├── install.py
    ├── modules.txt
    ├── patches.txt
    ├── public/
    │   └── js/
    │       └── purchase_invoice.js
    ├── purchase_invoice/
    │   ├── __init__.py
    │   ├── calculations.py
    │   ├── events.py
    │   └── validations.py
    ├── patches/
    │   ├── __init__.py
    │   └── v1/
    │       ├── __init__.py
    │       └── create_custom_fields.py
    └── tests/
        ├── __init__.py
        ├── test_calculations.py
        └── test_purchase_invoice_discount.py
```

Key implementation points:

- `hooks.py`: `doc_events` for `validate`, `before_submit`, `on_update_after_submit`; `doctype_js`; install/migrate hooks.
- `install.py`: idempotent Custom Field creation and marker copy protection.
- `calculations.py`: pure Decimal arithmetic.
- `validations.py`: account validation, marker uniqueness, tax snapshot/invariance.
- `events.py`: server-authoritative synchronization and payment schedule refresh.
- `public/js/purchase_invoice.js`: visibility, dependencies and preview only; never the accounting authority.

No ERPNext or Frappe core file is modified. No core method is monkey-patched.

## Automated Tests

Run:

```bash
cd /home/arslan/frappe-bench
bench --site localhost run-tests --app purchase_invoice_discount
```

Latest result:

```text
23 integration tests: OK
5 pure calculation tests: OK
Total: 28 tests
```

The integration suite creates and submits synthetic documents inside `IntegrationTestCase` transactions and rolls them back. It does not leave permanent test invoices, suppliers, accounts or stock entries.

Test coverage includes:

- no discount / standard behavior
- fixed amount and percentage
- VAT unchanged
- GL balance, supplier payable, discount account
- inclusive VAT
- multiple taxes
- Actual tax rows and existing deductions
- foreign currency and base conversion
- stock valuation and GL
- Purchase Order and Purchase Receipt links
- advances
- payment terms
- returns, cancellation, amendment
- repeated save and duplicate marker removal
- checkbox disable
- submitted-document protection
- multi-company
- currency rounding

## Saudi VAT / ZATCA Notes

- The app is Purchase Invoice only.
- The individual VAT row is unchanged.
- The VAT account GL debit is unchanged.
- The discount is a commercial deduction, not a VAT adjustment.
- KSA Compliance/ZATCA in this bench hooks Sales Invoice/POS Invoice, not Purchase Invoice. No ZATCA XML output is changed by this app.
- Purchase Invoice print output shows Net Total, the VAT row, the discount row and the reduced Grand Total. Standard print formats use the native tax table, so the discount row and unchanged VAT row are visible.
- Finance must confirm the VAT reporting treatment for any commercial discount in the jurisdiction. Matching account and amount does not itself establish tax legality.
- If a report sums only `total_taxes_and_charges`, it will show `500` (VAT 1,500 minus discount 1,000). Use tax-row or GL-based VAT reports. This is a known native ERPNext limitation of deduction rows, not a VAT change.

## v15 / v16 Compatibility

Runtime verified on ERPNext `16.28.0`.

Static source comparison against upstream ERPNext `version-15` confirmed the same relevant behavior:

- `calculate_taxes()` keeps `tax_amount` for `Actual` rows and applies `add_deduct_tax == "Deduct"` with a negative multiplier.
- `get_tax_amount_if_for_valuation_or_deduction()` treats `Total` deduction rows as non-valuation.
- `PurchaseInvoice.make_tax_gl_entries()` uses:
  ```python
  dr_or_cr = "debit" if tax.add_deduct_tax == "Add" else "credit"
  ```
  in both v15 and v16.
- The app does not override core controllers or use v16-only calculation APIs.
- Test imports fall back to `frappe.tests.utils.FrappeTestCase` on v15.

Not yet executed on a live v15 site in this bench. Before production on v15, run the same test suite on a v15 staging site. The app intentionally uses only stable document hooks and native tax-row behavior.

## Deployment and Rollback

### Install/update

```bash
bench --site your.site backup
bench --site your.site install-app purchase_invoice_discount
bench --site your.site migrate
bench build --app purchase_invoice_discount
bench --site your.site clear-cache
```

### Uninstall

```bash
bench --site your.site backup
bench --site your.site uninstall-app purchase_invoice_discount
bench --site your.site migrate
```

Uninstalling removes the Custom Fields, but does not delete or rewrite already submitted Purchase Invoices, GL Entries or tax rows. Submitted invoices keep their tax table values. Finance must review existing documents and reports before uninstalling.

### Restore

```bash
bench --site your.site restore /path/to/database.sql.gz
```

Stop users and take an application-consistent backup before production restore.

## Known Limitations

- The feature is Purchase Invoice only.
- The generated discount row is a native ERPNext tax deduction row. It affects `total_taxes_and_charges`, as documented above.
- The special discount is applied after standard ERPNext Additional Discount and after all taxes.
- Stock valuation is intentionally unchanged. If finance wants the discount capitalized into stock value, this app does not do that.
- Only one special discount per invoice is supported.
- Partial allocation of a single special discount across documents is not supported.
- The discount account is user-selected; the app does not guess a default.
- Multi-currency is supported through native ERPNext conversion, but the discount currency is the invoice transaction currency.
- Direct database updates are outside application control. Use standard permissions and audit controls.
- Custom field creation preserves existing site layout; if a site already has a field with the same fieldname, the app does not overwrite it.
- The app does not create payment entries, submit invoices, post journal entries or change POS settings.

## Verification Snapshot

Acceptance example from the integration test:

```text
Input:
  Item rate / Net Total       10,000.00
  VAT 15%                      1,500.00
  Grand Total before discount 11,500.00
  Special Discount             1,000.00

Output:
  Net Total                   10,000.00
  VAT row                      1,500.00
  Special Discount row         1,000.00
  Grand Total / Payable       10,500.00
  GL Debit total              11,500.00
  GL Credit total             11,500.00
```

No permanent test financial records were created on `localhost`.
