import frappe
from frappe import _
from frappe.utils import flt

from .calculations import DISCOUNT_TYPES

TOLERANCE = 0.005


def validate_discount_account(account, company):
	if not account:
		frappe.throw(_("Discount Account is required when a special discount is applied."))

	details = frappe.db.get_value(
		"Account",
		account,
		["company", "is_group", "disabled", "root_type", "report_type", "account_type"],
		as_dict=True,
	)
	if not details:
		frappe.throw(_("Discount Account {0} does not exist.").format(account))
	if details.company != company:
		frappe.throw(_("Discount Account must belong to the Purchase Invoice company."))
	if details.is_group:
		frappe.throw(_("Discount Account must be a leaf account, not an account group."))
	if details.disabled:
		frappe.throw(_("Discount Account is disabled."))
	return details


def validate_discount_inputs(doc):
	if doc.custom_discount_type not in DISCOUNT_TYPES:
		frappe.throw(_("Discount Type must be Amount or Percentage."))

	if doc.custom_discount_type == "Percentage" and flt(doc.custom_discount_percentage) < 0:
		frappe.throw(_("Discount Percentage cannot be negative."))
	if doc.custom_discount_type == "Percentage" and flt(doc.custom_discount_percentage) > 100:
		frappe.throw(_("Discount Percentage cannot exceed 100."))
	if doc.custom_discount_type == "Amount" and flt(doc.custom_discount_amount) < 0:
		frappe.throw(_("Discount Amount cannot be negative."))


def marker_rows(doc):
	return [row for row in (doc.get("taxes") or []) if row.get("custom_is_purchase_invoice_discount")]


def validate_single_marker_row(doc):
	rows = marker_rows(doc)
	if len(rows) > 1:
		frappe.throw(_("Only one generated special discount row is allowed."))
	return rows[0] if rows else None


def tax_snapshot(doc):
	"""Snapshot non-marker tax rows for tax-invariance validation.

	Rows are grouped by stable attributes rather than idx so reordering a
	generated row does not create a false mismatch.
	"""
	result = {}
	for row in doc.get("taxes") or []:
		if row.get("custom_is_purchase_invoice_discount"):
			continue
		key = (
			row.account_head,
			row.charge_type,
			row.add_deduct_tax,
			row.category,
			row.description,
		)
		result.setdefault(key, []).append(
			(
				flt(row.tax_amount_after_discount_amount),
				flt(row.base_tax_amount_after_discount_amount),
			)
		)
	for values in result.values():
		values.sort()
	return result


def validate_tax_invariance(before, doc):
	after = tax_snapshot(doc)
	if set(before) != set(after):
		frappe.throw(_("The special discount must not add, remove or reorder other tax rows."))
	for key, values in before.items():
		new_values = after[key]
		if len(values) != len(new_values):
			frappe.throw(_("The special discount must not duplicate other tax rows."))
		for old, new in zip(values, new_values):
			if abs(old[0] - new[0]) > TOLERANCE or abs(old[1] - new[1]) > TOLERANCE:
				frappe.throw(
					_(
						"Tax row {0} would change from {1} to {2}. "
						"The post-tax discount is not compatible with this tax configuration."
					).format(key[0], old[0], new[0])
				)
