import unittest

import frappe
from frappe.utils import add_days, flt, today

try:
	from frappe.tests import IntegrationTestCase
except ImportError:  # Frappe v15
	from frappe.tests.utils import FrappeTestCase as IntegrationTestCase

from purchase_invoice_discount.tests.fixtures import (
	COMPANY,
	PAYMENT_TEMPLATE,
	SECOND_COMPANY,
	SERVICE_ITEM,
	STOCK_ITEM,
	SUPPLIER,
	ensure_fixtures,
	get_accounts,
)


class PurchaseInvoiceDiscountTests(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.fixtures = ensure_fixtures()
		frappe.db.commit()

	def accounts(self, company=COMPANY):
		return get_accounts(company)

	def make_invoice(
		self,
		*,
		company=COMPANY,
		rate=10000,
		qty=1,
		discount=True,
		discount_type="Amount",
		discount_amount=1000,
		discount_percentage=0,
		discount_account="__default__",
		vat_rate=15,
		taxes=None,
		items=None,
		update_stock=0,
		item_code=None,
		currency=None,
		conversion_rate=1,
		disable_rounded_total=1,
		**kwargs,
	):
		acc = self.accounts(company)
		currency = currency or acc.currency
		item_code = item_code or SERVICE_ITEM
		tax_rows = taxes
		if tax_rows is None:
			tax_rows = [
				{
					"charge_type": "On Net Total",
					"category": "Total",
					"add_deduct_tax": "Add",
					"account_head": acc.vat,
					"description": "VAT 15%",
					"rate": vat_rate,
					"cost_center": acc.cost_center,
				}
			]
		item_rows = items or [
			{
				"item_code": item_code,
				"qty": qty,
				"rate": rate,
				"expense_account": acc.expense,
				"cost_center": acc.cost_center,
				"warehouse": acc.warehouse if update_stock else None,
			}
		]
		if discount_account == "__default__":
			discount_account = acc.discount

		doc = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"company": company,
				"supplier": SUPPLIER,
				"posting_date": today(),
				"bill_no": "PID-" + frappe.generate_hash(length=10),
				"currency": currency,
				"conversion_rate": conversion_rate,
				"update_stock": update_stock,
				"disable_rounded_total": disable_rounded_total,
				"items": item_rows,
				"taxes": tax_rows,
				"custom_discount_without_tax_impact": 1 if discount else 0,
				"custom_discount_type": discount_type,
				"custom_discount_amount": discount_amount,
				"custom_discount_percentage": discount_percentage,
				"custom_discount_account": discount_account,
			}
		)
		doc.update(kwargs)
		doc.insert()
		return doc

	def gl(self, name, include_cancelled=False):
		filters = {"voucher_type": "Purchase Invoice", "voucher_no": name}
		if not include_cancelled:
			filters["is_cancelled"] = 0
		return frappe.get_all(
			"GL Entry",
			filters=filters,
			fields=["account", "party_type", "party", "debit", "credit", "against_voucher", "is_cancelled"],
		)

	def ple(self, name):
		meta = frappe.get_meta("Payment Ledger Entry")
		against_field = "against_voucher_no" if meta.has_field("against_voucher_no") else "against_voucher"
		fields = ["account", "party_type", "party", "amount", "voucher_type", "voucher_no"]
		if meta.has_field("against_voucher_type"):
			fields.append("against_voucher_type")
		if meta.has_field(against_field):
			fields.append(against_field)
		if meta.has_field("is_cancelled"):
			fields.append("is_cancelled")
		filters = {"voucher_type": "Purchase Invoice", "voucher_no": name}
		if meta.has_field("is_cancelled"):
			filters["is_cancelled"] = 0
		return frappe.get_all("Payment Ledger Entry", filters=filters, fields=fields)

	def entry(self, rows, account_name, include_zero=False):
		return next(
			row
			for row in rows
			if row.account == account_name and (include_zero or flt(row.debit) or flt(row.credit))
		)

	def gl_account_totals(self, name):
		totals = {}
		for row in self.gl(name):
			totals.setdefault((row.account, row.party_type, row.party), [0.0, 0.0])
			totals[(row.account, row.party_type, row.party)][0] += flt(row.debit)
			totals[(row.account, row.party_type, row.party)][1] += flt(row.credit)
		return totals

	def make_payment_entry(self, amount, invoice=None, *, advance=False):
		acc = self.accounts()
		pe = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": COMPANY,
				"payment_type": "Pay",
				"posting_date": today(),
				"party_type": "Supplier",
				"party": SUPPLIER,
				"paid_from": acc.bank,
				"paid_to": acc.payable,
				"paid_amount": amount,
				"received_amount": amount,
				"source_exchange_rate": 1,
				"target_exchange_rate": 1,
				"reference_no": "PID-PAY-" + frappe.generate_hash(length=8),
				"reference_date": today(),
			}
		)
		if invoice and not advance:
			pe.append(
				"references",
				{
					"reference_doctype": "Purchase Invoice",
					"reference_name": invoice.name,
					"total_amount": invoice.grand_total,
					"outstanding_amount": invoice.outstanding_amount,
					"allocated_amount": amount,
					"exchange_rate": 1,
				},
			)
		pe.insert()
		pe.submit()
		return pe

	def assert_validation_error(self, fn):
		with self.assertRaises(frappe.ValidationError):
			fn()

	# ------------------------------------------------------------------ fixtures
	def test_fixtures_are_complete(self):
		self.assertEqual(self.fixtures["companies"], [COMPANY, SECOND_COMPANY])
		self.assertTrue(frappe.db.exists("Company", COMPANY))
		self.assertTrue(frappe.db.exists("Company", SECOND_COMPANY))
		self.assertTrue(self.accounts(COMPANY).discount)
		self.assertTrue(self.accounts(SECOND_COMPANY).discount)
		self.assertTrue(frappe.db.exists("Item", SERVICE_ITEM))
		self.assertTrue(frappe.db.exists("Item", STOCK_ITEM))
		self.assertTrue(frappe.db.exists("Payment Terms Template", PAYMENT_TEMPLATE))

	# --------------------------------------------------------------- basic math
	def test_normal_invoice_without_discount_is_unchanged(self):
		doc = self.make_invoice(discount=False, custom_discount_type=None, custom_discount_amount=0)
		self.assertEqual(flt(doc.net_total), 10000)
		self.assertEqual(flt(doc.grand_total), 11500)
		self.assertFalse([row for row in doc.taxes if row.custom_is_purchase_invoice_discount])
		doc.submit()
		rows = self.gl(doc.name)
		acc = self.accounts()
		self.assertEqual(flt(self.entry(rows, acc.expense).debit), 10000)
		self.assertEqual(flt(self.entry(rows, acc.vat).debit), 1500)
		self.assertEqual(flt(self.entry(rows, doc.credit_to).credit), 11500)
		self.assertEqual(flt(doc.outstanding_amount), 11500)

	def test_fixed_discount_preserves_tax_and_reduces_payable(self):
		acc = self.accounts()
		doc = self.make_invoice()
		self.assertEqual(flt(doc.net_total), 10000)
		self.assertEqual(flt(doc.grand_total), 10500)
		self.assertEqual(flt(doc.outstanding_amount), 10500)
		self.assertEqual(flt(doc.custom_discount_computed_amount), 1000)
		self.assertEqual(flt(doc.custom_discount_final_payable), 10500)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 1500)
		discount_row = next(row for row in doc.taxes if row.custom_is_purchase_invoice_discount)
		self.assertEqual(discount_row.charge_type, "Actual")
		self.assertEqual(discount_row.category, "Total")
		self.assertEqual(discount_row.add_deduct_tax, "Deduct")
		self.assertEqual(flt(discount_row.tax_amount), 1000)
		self.assertEqual(flt(doc.total_taxes_and_charges), 500)
		self.assertEqual(discount_row.cost_center, acc.cost_center)
		self.assertEqual(discount_row.idx, len(doc.taxes))

		doc.submit()
		rows = self.gl(doc.name)
		self.assertEqual(flt(self.entry(rows, acc.expense).debit), 10000)
		self.assertEqual(flt(self.entry(rows, acc.vat).debit), 1500)
		self.assertEqual(flt(self.entry(rows, acc.discount).credit), 1000)
		supplier = self.entry(rows, doc.credit_to)
		self.assertEqual(flt(supplier.credit), 10500)
		self.assertEqual(supplier.party, SUPPLIER)
		self.assertEqual(flt(sum(row.debit - row.credit for row in rows)), 0)
		ledger = self.ple(doc.name)
		self.assertTrue(ledger)
		self.assertEqual(ledger[0].account, doc.credit_to)
		self.assertEqual(flt(ledger[0].amount), 10500)

	def test_percentage_uses_post_tax_total(self):
		doc = self.make_invoice(discount_type="Percentage", discount_amount=0, discount_percentage=10)
		self.assertEqual(flt(doc.net_total), 10000)
		self.assertEqual(flt(doc.custom_discount_computed_amount), 1150)
		self.assertEqual(flt(doc.grand_total), 10350)
		self.assertEqual(flt(doc.custom_discount_final_payable), 10350)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 1500)

	def test_discount_smaller_than_currency_unit_is_rounded_to_zero(self):
		doc = self.make_invoice(discount_amount=0.001, discount_account=None)
		self.assertEqual(flt(doc.custom_discount_computed_amount), 0)
		self.assertEqual(flt(doc.grand_total), 11500)
		self.assertFalse([row for row in doc.taxes if row.custom_is_purchase_invoice_discount])

	def test_full_discount_zero_payable(self):
		doc = self.make_invoice(discount_amount=11500)
		self.assertEqual(flt(doc.grand_total), 0)
		self.assertEqual(flt(doc.outstanding_amount), 0)
		doc.submit()
		rows = self.gl(doc.name)
		acc = self.accounts()
		self.assertEqual(flt(self.entry(rows, acc.discount).credit), 11500)
		self.assertFalse([row for row in rows if row.account == doc.credit_to and (flt(row.debit) or flt(row.credit))])
		self.assertEqual(flt(sum(row.debit - row.credit for row in rows)), 0)

	def test_multiple_actual_and_deduction_rows_are_preserved(self):
		acc = self.accounts()
		doc = self.make_invoice(
			taxes=[
				{
					"charge_type": "On Net Total",
					"category": "Total",
					"add_deduct_tax": "Add",
					"account_head": acc.vat,
					"description": "VAT 15%",
					"rate": 15,
					"cost_center": acc.cost_center,
				},
				{
					"charge_type": "Actual",
					"category": "Total",
					"add_deduct_tax": "Add",
					"account_head": acc.rebate,
					"description": "Freight",
					"tax_amount": 100,
					"cost_center": acc.cost_center,
				},
				{
					"charge_type": "Actual",
					"category": "Total",
					"add_deduct_tax": "Deduct",
					"account_head": acc.rebate,
					"description": "Supplier Rebate",
					"tax_amount": 200,
					"cost_center": acc.cost_center,
				},
			]
		)
		self.assertEqual(flt(doc.grand_total), 10400)
		self.assertEqual(flt(doc.custom_discount_computed_amount), 1000)
		self.assertEqual(len([row for row in doc.taxes if row.custom_is_purchase_invoice_discount]), 1)
		self.assertTrue(any(row.description == "Freight" for row in doc.taxes))
		self.assertTrue(any(row.description == "Supplier Rebate" for row in doc.taxes))
		vat_row = next(row for row in doc.taxes if row.description == "VAT 15%")
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 1500)

	def test_inclusive_vat_is_unchanged(self):
		acc = self.accounts()
		doc = self.make_invoice(
			rate=11500,
			taxes=[
				{
					"charge_type": "On Net Total",
					"category": "Total",
					"add_deduct_tax": "Add",
					"account_head": acc.vat,
					"description": "VAT 15% included",
					"rate": 15,
					"included_in_print_rate": 1,
					"cost_center": acc.cost_center,
				}
			],
		)
		self.assertEqual(flt(doc.net_total), 10000)
		self.assertEqual(flt(doc.grand_total), 10500)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 1500)

	def test_disabling_checkbox_restores_standard_total(self):
		doc = self.make_invoice()
		self.assertEqual(flt(doc.grand_total), 10500)
		doc.custom_discount_without_tax_impact = 0
		doc.save()
		self.assertEqual(flt(doc.grand_total), 11500)
		self.assertFalse([row for row in doc.taxes if row.custom_is_purchase_invoice_discount])
		self.assertEqual(flt(doc.custom_discount_final_payable), 11500)

	def test_repeated_save_has_one_generated_row(self):
		doc = self.make_invoice()
		for _ in range(3):
			doc.reload()
			doc.save()
		self.assertEqual(len([row for row in doc.taxes if row.custom_is_purchase_invoice_discount]), 1)
		self.assertEqual(flt(doc.grand_total), 10500)

	def test_validation_rejects_bad_values_and_accounts(self):
		acc = self.accounts()
		self.assert_validation_error(lambda: self.make_invoice(discount_amount=-1))
		self.assert_validation_error(lambda: self.make_invoice(discount_amount=20000))
		self.assert_validation_error(lambda: self.make_invoice(discount_account=None))
		self.assert_validation_error(lambda: self.make_invoice(discount_account=acc.expense))
		self.assert_validation_error(lambda: self.make_invoice(discount_account=acc.vat))
		self.assert_validation_error(lambda: self.make_invoice(discount_account=acc.payable))
		self.assert_validation_error(lambda: self.make_invoice(discount_account=self.accounts(SECOND_COMPANY).discount))
		self.assert_validation_error(lambda: self.make_invoice(discount_type="Percentage", discount_amount=0, discount_percentage=101))
		self.assert_validation_error(lambda: self.make_invoice(discount_type="Unknown", discount_amount=1000))

		# Unapproved account (even if otherwise valid) is rejected.
		frappe.db.set_value("Account", acc.discount2, "custom_allow_purchase_invoice_discount", 0)
		self.assert_validation_error(lambda: self.make_invoice(discount_account=acc.discount2))
		frappe.db.set_value("Account", acc.discount2, "custom_allow_purchase_invoice_discount", 1)

		# Disabled account is rejected.
		frappe.db.set_value("Account", acc.discount, "disabled", 1)
		self.assert_validation_error(lambda: self.make_invoice(discount_account=acc.discount))
		frappe.db.set_value("Account", acc.discount, "disabled", 0)

		# Incompatible account currency is rejected.
		old_currency = frappe.db.get_value("Account", acc.discount2, "account_currency")
		frappe.db.set_value("Account", acc.discount2, "account_currency", "USD")
		try:
			self.assert_validation_error(lambda: self.make_invoice(discount_account=acc.discount2))
		finally:
			frappe.db.set_value("Account", acc.discount2, "account_currency", old_currency)

	def test_editing_draft_rate_and_vat_recalculates(self):
		doc = self.make_invoice(discount_type="Percentage", discount_amount=0, discount_percentage=10)
		self.assertEqual(flt(doc.grand_total), 10350)
		doc.items[0].rate = 20000
		doc.save()
		self.assertEqual(flt(doc.net_total), 20000)
		self.assertEqual(flt(doc.custom_discount_computed_amount), 2300)
		self.assertEqual(flt(doc.grand_total), 20700)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		vat_row.rate = 5
		doc.save()
		self.assertEqual(flt(doc.custom_discount_computed_amount), 2100)
		self.assertEqual(flt(doc.grand_total), 18900)

	def test_foreign_currency_base_values(self):
		doc = self.make_invoice(
			rate=1000, discount_amount=100, currency="USD", conversion_rate=3.7742
		)
		self.assertEqual(flt(doc.net_total), 1000)
		self.assertEqual(flt(doc.grand_total), 1050)
		self.assertEqual(flt(doc.base_grand_total, 2), 3962.91)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 150)
		discount_row = next(row for row in doc.taxes if row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(discount_row.base_tax_amount_after_discount_amount, 2), 377.42)
		doc.submit()
		rows = self.gl(doc.name)
		self.assertEqual(flt(self.entry(rows, doc.credit_to).credit), 3962.91)
		self.assertEqual(flt(sum(row.debit - row.credit for row in rows), 2), 0)

	def test_foreign_currency_base_grand_total_rounding_difference(self):
		# Reproduces native base rounding where summing individually rounded base
		# components differs by 0.01 from converting the transaction Grand Total.
		doc = self.make_invoice(
			rate=84739.95,
			discount_amount=9229.12,
			currency="USD",
			conversion_rate=3.7742,
		)
		self.assertEqual(flt(doc.net_total), 84739.95)
		self.assertEqual(flt(doc.grand_total), 88221.82)
		self.assertEqual(flt(doc.base_grand_total, 2), 332966.79)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount), 12710.99)
		self.assertEqual(flt(vat_row.base_tax_amount_after_discount_amount), 47973.82)
		discount_row = next(row for row in doc.taxes if row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(discount_row.tax_amount), 9229.12)
		self.assertEqual(flt(discount_row.base_tax_amount_after_discount_amount, 2), 34832.54)
		doc.submit()
		rows = self.gl(doc.name)
		self.assertEqual(flt(sum(row.debit - row.credit for row in rows), 2), 0)

	def test_stock_valuation_is_not_reduced(self):
		doc = self.make_invoice(item_code=STOCK_ITEM, update_stock=1)
		doc.submit()
		sle = frappe.get_all(
			"Stock Ledger Entry",
			filters={"voucher_type": "Purchase Invoice", "voucher_no": doc.name, "is_cancelled": 0},
			fields=["stock_value_difference", "incoming_rate"],
		)
		self.assertTrue(sle)
		self.assertEqual(flt(sle[0].stock_value_difference), 10000)
		self.assertEqual(flt(doc.grand_total), 10500)
		acc = self.accounts()
		rows = self.gl(doc.name)
		self.assertEqual(flt(self.entry(rows, acc.discount).credit), 1000)
		self.assertEqual(flt(self.entry(rows, doc.credit_to).credit), 10500)

	def test_submitted_discount_and_dimensions_are_protected_but_nonfinancial_edit_allowed(self):
		acc = self.accounts()
		doc = self.make_invoice()
		doc.submit()

		marker = next(row for row in doc.taxes if row.custom_is_purchase_invoice_discount)
		marker.account_head = acc.expense
		self.assert_validation_error(lambda: doc.save())
		doc.reload()

		marker = next(row for row in doc.taxes if row.custom_is_purchase_invoice_discount)
		self.assertNotEqual(acc.alt_cost_center, acc.cost_center)
		marker.cost_center = acc.alt_cost_center
		self.assert_validation_error(lambda: doc.save())
		doc.reload()

		doc.custom_discount_account = acc.discount2
		self.assert_validation_error(lambda: doc.save())
		doc.reload()

		doc.select_print_heading = "PID Print Heading"
		doc.save()
		doc.reload()
		self.assertEqual(doc.select_print_heading, "PID Print Heading")
		self.assertEqual(flt(doc.grand_total), 10500)

	def test_manual_non_app_tax_row_cannot_be_marked(self):
		acc = self.accounts()
		doc = self.make_invoice(discount=False)
		doc.taxes[0].custom_is_purchase_invoice_discount = 1
		self.assert_validation_error(lambda: doc.save())

	def test_manual_duplicate_marker_rows_are_removed(self):
		acc = self.accounts()
		doc = self.make_invoice()
		doc.append(
			"taxes",
			{
				"charge_type": "Actual",
				"category": "Total",
				"add_deduct_tax": "Deduct",
				"account_head": acc.discount,
				"description": "Manual duplicate",
				"tax_amount": 500,
				"custom_is_purchase_invoice_discount": 1,
			},
		)
		doc.save()
		self.assertEqual(len([row for row in doc.taxes if row.custom_is_purchase_invoice_discount]), 1)
		self.assertEqual(flt(doc.grand_total), 10500)

	def test_chaining_taxes_and_row_id_are_preserved(self):
		acc = self.accounts()
		doc = self.make_invoice(
			taxes=[
				{
					"charge_type": "On Net Total",
					"category": "Total",
					"add_deduct_tax": "Add",
					"account_head": acc.vat,
					"description": "VAT 15%",
					"rate": 15,
					"cost_center": acc.cost_center,
				},
				{
					"charge_type": "On Previous Row Total",
					"category": "Total",
					"add_deduct_tax": "Add",
					"account_head": acc.rebate,
					"description": "Secondary tax",
					"rate": 5,
					"row_id": "1",
					"cost_center": acc.cost_center,
				},
			],
		)
		# 10000 + 1500 VAT + 5% of 11500 (575) - 1000 discount = 11075
		self.assertEqual(flt(doc.grand_total), 11075)
		rows = [row for row in doc.taxes if not row.custom_is_purchase_invoice_discount]
		self.assertEqual(rows[1].row_id, "1")
		self.assertEqual(flt(rows[1].tax_amount_after_discount_amount), 575)

	def test_additional_discount_net_total_coexists_and_grand_total_is_rejected(self):
		# Native Additional Discount is stored in `discount_amount`; the app input is
		# in `custom_discount_amount`.
		control = self.make_invoice(discount=False, discount_amount=0)
		control.apply_discount_on = "Net Total"
		control.discount_amount = 500
		control.save()
		self.assertEqual(flt(control.net_total), 9500)

		app_fixed = self.make_invoice(discount=True, discount_amount=1000)
		app_fixed.apply_discount_on = "Net Total"
		app_fixed.discount_amount = 500
		app_fixed.save()
		control_vat = next(row for row in control.taxes if not row.custom_is_purchase_invoice_discount)
		app_vat = next(row for row in app_fixed.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(app_fixed.net_total), 9500)
		self.assertEqual(flt(app_fixed.net_total), flt(control.net_total))
		self.assertEqual(flt(app_vat.tax_amount_after_discount_amount), flt(control_vat.tax_amount_after_discount_amount))
		self.assertEqual(flt(app_fixed.grand_total), flt(control.grand_total) - 1000)
		self.assertEqual(flt(app_fixed.items[0].net_rate), flt(control.items[0].net_rate))
		self.assertEqual(flt(app_fixed.items[0].net_amount), flt(control.items[0].net_amount))

		app_percent = self.make_invoice(
			discount=True,
			discount_type="Percentage",
			discount_amount=0,
			discount_percentage=10,
		)
		app_percent.apply_discount_on = "Net Total"
		app_percent.discount_amount = 500
		app_percent.save()
		self.assertEqual(flt(app_percent.net_total), 9500)
		self.assertAlmostEqual(
			flt(app_percent.grand_total), flt(control.grand_total) * 90.0 / 100.0, places=2
		)

		rejected = self.make_invoice(discount=True)
		rejected.apply_discount_on = "Grand Total"
		rejected.discount_amount = 500
		self.assert_validation_error(lambda: rejected.save())

	def test_purchase_order_and_receipt_links(self):
		acc = self.accounts()
		from erpnext.buying.doctype.purchase_order.purchase_order import (
			make_purchase_invoice as make_invoice_from_po,
		)
		from erpnext.stock.doctype.purchase_receipt.purchase_receipt import (
			make_purchase_invoice as make_invoice_from_pr,
		)

		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"company": COMPANY,
				"supplier": SUPPLIER,
				"transaction_date": today(),
				"currency": acc.currency,
				"conversion_rate": 1,
				"items": [
					{
						"item_code": SERVICE_ITEM,
						"qty": 1,
						"rate": 10000,
						"schedule_date": today(),
						"cost_center": acc.cost_center,
					}
				],
			}
		)
		po.insert()
		po.submit()
		pi = make_invoice_from_po(po.name)
		pi.bill_no = "PID-" + frappe.generate_hash(length=10)
		pi.disable_rounded_total = 1
		pi.set("taxes", [])
		pi.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"category": "Total",
				"add_deduct_tax": "Add",
				"account_head": acc.vat,
				"description": "VAT 15%",
				"rate": 15,
				"cost_center": acc.cost_center,
			},
		)
		pi.custom_discount_without_tax_impact = 1
		pi.custom_discount_type = "Amount"
		pi.custom_discount_amount = 1000
		pi.custom_discount_account = acc.discount
		pi.insert()
		pi.submit()
		self.assertEqual(flt(pi.grand_total), 10500)
		self.assertTrue(pi.items[0].purchase_order)

		pr = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"company": COMPANY,
				"supplier": SUPPLIER,
				"posting_date": today(),
				"currency": acc.currency,
				"conversion_rate": 1,
				"items": [
					{
						"item_code": STOCK_ITEM,
						"qty": 1,
						"rate": 10000,
						"warehouse": acc.warehouse,
						"cost_center": acc.cost_center,
					}
				],
			}
		)
		pr.insert()
		pr.submit()
		pi2 = make_invoice_from_pr(pr.name)
		pi2.bill_no = "PID-" + frappe.generate_hash(length=10)
		pi2.disable_rounded_total = 1
		pi2.set("taxes", [])
		pi2.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"category": "Total",
				"add_deduct_tax": "Add",
				"account_head": acc.vat,
				"description": "VAT 15%",
				"rate": 15,
				"cost_center": acc.cost_center,
			},
		)
		pi2.custom_discount_without_tax_impact = 1
		pi2.custom_discount_type = "Amount"
		pi2.custom_discount_amount = 1000
		pi2.custom_discount_account = acc.discount
		pi2.insert()
		pi2.submit()
		self.assertEqual(flt(pi2.grand_total), 10500)
		self.assertEqual(flt(pi2.outstanding_amount), 10500)
		rows = self.gl(pi2.name)
		self.assertEqual(flt(self.entry(rows, acc.discount).credit), 1000)
		self.assertEqual(flt(self.entry(rows, pi2.credit_to).credit), 10500)

	def test_advance_and_payment_terms(self):
		acc = self.accounts()
		pe = self.make_payment_entry(1000, advance=True)
		self.assertEqual(flt(pe.unallocated_amount), 1000)
		doc = self.make_invoice(payment_terms_template=PAYMENT_TEMPLATE)
		doc.append(
			"advances",
			{
				"reference_type": "Payment Entry",
				"reference_name": pe.name,
				"advance_account": acc.payable,
				"advance_amount": 1000,
				"allocated_amount": 1000,
				"ref_exchange_rate": 1,
			},
		)
		doc.save()
		self.assertEqual(flt(doc.grand_total), 10500)
		self.assertEqual(flt(doc.total_advance), 1000)
		self.assertEqual(flt(doc.outstanding_amount), 9500)
		self.assertEqual(flt(doc.custom_discount_computed_amount), 1000)
		self.assertEqual(len(doc.payment_schedule), 2)
		self.assertEqual(flt(sum(row.payment_amount for row in doc.payment_schedule)), 9500)
		doc.submit()
		self.assertEqual(flt(doc.outstanding_amount), 9500)

	def test_partial_payment_entry_and_cancel(self):
		doc = self.make_invoice()
		doc.submit()
		pe1 = self.make_payment_entry(4000, invoice=doc)
		doc.reload()
		self.assertEqual(flt(doc.outstanding_amount), 6500)
		pe2 = self.make_payment_entry(6500, invoice=doc)
		doc.reload()
		self.assertEqual(flt(doc.outstanding_amount), 0)
		pe2.cancel()
		doc.reload()
		self.assertEqual(flt(doc.outstanding_amount), 6500)
		pe1.cancel()
		doc.reload()
		self.assertEqual(flt(doc.outstanding_amount), 10500)

	# --------------------------------------------------------------- returns
	def make_return(self, original, **kwargs):
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		return_doc = make_return_doc("Purchase Invoice", original.name)
		for key, value in kwargs.items():
			return_doc.set(key, value)
		return return_doc

	def test_full_linked_return_reverses_discount_and_cancel_restores(self):
		acc = self.accounts()
		original = self.make_invoice()
		original.submit()
		return_doc = self.make_return(original, update_outstanding_for_self=0)
		return_doc.insert()
		self.assertEqual(flt(return_doc.grand_total), -10500)
		self.assertEqual(flt(return_doc.custom_discount_computed_amount), 1000)
		self.assertEqual(flt(return_doc.custom_discount_final_payable), -10500)
		vat_row = next(row for row in return_doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), -1500)
		discount_row = next(row for row in return_doc.taxes if row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(discount_row.tax_amount), -1000)
		self.assertEqual(discount_row.account_head, acc.discount)
		return_doc.submit()
		original.reload()
		self.assertEqual(flt(original.outstanding_amount), 0)
		rows = self.gl(return_doc.name)
		self.assertEqual(flt(self.entry(rows, acc.expense).credit), 10000)
		self.assertEqual(flt(self.entry(rows, acc.vat).credit), 1500)
		self.assertEqual(flt(self.entry(rows, acc.discount).debit), 1000)
		self.assertEqual(flt(self.entry(rows, return_doc.credit_to).debit), 10500)
		self.assertEqual(flt(sum(row.debit - row.credit for row in rows)), 0)

		return_doc.cancel()
		original.reload()
		self.assertEqual(flt(original.outstanding_amount), 10500)
		cancel_rows = self.gl(return_doc.name)
		self.assertTrue(all(not (flt(row.debit) or flt(row.credit)) for row in cancel_rows))

	def test_full_linked_return_ignores_tampered_return_custom_values(self):
		acc = self.accounts()
		original = self.make_invoice(discount_type="Percentage", discount_amount=0, discount_percentage=10)
		original.submit()
		return_doc = self.make_return(original)
		# Tamper every return-side custom field and the copied marker row.
		return_doc.custom_discount_without_tax_impact = 0
		return_doc.custom_discount_type = "Amount"
		return_doc.custom_discount_amount = 99
		return_doc.custom_discount_percentage = 99
		return_doc.custom_discount_account = acc.discount2
		for row in return_doc.taxes:
			if row.custom_is_purchase_invoice_discount:
				row.account_head = acc.discount2
				row.tax_amount = -99
		return_doc.insert()
		self.assertEqual(flt(return_doc.grand_total), -10350)
		self.assertEqual(flt(return_doc.custom_discount_computed_amount), 1150)
		discount_row = next(row for row in return_doc.taxes if row.custom_is_purchase_invoice_discount)
		self.assertEqual(discount_row.account_head, acc.discount)
		self.assertEqual(flt(discount_row.tax_amount), -1150)

	def test_return_with_missing_custom_fields_still_uses_source(self):
		original = self.make_invoice()
		original.submit()
		return_doc = self.make_return(original)
		return_doc.custom_discount_without_tax_impact = 0
		return_doc.custom_discount_type = None
		return_doc.custom_discount_amount = 0
		return_doc.custom_discount_percentage = 0
		return_doc.custom_discount_account = None
		return_doc.set(
			"taxes", [row for row in return_doc.taxes if not row.custom_is_purchase_invoice_discount]
		)
		return_doc.insert()
		self.assertEqual(flt(return_doc.grand_total), -10500)
		self.assertEqual(flt(return_doc.custom_discount_computed_amount), 1000)
		self.assertEqual(
			len([row for row in return_doc.taxes if row.custom_is_purchase_invoice_discount]), 1
		)

	def test_partial_return_against_discounted_invoice_is_rejected(self):
		original = self.make_invoice()
		original.submit()
		return_doc = self.make_return(original)
		return_doc.items[0].qty = -0.5
		self.assert_validation_error(lambda: return_doc.insert())
		original.reload()
		self.assertEqual(flt(original.outstanding_amount), 10500)
		self.assertFalse(
			frappe.get_all(
				"Purchase Invoice",
				filters={"return_against": original.name, "is_return": 1, "docstatus": 1},
			)
		)

	def test_duplicate_or_concurrent_full_returns_are_rejected(self):
		original = self.make_invoice()
		original.submit()
		r1 = self.make_return(original, update_outstanding_for_self=0)
		r2 = self.make_return(original, update_outstanding_for_self=0)
		r1.insert()
		r2.insert()
		r1.submit()
		self.assert_validation_error(lambda: r2.submit())
		original.reload()
		self.assertEqual(flt(original.outstanding_amount), 0)
		self.assertEqual(
			len(
				frappe.get_all(
					"Purchase Invoice",
					filters={"return_against": original.name, "is_return": 1, "docstatus": 1},
				)
			),
			1,
		)

	def test_standalone_return_cannot_use_discount(self):
		acc = self.accounts()
		return_doc = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"company": COMPANY,
				"supplier": SUPPLIER,
				"posting_date": today(),
				"bill_no": "PID-" + frappe.generate_hash(length=10),
				"is_return": 1,
				"currency": acc.currency,
				"conversion_rate": 1,
				"disable_rounded_total": 1,
				"items": [
					{
						"item_code": SERVICE_ITEM,
						"qty": -1,
						"rate": 10000,
						"expense_account": acc.expense,
						"cost_center": acc.cost_center,
					}
				],
				"taxes": [
					{
						"charge_type": "On Net Total",
						"category": "Total",
						"add_deduct_tax": "Add",
						"account_head": acc.vat,
						"description": "VAT 15%",
						"rate": 15,
						"cost_center": acc.cost_center,
					}
				],
				"custom_discount_without_tax_impact": 1,
				"custom_discount_type": "Amount",
				"custom_discount_amount": 100,
				"custom_discount_account": acc.discount,
			}
		)
		self.assert_validation_error(lambda: return_doc.insert())

	def test_non_discounted_partial_return_remains_native(self):
		original = self.make_invoice(discount=False, rate=5000, qty=2)
		original.submit()
		return_doc = self.make_return(original)
		return_doc.items[0].qty = -1
		return_doc.insert()
		return_doc.submit()
		self.assertFalse([row for row in return_doc.taxes if row.custom_is_purchase_invoice_discount])
		self.assertEqual(flt(return_doc.grand_total), -5750)

	def test_paid_original_return_does_not_create_negative_due_on_source(self):
		original = self.make_invoice()
		original.submit()
		pe = self.make_payment_entry(10500, invoice=original)
		original.reload()
		self.assertEqual(flt(original.outstanding_amount), 0)
		return_doc = self.make_return(original)
		return_doc.insert()
		return_doc.submit()
		original.reload()
		self.assertEqual(flt(original.outstanding_amount), 0)
		rows = self.gl(return_doc.name)
		acc = self.accounts()
		self.assertEqual(flt(self.entry(rows, acc.discount).debit), 1000)
		self.assertEqual(flt(self.entry(rows, return_doc.credit_to).debit), 10500)

	def test_separate_credit_return_mode_and_native_reconciliation(self):
		original = self.make_invoice()
		original.submit()
		return_doc = self.make_return(original)
		return_doc.update_outstanding_for_self = 1
		return_doc.insert()
		return_doc.submit()
		original.reload()
		self.assertEqual(flt(original.outstanding_amount), 10500)
		return_doc.reload()
		self.assertEqual(flt(return_doc.outstanding_amount), -10500)

		pr = frappe.new_doc("Payment Reconciliation")
		pr.company = COMPANY
		pr.party_type = "Supplier"
		pr.party = SUPPLIER
		pr.receivable_payable_account = self.accounts().payable
		pr.from_invoice_date = pr.to_invoice_date = today()
		pr.from_payment_date = pr.to_payment_date = today()
		pr.get_unreconciled_entries()
		invoices = [
			row.as_dict()
			for row in pr.invoices
			if row.invoice_type == "Purchase Invoice" and row.invoice_number == original.name
		]
		payments = [
			row.as_dict()
			for row in pr.payments
			if return_doc.name in {row.get("reference_name"), row.get("invoice_number"), row.get("voucher_no")}
		]
		self.assertTrue(invoices, "Original invoice missing from Payment Reconciliation")
		self.assertTrue(payments, "Separate credit Debit Note missing from Payment Reconciliation")
		pr.allocate_entries(frappe._dict({"invoices": invoices, "payments": payments}))
		pr.reconcile()
		original.reload()
		return_doc.reload()
		self.assertEqual(flt(original.outstanding_amount), 0)
		self.assertEqual(flt(return_doc.outstanding_amount), 0)

	def test_return_multiple_lines_with_duplicate_item_code(self):
		acc = self.accounts()
		frappe.db.set_single_value("Buying Settings", "allow_multiple_items", 1)
		items = [
			{
				"item_code": SERVICE_ITEM,
				"qty": 1,
				"rate": 10000,
				"expense_account": acc.expense,
				"cost_center": acc.cost_center,
			},
			{
				"item_code": SERVICE_ITEM,
				"qty": 1,
				"rate": 5000,
				"expense_account": acc.expense,
				"cost_center": acc.cost_center,
			},
		]
		original = self.make_invoice(items=items)
		original.submit()
		self.assertEqual(flt(original.grand_total), 16250)
		return_doc = self.make_return(original, update_outstanding_for_self=0)
		return_doc.insert()
		self.assertEqual(len(return_doc.items), 2)
		self.assertEqual(
			{row.purchase_invoice_item for row in return_doc.items},
			{row.name for row in original.items},
		)
		self.assertEqual(flt(return_doc.grand_total), -16250)
		discount_row = next(row for row in return_doc.taxes if row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(discount_row.tax_amount), -1000)
		return_doc.submit()
		original.reload()
		self.assertEqual(flt(original.outstanding_amount), 0)

	def test_return_preserves_source_dimensions_after_company_default_change(self):
		acc = self.accounts()
		original = self.make_invoice()
		original.submit()
		source_row = next(row for row in original.taxes if row.custom_is_purchase_invoice_discount)
		frappe.db.set_value("Company", COMPANY, "cost_center", acc.alt_cost_center)
		try:
			return_doc = self.make_return(original, update_outstanding_for_self=0)
			return_doc.insert()
			return_row = next(row for row in return_doc.taxes if row.custom_is_purchase_invoice_discount)
			self.assertEqual(return_row.cost_center, source_row.cost_center)
			return_doc.submit()
		finally:
			frappe.db.set_value("Company", COMPANY, "cost_center", acc.cost_center)

	def test_tax_template_reload_preserves_generated_row(self):
		acc = self.accounts()
		title = "PID VAT 15 Template"
		template_name = frappe.db.get_value(
			"Purchase Taxes and Charges Template",
			{"title": title, "company": COMPANY},
			"name",
		)
		if not template_name:
			template_name = frappe.get_doc(
				{
					"doctype": "Purchase Taxes and Charges Template",
					"title": title,
					"company": COMPANY,
					"taxes": [
						{
							"charge_type": "On Net Total",
							"category": "Total",
							"add_deduct_tax": "Add",
							"account_head": acc.vat,
							"description": "VAT 15%",
							"rate": 15,
							"cost_center": acc.cost_center,
						}
					],
				}
			).insert().name
		previous_setting = frappe.db.get_single_value(
			"Accounts Settings", "add_taxes_from_taxes_and_charges_template"
		)
		frappe.db.set_single_value(
			"Accounts Settings", "add_taxes_from_taxes_and_charges_template", 1
		)
		try:
			doc = frappe.get_doc(
				{
					"doctype": "Purchase Invoice",
					"company": COMPANY,
					"supplier": SUPPLIER,
					"posting_date": today(),
					"bill_no": "PID-" + frappe.generate_hash(length=10),
					"currency": acc.currency,
					"conversion_rate": 1,
					"disable_rounded_total": 1,
					"taxes_and_charges": template_name,
					"taxes": [],
					"items": [
						{
							"item_code": SERVICE_ITEM,
							"qty": 1,
							"rate": 10000,
							"expense_account": acc.expense,
							"cost_center": acc.cost_center,
						}
					],
					"custom_discount_without_tax_impact": 1,
					"custom_discount_type": "Amount",
					"custom_discount_amount": 1000,
					"custom_discount_account": acc.discount,
				}
			)
			doc.insert()
			self.assertEqual(flt(doc.net_total), 10000)
			self.assertEqual(flt(doc.grand_total), 10500)
			self.assertEqual(len([row for row in doc.taxes if row.custom_is_purchase_invoice_discount]), 1)
			vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
			self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 1500)
		finally:
			frappe.db.set_single_value(
				"Accounts Settings",
				"add_taxes_from_taxes_and_charges_template",
				previous_setting,
			)

	def test_write_off_and_currency_rounding(self):
		acc = self.accounts()
		write_off = self.make_invoice(
			write_off_amount=500,
			write_off_account=acc.rebate,
			write_off_cost_center=acc.cost_center,
		)
		self.assertEqual(flt(write_off.grand_total), 10500)
		self.assertEqual(flt(write_off.outstanding_amount), 10000)
		write_off.submit()
		self.assertEqual(flt(write_off.outstanding_amount), 10000)
		self.assertEqual(flt(sum(row.debit - row.credit for row in self.gl(write_off.name)), 2), 0)

		rounded = self.make_invoice(
			rate=10000.03, discount_amount=1000.03, disable_rounded_total=0
		)
		rounded.submit()
		self.assertEqual(flt(sum(row.debit - row.credit for row in self.gl(rounded.name)), 2), 0)
		payable = (
			rounded.rounded_total
			if (rounded.rounding_adjustment and rounded.rounded_total)
			else rounded.grand_total
		)
		self.assertEqual(flt(rounded.outstanding_amount, 2), flt(payable, 2))

	def test_cancel_and_amend_invoice(self):
		doc = self.make_invoice()
		doc.submit()
		acc = self.accounts()
		doc.cancel()
		self.assertEqual(doc.docstatus, 2)
		rows = self.gl(doc.name)
		for account in (acc.expense, acc.vat, acc.discount, doc.credit_to):
			account_rows = [row for row in rows if row.account == account]
			self.assertEqual(flt(sum(row.debit - row.credit for row in account_rows)), 0)
		amended = frappe.copy_doc(doc, ignore_no_copy=False)
		amended.amended_from = doc.name
		amended.docstatus = 0
		amended.bill_no = "PID-" + frappe.generate_hash(length=10)
		amended.insert()
		self.assertEqual(flt(amended.grand_total), 10500)
		self.assertEqual(len([row for row in amended.taxes if row.custom_is_purchase_invoice_discount]), 1)

	def test_multi_company(self):
		doc = self.make_invoice(company=SECOND_COMPANY)
		self.assertEqual(flt(doc.grand_total), 10500)
		second = self.accounts(SECOND_COMPANY)
		doc2 = self.make_invoice(company=SECOND_COMPANY, discount_account=second.discount2)
		doc2.save()
		self.assertEqual(flt(doc2.grand_total), 10500)
