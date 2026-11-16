import unittest

import frappe
from frappe.utils import flt, today

try:
	from frappe.tests import IntegrationTestCase
except ImportError:  # Frappe v15
	from frappe.tests.utils import FrappeTestCase as IntegrationTestCase


COMPANY = "BOT Solutions"
SECOND_COMPANY = "Zhengmao Yugou New Material Company"
SUPPLIER = "PID Test Supplier"
SERVICE_ITEM = "PID-TEST-SERVICE"
STOCK_ITEM = "PID-TEST-STOCK"
WAREHOUSE = "Finished Goods - BS"


def first(doctype, filters):
	return frappe.db.get_value(doctype, filters, "name")


def account(company, **filters):
	return first("Account", {"company": company, "is_group": 0, "disabled": 0, **filters})


class PurchaseInvoiceDiscountTests(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("Company", COMPANY):
			raise unittest.SkipTest("BOT Solutions company is required")

		if not frappe.db.exists("Supplier", SUPPLIER):
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": SUPPLIER,
					"supplier_group": first("Supplier Group", {"is_group": 0}),
					"supplier_type": "Company",
				}
			).insert()

		if not frappe.db.exists("Item", SERVICE_ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": SERVICE_ITEM,
					"item_name": SERVICE_ITEM,
					"item_group": first("Item Group", {"is_group": 0}),
					"is_stock_item": 0,
					"stock_uom": "Nos",
				}
			).insert()

		if not frappe.db.exists("Item", STOCK_ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": STOCK_ITEM,
					"item_name": STOCK_ITEM,
					"item_group": first("Item Group", {"is_group": 0}),
					"is_stock_item": 1,
					"stock_uom": "Nos",
				}
			).insert()

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()

	def accounts(self, company=COMPANY):
		return frappe._dict(
			expense=account(company, root_type="Expense"),
			vat=account(company, account_type="Tax"),
			discount=account(company, root_type="Income"),
			cost_center=first("Cost Center", {"company": company, "is_group": 0}),
		)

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
		update_stock=0,
		item_code=None,
		currency="SAR",
		conversion_rate=1,
		**kwargs,
	):
		acc = self.accounts(company)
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
				"items": [
					{
						"item_code": item_code,
						"qty": qty,
						"rate": rate,
						"expense_account": acc.expense,
						"cost_center": acc.cost_center,
						"warehouse": WAREHOUSE if update_stock else None,
					}
				],
				"taxes": tax_rows,
				"custom_discount_without_tax_impact": 1 if discount else 0,
				"custom_discount_type": discount_type,
				"custom_discount_amount": discount_amount,
				"custom_discount_percentage": discount_percentage,
				"custom_discount_account": acc.discount if discount_account == "__default__" else discount_account,
			}
		)
		doc.update(kwargs)
		doc.insert()
		return doc

	def gl(self, name):
		return frappe.get_all(
			"GL Entry",
			filters={
				"voucher_type": "Purchase Invoice",
				"voucher_no": name,
				"is_cancelled": 0,
			},
			fields=["account", "party_type", "party", "debit", "credit"],
		)

	def entry(self, rows, account_name):
		return next(row for row in rows if row.account == account_name)

	def test_normal_invoice_without_discount(self):
		doc = self.make_invoice(discount=False)
		self.assertEqual(flt(doc.net_total), 10000)
		self.assertEqual(flt(doc.grand_total), 11500)
		self.assertFalse([row for row in doc.taxes if row.custom_is_purchase_invoice_discount])
		doc.submit()
		self.assertEqual(flt(doc.grand_total), 11500)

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

		doc.submit()
		rows = self.gl(doc.name)
		self.assertEqual(flt(self.entry(rows, acc.expense).debit), 10000)
		self.assertEqual(flt(self.entry(rows, acc.vat).debit), 1500)
		self.assertEqual(flt(self.entry(rows, acc.discount).credit), 1000)
		supplier = self.entry(rows, doc.credit_to)
		self.assertEqual(flt(supplier.credit), 10500)
		self.assertEqual(flt(sum(row.debit - row.credit for row in rows)), 0)

	def test_currency_rounding_keeps_gl_balanced(self):
		doc = self.make_invoice(rate=10000.03, discount_amount=1000.03)
		doc.submit()
		self.assertEqual(flt(doc.grand_total, 2), 10500.00)
		self.assertEqual(round(sum(row.debit - row.credit for row in self.gl(doc.name)), 2), 0)
		self.assertEqual(flt(doc.outstanding_amount, 2), flt(doc.rounded_total or doc.grand_total, 2))

	def test_percentage_uses_post_tax_total(self):
		doc = self.make_invoice(discount_type="Percentage", discount_amount=0, discount_percentage=10)
		self.assertEqual(flt(doc.net_total), 10000)
		self.assertEqual(flt(doc.custom_discount_computed_amount), 1150)
		self.assertEqual(flt(doc.grand_total), 10350)
		self.assertEqual(flt(doc.custom_discount_final_payable), 10350)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 1500)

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
					"account_head": acc.discount,
					"description": "Freight",
					"tax_amount": 100,
					"cost_center": acc.cost_center,
				},
				{
					"charge_type": "Actual",
					"category": "Total",
					"add_deduct_tax": "Deduct",
					"account_head": acc.discount,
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
		with self.assertRaises(frappe.ValidationError):
			self.make_invoice(discount_amount=-1)
		with self.assertRaises(frappe.ValidationError):
			self.make_invoice(discount_amount=20000)
		with self.assertRaises(frappe.ValidationError):
			self.make_invoice(discount_account=None)
		with self.assertRaises(frappe.ValidationError):
			self.make_invoice(discount_account="Cash - ZYNMC")

	def test_foreign_currency_base_values(self):
		from frappe.utils import add_days

		if not frappe.db.exists("Currency", "USD"):
			frappe.get_doc({"doctype": "Currency", "currency_name": "USD", "enabled": 1}).insert()
		if not frappe.db.exists(
			"Currency Exchange",
			{"from_currency": "USD", "to_currency": "SAR", "date": add_days(today(), -1)},
		):
			frappe.get_doc(
				{
					"doctype": "Currency Exchange",
					"date": add_days(today(), -1),
					"from_currency": "USD",
					"to_currency": "SAR",
					"exchange_rate": 3.75,
					"for_buying": 1,
					"for_selling": 1,
				}
			).insert()
		doc = self.make_invoice(rate=1000, discount_amount=100, currency="USD", conversion_rate=3.75)
		self.assertEqual(flt(doc.grand_total), 1050)
		self.assertEqual(flt(doc.base_grand_total), 3937.5)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 150)
		self.assertEqual(flt(vat_row.base_tax_amount_after_discount_amount), 562.5)
		discount_row = next(row for row in doc.taxes if row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(discount_row.base_tax_amount_after_discount_amount), 375)
		doc.submit()
		rows = self.gl(doc.name)
		self.assertEqual(flt(self.entry(rows, doc.credit_to).credit), 3937.5)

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

	def test_return_reverses_discount(self):
		original = self.make_invoice()
		original.submit()
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		return_doc = make_return_doc("Purchase Invoice", original.name)
		return_doc.custom_discount_without_tax_impact = 1
		return_doc.custom_discount_type = "Amount"
		return_doc.custom_discount_amount = 1000
		return_doc.custom_discount_account = self.accounts().discount
		return_doc.insert()
		return_doc.submit()
		self.assertEqual(flt(return_doc.grand_total), -10500)
		self.assertEqual(flt(return_doc.custom_discount_computed_amount), 1000)
		rows = self.gl(return_doc.name)
		self.assertEqual(flt(self.entry(rows, return_doc.credit_to).debit), 10500)
		self.assertEqual(flt(self.entry(rows, self.accounts().discount).debit), 1000)

	def test_submitted_generated_row_cannot_be_changed(self):
		doc = self.make_invoice()
		doc.submit()
		marker = next(row for row in doc.taxes if row.custom_is_purchase_invoice_discount)
		marker.account_head = self.accounts().expense
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_cancel_reverses_gl(self):
		doc = self.make_invoice()
		doc.submit()
		doc.cancel()
		self.assertEqual(doc.docstatus, 2)
		rows = self.gl(doc.name)
		self.assertEqual(flt(sum(row.debit - row.credit for row in rows)), 0)

	def test_amendment_recalculates_one_row(self):
		doc = self.make_invoice()
		doc.submit()
		doc.cancel()
		amended = frappe.copy_doc(doc, ignore_no_copy=False)
		amended.amended_from = doc.name
		amended.docstatus = 0
		amended.bill_no = "PID-" + frappe.generate_hash(length=10)
		amended.insert()
		self.assertEqual(flt(amended.grand_total), 10500)
		self.assertEqual(len([row for row in amended.taxes if row.custom_is_purchase_invoice_discount]), 1)

	def test_multi_company(self):
		if not frappe.db.exists("Company", SECOND_COMPANY):
			self.skipTest("Second company not available")
		doc = self.make_invoice(company=SECOND_COMPANY)
		self.assertEqual(flt(doc.grand_total), 10500)
		vat_row = next(row for row in doc.taxes if not row.custom_is_purchase_invoice_discount)
		self.assertEqual(flt(vat_row.tax_amount_after_discount_amount), 1500)

	def test_recalculation_after_item_and_tax_edits(self):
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

	def test_changing_discount_account_is_used_for_gl(self):
		acc = self.accounts()
		other = frappe.db.get_value(
			"Account",
			{
				"company": COMPANY,
				"is_group": 0,
				"disabled": 0,
				"root_type": "Income",
				"name": ["!=", acc.discount],
			},
			"name",
		)
		if not other:
			self.skipTest("No second income account available")
		doc = self.make_invoice(discount_account=acc.discount)
		doc.custom_discount_account = other
		doc.save()
		doc.submit()
		rows = self.gl(doc.name)
		self.assertEqual(flt(self.entry(rows, other).credit), 1000)
		self.assertFalse([row for row in rows if row.account == acc.discount])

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

	def test_from_purchase_order(self):
		from erpnext.buying.doctype.purchase_order.purchase_order import (
			make_purchase_invoice as make_invoice_from_po,
		)

		acc = self.accounts()
		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"company": COMPANY,
				"supplier": SUPPLIER,
				"transaction_date": today(),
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

	def test_from_purchase_receipt(self):
		from erpnext.stock.doctype.purchase_receipt.purchase_receipt import (
			make_purchase_invoice as make_invoice_from_pr,
		)

		acc = self.accounts()
		pr = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"company": COMPANY,
				"supplier": SUPPLIER,
				"posting_date": today(),
				"items": [
					{
						"item_code": STOCK_ITEM,
						"qty": 1,
						"rate": 10000,
						"warehouse": WAREHOUSE,
						"cost_center": acc.cost_center,
					}
				],
			}
		)
		pr.insert()
		pr.submit()
		pi = make_invoice_from_pr(pr.name)
		pi.bill_no = "PID-" + frappe.generate_hash(length=10)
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
		self.assertEqual(flt(pi.outstanding_amount), 10500)
		rows = self.gl(pi.name)
		self.assertEqual(flt(self.entry(rows, acc.discount).credit), 1000)
		self.assertEqual(flt(self.entry(rows, pi.credit_to).credit), 10500)

	def test_with_advance(self):
		bank = account(COMPANY, account_type="Bank")
		payable = account(COMPANY, account_type="Payable")
		if not (bank and payable):
			self.skipTest("Bank and payable accounts are required")
		pe = frappe.new_doc("Payment Entry")
		pe.company = COMPANY
		pe.payment_type = "Pay"
		pe.posting_date = today()
		pe.party_type = "Supplier"
		pe.party = SUPPLIER
		pe.paid_from = bank
		pe.paid_to = payable
		pe.paid_amount = 1000
		pe.setup_party_account_field()
		pe.set_missing_values()
		pe.set_exchange_rate()
		pe.received_amount = pe.paid_amount / pe.target_exchange_rate
		pe.reference_no = "PID-ADV-" + frappe.generate_hash(length=8)
		pe.reference_date = today()
		pe.insert()
		pe.submit()
		self.assertEqual(flt(pe.unallocated_amount), 1000)
		doc = self.make_invoice()
		doc.append(
			"advances",
			{
				"reference_type": "Payment Entry",
				"reference_name": pe.name,
				"advance_account": payable,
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
		doc.submit()
		self.assertEqual(flt(doc.outstanding_amount), 9500)

	def test_payment_terms(self):
		acc = self.accounts()
		for term_name in ("PID 30 Days", "PID 60 Days"):
			if not frappe.db.exists("Payment Term", term_name):
				frappe.get_doc(
					{
						"doctype": "Payment Term",
						"payment_term_name": term_name,
						"invoice_portion": 50,
						"due_date_based_on": "Day(s) after invoice date",
						"credit_days": 30 if "30" in term_name else 60,
					}
				).insert()
		if not frappe.db.exists("Payment Terms Template", "PID 50-50"):
			frappe.get_doc(
				{
					"doctype": "Payment Terms Template",
					"template_name": "PID 50-50",
					"terms": [
						{"payment_term": "PID 30 Days", "invoice_portion": 50},
						{"payment_term": "PID 60 Days", "invoice_portion": 50},
					],
				}
			).insert()
		doc = self.make_invoice(payment_terms_template="PID 50-50")
		self.assertEqual(flt(doc.grand_total), 10500)
		self.assertGreater(len(doc.payment_schedule), 0)
		self.assertAlmostEqual(
			sum(flt(row.payment_amount) for row in doc.payment_schedule),
			10500,
			places=2,
		)
