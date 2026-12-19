# Purchase Invoice Discount - Compatibility and Verification

## Review scope

This review was performed in a new branch `review/pid-hardening` based on public `main` commit `9c64120` (`Implement post-tax purchase invoice discount with tests and documentation`).

Executed verification was available only on one disposable ERPNext v16 site. No live/production site and no production data were used. v14 and v15 were not run in this review; they are marked **NOT RUN** below. The implementation avoids core overrides, monkey patches, direct SQL writes to posted documents/ledgers, manual Journal Entries and version-specific imports where possible, but v14/v15 still require execution on matched disposable Benches before production use.

## Executed v16 environment

| Component | Exact version / commit |
|---|---|
| Site | `pid-v16.localhost` (disposable fresh site) |
| Bench | `/home/frappe/frappe-acm-v16` |
| Frappe | `16.66.0`, branch `version-16`, commit `e3c5247fffaa20697c84d6acbda7e3d493c01d21` |
| ERPNext | `16.63.0`, branch `version-16`, commit `316a03a7b660b672b40f23c75c920128a924669e` |
| Python | `3.14.0` |
| MariaDB | `10.11.14-MariaDB` |
| App | `purchase_invoice_discount` `0.1.0`, branch `review/pid-hardening`, tested code commit `17360e107ab115f00bb8084cfb09d7bafccb8f3f` |

The v16 site was created fresh, ERPNext installed, the app installed with `--site pid-v16.localhost`, and `allow_tests` enabled. The existing restored ACM site on the same server was not used for these tests.

## Test results - ERPNext v16

| Suite | Result |
|---|---|
| `bench --site pid-v16.localhost run-tests --app purchase_invoice_discount` | **PASS** - 38 integration tests, 0 failures, 0 errors, 0 skips; `Ran 38 tests ... OK` |
| `python -m unittest -v purchase_invoice_discount.tests.test_calculations` | **PASS** - 8 pure calculation tests, 0 failures, 0 skips; `Ran 8 tests ... OK` |
| Runner `scripts/run-pid-matrix.sh 16 <bench>` | See final runner log / `pid-test-logs`; executed after code commit |

Notes:
- Frappe prints `V17FrappeDeprecationWarning` for `frappe.cache()` from the framework test path; it is not an app failure.
- Tests use deterministic fixtures in `purchase_invoice_discount/tests/fixtures.py`: two test companies/currencies (`PID Test Company A` / AED, `PID Test Company B` / SAR), charts of accounts, dedicated approved/unapproved discount accounts, VAT/payable/expense/bank accounts, fiscal year, cost centers, warehouse, service/stock items, supplier, payment terms, print heading and currency exchange. Missing mandatory fixtures raise errors; tests do not call `skipTest`.

### Acceptance matrix status

| Area | Case | v16 status | Evidence / caveat |
|---|---|---|---|
| No-op / lifecycle | Ordinary invoice unchanged vs native path | PASS | `test_normal_invoice_without_discount_is_unchanged`, including unset custom type |
| No-op / lifecycle | Save twice / no duplicate markers | PASS | `test_repeated_save_has_one_generated_row` |
| No-op / lifecycle | Edit draft rate and VAT recalculates | PASS | `test_editing_draft_rate_and_vat_recalculates` |
| No-op / lifecycle | Disable after save restores native total | PASS | `test_disabling_checkbox_restores_standard_total` |
| No-op / lifecycle | Tax template reload | PASS | `test_tax_template_reload_preserves_generated_row` with native template auto-load setting enabled temporarily |
| No-op / lifecycle | Chained taxes and `row_id` preserved | PASS | `test_chaining_taxes_and_row_id_are_preserved` |
| No-op / lifecycle | Amend after cancel | PASS | `test_cancel_and_amend_invoice` |
| No-op / lifecycle | Migrate twice | PASS (executed in runner/migration check) | Recorded in runner/compatibility log; idempotent custom-field migration |
| No-op / lifecycle | Submitted marker values/dimensions protected | PASS | `test_submitted_discount_and_dimensions_are_protected_but_nonfinancial_edit_allowed` |
| No-op / lifecycle | Legitimate non-financial edit after submit | PASS | Same test updates `select_print_heading` |
| No-op / lifecycle | Marker injection on existing non-app row rejected | PASS | `test_manual_non_app_tax_row_cannot_be_marked`; app-owned duplicate shape removal also tested |
| VAT / stock | VAT row, VAT GL and item-wise tax detail unchanged | PASS | Fixed invoice test plus basis snapshot verification in app |
| VAT / stock | Inclusive VAT unchanged | PASS | `test_inclusive_vat_is_unchanged` |
| VAT / stock | Multiple taxes, Actual rows and existing deductions | PASS | `test_multiple_actual_and_deduction_rows_are_preserved` |
| VAT / stock | Stock valuation unchanged | PASS | `test_stock_valuation_is_not_reduced` |
| VAT / stock | Stock return flow | NOT RUN | No stock-return test in this review; native return machinery is used |
| VAT / stock | Linked Purchase Order / Purchase Receipt | PASS | `test_purchase_order_and_receipt_links` |
| VAT / stock | Native Additional Discount, Net Total fixed/percentage vs control | PASS | `test_additional_discount_net_total_coexists_and_grand_total_is_rejected` |
| VAT / stock | Native Additional Discount Grand Total / non-trade | PASS (explicit rejection) | Active app discount rejects these combinations |
| Money | Currency precision 0 and 3 | PASS (pure arithmetic) | `test_zero_precision_and_three_decimal_precision` |
| Money | Currency precision 2 integration | PASS | Fixed/percentage/foreign/rounding tests |
| Money | Discount smaller than minimum currency unit | PASS | Rounds to zero, no generated row |
| Money | Invalid/negative/excess/100% and zero payable | PASS | `test_validation_rejects_bad_values_and_accounts`, `test_full_discount_zero_payable`, pure tests |
| Money | Exchange rate and base/account currency GL | PASS | `test_foreign_currency_base_values` |
| Money | Native rounding | PASS | `test_write_off_and_currency_rounding` |
| Money | Foreign-currency base rounding difference (native base grand total vs summed rounded components) | PASS | `test_foreign_currency_base_grand_total_rounding_difference` (USD 84,739.95 at 3.7742, discount 9,229.12; base 332,966.79) |
| Money | Cost center and dimensions | PASS (cost center, protected submitted cost center) | Custom mandatory Accounting Dimension fields were not separately tested |
| Money | Cross-company, invalid, disabled, unapproved, colliding, incompatible-currency accounts | PASS | `test_validation_rejects_bad_values_and_accounts` |
| Outstanding | Supplier GL, party, against voucher, active PLE | PASS | Fixed invoice test; v16 PLE uses `against_voucher_no` |
| Outstanding | Accounts Payable report / report UI | NOT RUN | Automated suite did not invoke Accounts Payable report UI |
| Outstanding | Payment Entry partial + settlement + cancel | PASS | `test_partial_payment_entry_and_cancel` |
| Outstanding | Payment terms 50/50 + advance | PASS | `test_advance_and_payment_terms` |
| Outstanding | Write-off | PASS | `test_write_off_and_currency_rounding` |
| Outstanding | Cash purchase (`is_paid`) | NOT RUN | No dedicated cash test |
| Outstanding | Withholding tax | NOT RUN | No withholding fixture/test |
| Outstanding | Cancellation per-account/per-party GL effect | PASS | `test_cancel_and_amend_invoice` and return cancel test |
| Returns | Full linked fixed amount, automatic reversal | PASS | `test_full_linked_return_reverses_discount_and_cancel_restores` |
| Returns | Full linked percentage amount | PASS | `test_full_linked_return_ignores_tampered_return_custom_values` |
| Returns | Unmodified built-in mapper | PASS | `make_return_doc` used without editing generated fields |
| Returns | Tampered/missing custom fields on return ignored | PASS | `test_full_linked_return_ignores_tampered_return_custom_values`, `test_return_with_missing_custom_fields_still_uses_source` |
| Returns | Multiple item lines with repeated item code | PASS | `test_return_multiple_lines_with_duplicate_item_code` (temporarily enables `Buying Settings.allow_multiple_items` as native v16 requires) |
| Returns | Partial return against discounted source rejected | PASS | `test_partial_return_against_discounted_invoice_is_rejected`; no submitted return/outstanding side effects |
| Returns | Duplicate/concurrent full reversal protection (sequential draft then submit) | PASS | `test_duplicate_or_concurrent_full_returns_are_rejected`; lock uses `SELECT ... FOR UPDATE` on source and submitted siblings |
| Returns | Parallel-thread stress submit | NOT RUN | Lock logic is present; no separate two-connection thread stress test was executed |
| Returns | Direct application (`update_outstanding_for_self=0`) | PASS | Source outstanding `10500 -> 0`; cancel restores `10500` |
| Returns | Separate credit mode + native Payment Reconciliation | PASS | `test_separate_credit_return_mode_and_native_reconciliation` |
| Returns | Paid original invoice return | PASS | `test_paid_original_return_does_not_create_negative_due_on_source` |
| Returns | Ordinary non-discounted partial return remains native | PASS | `test_non_discounted_partial_return_remains_native` |
| Returns | Standalone return with injected discount rejected | PASS | `test_standalone_return_cannot_use_discount` |
| Returns | Standalone ordinary return without app fields | NOT RUN | No dedicated standalone no-discount test |
| Returns | Source dimensions preserved after company default cost center change | PASS | `test_return_preserves_source_dimensions_after_company_default_change` |
| Returns | Cancel return restores outstanding and reverses GL | PASS | Full return test |
| Returns | Amend canceled return | NOT RUN | Invoice amendment is tested; return amendment is not separately tested |
| Manual | Desk UI click-through, print preview/print, AP report, VAT report/export | NOT RUN | Human/manual checks not performed by the automated runner |

No production patch or deployment was performed.

## ERPNext v15 and v14

Both targets are **NOT RUN**: no disposable v15 or v14 Bench was available in this review. Do not treat static similarity as a pass.

Implementation notes relevant to those targets:
- Uses native `Purchase Taxes and Charges` Actual/Total/Deduct rows and native GL/return/reconciliation paths.
- No ERPNext/Frappe core file edits or monkey patches.
- Test import has the existing v15 fallback (`frappe.tests.utils.FrappeTestCase`).
- Test helpers adapt to `Payment Ledger Entry` field names (`against_voucher_no` on v16 vs `against_voucher` on older schemas) and `purchase_invoice_item` mapping with an unambiguous item-code fallback.
- Before release on each major, run `scripts/run-pid-matrix.sh` on a separate disposable Bench/site named `pid-v14.localhost` or `pid-v15.localhost` and resolve any exact patch differences; record results here.

## Known implementation boundaries

- Partial returns against a discounted invoice are rejected.
- Native Additional Discount on Grand Total or non-trade/cash discount is rejected when the app discount is active.
- One special discount row per invoice.
- Account approval flag must be enabled by Finance; existing accounts default to off after migration.
- VAT reporting must use tax rows or VAT GL, not `total_taxes_and_charges`.
- No direct database writes to posted invoices/ledgers, no manual Journal Entries, no rebuilding manual payment schedules destructively; schedules use native `set_payment_schedule()`.
- Existing historical marker rows are not rewritten by description; migration preserves existing custom field metadata/layout and fails on conflicting field type/options.
- Do not uninstall blindly where historical submitted invoices contain generated rows; restore/revert needs a verified backup and Finance-approved reconciliation.

## Rollout / rollback checklist

1. Take a verified database/files backup; test restore.
2. Deploy the approved commit, run `bench migrate` twice on a disposable copy, `bench build --app purchase_invoice_discount`, clear cache.
3. Configure and approve only dedicated Discount Accounts; verify account currency/company/type.
4. Run the matrix on each target major with matched versions of Frappe/ERPNext.
5. Have Finance approve supplier documentation and VAT reporting configuration.
6. Rollback via verified backup restore or commit revert + migrate; do not restore over new postings without an approved recovery/reconciliation plan.
