import frappe
from frappe import _
from frappe.utils import flt

from .calculations import compute_discount
from .validations import (
	marker_rows,
	tax_snapshot,
	validate_discount_account,
	validate_discount_inputs,
	validate_single_marker_row,
	validate_tax_invariance,
)

MARKER_FIELD = "custom_is_purchase_invoice_discount"
CHECKBOX_FIELD = "custom_discount_without_tax_impact"
DESCRIPTION = "Purchase Invoice Special Discount"
SYNC_FLAG = "_purchase_invoice_discount_syncing"


def on_validate(doc, method=None):
	_apply(doc)


def on_before_submit(doc, method=None):
	_apply(doc)


def _apply(doc):
	if doc.doctype != "Purchase Invoice":
		return
	if doc.docstatus == 2:
		return
	if getattr(doc, "_action", None) == "update_after_submit":
		return
	if doc.flags.get(SYNC_FLAG):
		return

	doc.flags[SYNC_FLAG] = True
	try:
		_apply_inner(doc)
	finally:
		doc.flags.pop(SYNC_FLAG, None)


def _remove_marker_rows(doc):
	doc.set("taxes", [row for row in (doc.get("taxes") or []) if not row.get(MARKER_FIELD)])


def _default_cost_center(doc):
	if doc.get("cost_center"):
		return doc.cost_center
	return frappe.get_cached_value("Company", doc.company, "cost_center")


def _recalculate(doc):
	doc.calculate_taxes_and_totals()


def _apply_inner(doc):
	validate_discount_inputs(doc)

	# Snapshot taxes before removing our own row. This makes tax invariance
	# checkable without trusting client-side calculations.
	before_taxes = tax_snapshot(doc)
	_remove_marker_rows(doc)
	_recalculate(doc)

	pre_discount_total = flt(doc.grand_total, doc.precision("grand_total"))

	if not doc.get(CHECKBOX_FIELD):
		doc.custom_discount_computed_amount = 0
		doc.custom_discount_final_payable = pre_discount_total
		doc.custom_discount_amount = 0 if doc.custom_discount_type == "Amount" else doc.custom_discount_amount
		validate_single_marker_row(doc)
		return

	try:
		discount, signed_amount, expected_final = compute_discount(
			pre_discount_total,
			doc.custom_discount_type,
			amount=doc.custom_discount_amount,
			percentage=doc.custom_discount_percentage,
			precision=doc.precision("grand_total"),
		)
	except ValueError as exc:
		frappe.throw(str(exc))

	doc.custom_discount_computed_amount = float(discount)

	if not discount:
		doc.custom_discount_final_payable = pre_discount_total
		validate_single_marker_row(doc)
		return

	validate_discount_account(doc.custom_discount_account, doc.company)

	row = doc.append(
		"taxes",
		{
			"charge_type": "Actual",
			"category": "Total",
			"add_deduct_tax": "Deduct",
			"account_head": doc.custom_discount_account,
			"description": DESCRIPTION,
			"tax_amount": float(signed_amount),
			"cost_center": _default_cost_center(doc),
			MARKER_FIELD: 1,
			"included_in_print_rate": 0,
		},
	)
	row.rate = None
	row.row_id = None
	row.dont_recompute_tax = 0

	_recalculate(doc)

	validate_single_marker_row(doc)
	validate_tax_invariance(before_taxes, doc)

	if abs(flt(doc.grand_total, doc.precision("grand_total")) - expected_final) > 0.005:
		frappe.throw(
			_(
				"Special discount calculation did not produce the expected Grand Total "
				"({0} expected, {1} calculated)."
			).format(expected_final, doc.grand_total)
		)

	doc.custom_discount_final_payable = flt(doc.grand_total, doc.precision("grand_total"))
	# Keep the positive magnitude in the user-facing field, including returns.
	doc.custom_discount_computed_amount = float(discount)
