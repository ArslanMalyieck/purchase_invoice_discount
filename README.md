# Purchase Invoice Discount Without Tax Impact

A Frappe/ERPNext app that applies a **post-tax commercial discount** to a Purchase Invoice using one generated native `Purchase Taxes and Charges` row. It does not change item net rates/amounts, VAT rows, stock valuation or native GL/Payment Ledger posting.

The discount reduces the supplier payable and is credited to a dedicated, finance-approved Discount Account. It is designed for ERPNext v14, v15 and v16, with executed verification currently recorded on ERPNext v16 only (see `docs/compatibility.md`).

## Business result

```text
Net Total                     10,000.00
VAT 15%                        1,500.00
Grand Total before discount   11,500.00
Special Discount (Actual, Deduct, Total) 1,000.00
Final Grand Total / Payable   10,500.00
```

The generated row is:

```text
charge_type          = Actual
category             = Total
add_deduct_tax       = Deduct
included_in_print_rate = 0
account_head         = dedicated approved Discount Account
tax_amount           = positive for an invoice; negative for a full linked return
marker field         = custom_is_purchase_invoice_discount = 1
```

`total_taxes_and_charges` shows `500.00` here because native ERPNext computes `Grand Total - Net Total`. That aggregate is **not the VAT amount**; VAT reporting must use the individual tax row / VAT GL account. Finance must approve the VAT and supplier-documentation treatment for the jurisdiction.

## Installation

```bash
cd /path/to/bench
bench get-app https://github.com/ArslanMalyieck/purchase_invoice_discount.git
# switch to the approved review commit/branch, then:
bench --site <site> install-app purchase_invoice_discount
bench --site <site> migrate
bench build --app purchase_invoice_discount
bench --site <site> clear-cache
```

New schema in this review adds `Account.custom_allow_purchase_invoice_discount` (label: **Allow Post-Tax Purchase Discount**, default `0`). After migration, Finance must enable this flag on each dedicated income/expense Discount Account before posting a discount. Existing custom fields are preserved; conflicting field types/options abort migration with an actionable message instead of overwriting customer customizations.

### Configuration

1. Create or select a dedicated leaf ledger account in the invoice company, normally an **Income** account such as "Discount Received" (an Expense ledger is also accepted).
2. The account must be enabled and its currency must match the company currency. Payable, Receivable, Tax, Stock, Bank/Cash, Fixed Asset and valuation/COGS accounts are rejected.
3. Enable **Allow Post-Tax Purchase Discount** on that Account (Finance approval).
4. On a Purchase Invoice, check **Discount Without Tax Impact**, choose `Amount` or `Percentage`, enter the value and select the approved Discount Account.
5. The account cannot be used by another tax row, an item expense account or the Supplier Payable account on the same invoice.

The feature is server-authoritative. UI preview is only an estimate at the currency precision; saved server values are authoritative.

## Calculation and accounting

- Fixed Amount is in transaction currency.
- Percentage is calculated against the fresh post-tax, pre-app-discount Grand Total; if a supported native Additional Discount on **Net Total** exists, that baseline already reflects it.
- Inputs must be finite; percentage is 0-100; amount is non-negative and cannot exceed the absolute baseline. A 100% discount produces zero payable through native posting (no balancing hacks).
- The discount row is appended last and uses transaction/base currency conversion natively.
- Native Additional Discount on **Grand Total** or a non-trade/cash discount is explicitly rejected when this feature is active because v16 redistributes Actual rows into item net amounts and can alter VAT.
- Native Additional Discount on **Net Total** (fixed or percentage) is supported and compared against a no-app control in tests.
- Ordinary invoices with no feature intent and no generated row are left untouched; legacy draft marker rows and app-owned computed values are cleaned only as needed.

Invoice GL (same-currency unpaid service example):

| Account | Debit | Credit |
|---|---:|---:|
| Purchase expense | 10,000 | — |
| Input VAT | 1,500 | — |
| Discount received (approved) | — | 1,000 |
| Supplier payable | — | 10,500 |

Stock valuation remains `10,000`; the discount row has `category=Total`. Cost center and applicable accounting dimensions from the document/source are preserved on the generated row. Manual tax row injection is rejected: an existing non-discount row cannot be marked as generated, and only app-owned generated rows are removed/rebuilt.

### Lifecycle and protection

Hooks run at `before_validate`, `validate`, `before_submit`, `before_update_after_submit` and `on_update_after_submit`. Applying before native validation ensures native validation sees the final payable, payment schedule, advances and write-off. Ordinary no-discount invoices are no-op. Submitted discount fields, generated row values and financial dimensions are protected before native reposting; legitimate non-financial updates (for example print heading) remain allowed. Payment schedules and advances use native methods and rounded totals.

## Debit Note / Purchase Return workflow

ERPNext uses **Purchase Invoice** with `is_return=1` linked by `return_against` (UI: **Create → Debit Note**).

1. Submit the original discounted Purchase Invoice.
2. Use **Create → Debit Note** / native `make_debit_note` or `make_return_doc` without manually editing the generated discount fields.
3. On insert/submit, the app locks the submitted source invoice, validates it is a non-return same-company/supplier/currency/payable invoice with consistent posted discount, and uses the **source's posted discount amount, account and dimensions**. Any copied or tampered return-side custom values/marker rows are ignored/overwritten from the source.
4. **Full linked return only**: the return must cover every original item row and quantity using the pinned ERPNext line mapping (`purchase_invoice_item`, with an unambiguous fallback for older branches). Partial returns against a discounted source fail closed with a Finance-review message. Normal returns against non-discounted invoices remain native.
5. For an unpaid source, set **Update Outstanding for Self** (`update_outstanding_for_self`) to unchecked (`0`) for direct application: the original invoice outstanding decreases to zero and canceling the return restores it. With it checked (`1`), the return is a separate supplier credit; verify it through native **Payment Reconciliation** (covered by a v16 test).
6. A second submitted return against the same source is rejected; the source row lock plus locked sibling check prevent duplicate full reversals (including concurrent submits in one transaction). Standalone returns cannot inject discount values; returns against a source with no posted discount do not invent a reversal.
7. For an already paid original, native handling is preserved; the source does not get an invented negative amount due.

The return document reverses the posted discount row with a negative `tax_amount`; full return Grand Total `-10,500.00`, VAT row `-1,500.00`, discount account debit `1,000.00`, supplier debit `10,500.00`.

## Compatibility summary

| Target | Status | Evidence |
|---|---|---|
| ERPNext v16 | **PASS** | Executed on disposable `pid-v16.localhost` in `/home/frappe/frappe-acm-v16`; Frappe `16.66.0` (`e3c5247`), ERPNext `16.63.0` (`316a03a`), Python `3.14.0`, MariaDB `10.11.14` |
| ERPNext v15 | **NOT RUN** | No disposable v15 Bench executed in this review |
| ERPNext v14 | **NOT RUN** | No disposable v14 Bench executed in this review |

See `docs/compatibility.md` for exact matrix, limitations, unrun checks, rollout/rollback and review branch details.

## Tests

```bash
# Disposable site only; see scripts/run-pid-matrix.sh
PID_DISPOSABLE_SITE=pid-v16.localhost \
  bash /absolute/path/to/bench/apps/purchase_invoice_discount/scripts/run-pid-matrix.sh \
  16 /absolute/path/to/bench
```

Latest v16 execution:

```text
Integration tests: 37 passed
Pure calculation tests: 8 passed
Total: 45 passed, 0 failed, 0 skipped
```

The deterministic fixture module creates two dedicated test companies/currencies, chart of accounts, approved/unapproved discount accounts, VAT, payable, expense and bank accounts, fiscal year, cost centers, warehouse, items, supplier, payment terms and currency exchange rates. No live company names are used and missing mandatory fixtures fail tests instead of skipping.

## Known limitations and caveats

- Only Purchase Invoice; one generated discount row per invoice.
- Partial returns against discounted invoices are blocked until Finance approves an allocation method.
- Native Additional Discount on Grand Total / non-trade cash discount cannot be combined with an active app discount.
- The app does not change ERPNext/Frappe core or posted ledger rows, does not use SQL writes/JEs/monkey patches, and does not post accounting outside native GL/PLE/SLE/SLE-repost/cancel paths.
- VAT reporting must use individual tax rows or VAT GL, not `total_taxes_and_charges`. Finance approval of supplier documentation and reporting is required.
- Existing historical rows with a legacy marker/description are not rewritten. The install/migrate upgrade checks field conflicts and preserves existing field layout/values; legacy rows are not renamed by description.
- `before_update_after_submit` protection only blocks changes to discount fields, generated rows and their dimensions; it does not override native protection for other fields.
- Manual Desk/browser/print and AP report UI checks are human checks and are recorded separately in `docs/compatibility.md`; the automated suite verifies GL/PLE/outstanding/report inputs and native reconciliation.
- No production deployment or production data was touched by this review.

## Rollout and rollback

1. Take an application-consistent DB/files backup and verify restore on a staging site.
2. Deploy the approved review commit; run `bench migrate` (verify migration twice on a disposable copy) and `bench build --app purchase_invoice_discount`.
3. Finance enables **Allow Post-Tax Purchase Discount** only on dedicated approved accounts.
4. Test a fixed invoice, percentage invoice, full Debit Note, direct-application and separate-credit modes before go-live; verify VAT reports from VAT account/rows.
5. **Rollback:** stop writes, restore the verified backup or revert app commit and migrate; do not simply uninstall if historical submitted invoices contain generated discount rows and marker metadata is needed for returns/audit. Restore after new postings requires Finance-approved reconciliation.
