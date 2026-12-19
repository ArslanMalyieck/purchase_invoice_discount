import frappe
from frappe import _
from frappe.utils import cint

from .calculations import as_decimal, compute_discount, quantize
from .returns import process_return
from .validations import (
	CHECKBOX_FIELD,
	DESCRIPTION,
	MARKER_FIELD,
	document_basis_snapshot,
	looks_like_generated_marker_row,
	q,
	validate_basis_invariance,
	validate_discount_account,
	validate_discount_inputs,
	validate_marker_row_position,
	validate_single_marker_row,
	validate_supported_combinations,
)

SYNC_FLAG = "_purchase_invoice_discount_syncing"


def on_before_validate(doc, method=None):
	_apply(doc)


def on_validate(doc, method=None):
	_apply(doc)


def on_before_submit(doc, method=None):
	_apply(doc)


def on_before_update_after_submit(doc, method=None):
	_validate_submitted_changes(doc)


def on_update_after_submit(doc, method=None):
	_validate_submitted_changes(doc)


def _validate_submitted_changes(doc):
	previous = doc.get_doc_before_save()
	if not previous:
		try:
			previous = frappe.get_doc(doc.doctype, doc.name)
		except frappe.DoesNotExistError:
			return
	if _submitted_signature(previous) != _submitted_signature(doc):
		frappe.throw(
			_(
				"The post-tax discount fields, generated discount row and its financial "
				"dimensions cannot be changed after submission."
			)
		)


def _row_dimension_fields(row):
	fields = {"cost_center", "project"}
	try:
		for dim in frappe.get_all("Accounting Dimension", fields=["fieldname"]):
			if dim.get("fieldname"):
				fields.add(dim.fieldname)
	except Exception:
		pass
	return {field for field in fields if row.meta.has_field(field)}


def _row_field_q(row, field):
	if not row.meta.has_field(field):
		return None
	try:
		precision = int(row.precision(field))
	except Exception:
		precision = 2
	return q(row.get(field), precision)


def _submitted_signature(doc):
	markers = []
	for row in doc.get("taxes") or []:
		if not row.get(MARKER_FIELD):
			continue
		dimensions = tuple(
			(field, _row_field_q(row, field) if row.meta.get_field(field).fieldtype != "Link" else row.get(field))
			for field in sorted(_row_dimension_fields(row))
		)
		markers.append(
			(
				row.get("name") or "",
				row.get("account_head"),
				row.get("charge_type"),
				row.get("add_deduct_tax"),
				row.get("category"),
				cint(row.get("included_in_print_rate")),
				cint(row.get("row_id")),
				_row_field_q(row, "tax_amount"),
				_row_field_q(row, "base_tax_amount_after_discount_amount"),
				dimensions,
			)
		)
	markers.sort(key=lambda item: (item[0] or "", item[1] or "", str(item[7]), str(item[8])))
	grand_precision = int(doc.precision("grand_total")) if doc.meta.has_field("grand_total") else 2
	return (
		int(doc.get("is_return") or 0),
		doc.get("return_against") or "",
		cint(doc.get(CHECKBOX_FIELD)),
		doc.get("custom_discount_type"),
		q(doc.get("custom_discount_amount"), grand_precision),
		q(doc.get("custom_discount_percentage"), grand_precision),
		doc.get("custom_discount_account"),
		q(doc.get("custom_discount_computed_amount"), grand_precision),
		q(doc.get("custom_discount_final_payable"), grand_precision),
		tuple(markers),
	)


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


def _previous_marker_rows(doc):
	previous = doc.get_doc_before_save()
	if not previous:
		return []
	return [row for row in (previous.get("taxes") or []) if row.get(MARKER_FIELD)]


def _classify_marker_rows(doc):
	"""Identify app-owned generated rows and reject marker injection on saved rows."""
	previous = doc.get_doc_before_save()
	previous_by_name = {}
	if previous:
		previous_by_name = {
			row.name: row for row in (previous.get("taxes") or []) if row.get("name")
		}

	app_rows = []
	for row in doc.get("taxes") or []:
		name = row.get("name")
		previous_row = previous_by_name.get(name) if name else None
		if previous_row and not previous_row.get(MARKER_FIELD) and row.get(MARKER_FIELD):
			frappe.throw(
				_(
					"Row {0} is an existing non-discount tax row and cannot be marked as a "
					"generated special discount row."
				).format(row.idx)
			)
		if previous_row and previous_row.get(MARKER_FIELD) and not row.get(MARKER_FIELD):
			frappe.throw(
				_("The generated special discount marker cannot be removed manually.")
			)
		if not row.get(MARKER_FIELD):
			continue
		if previous_row and previous_row.get(MARKER_FIELD):
			app_rows.append(row)
			continue
		if looks_like_generated_marker_row(row):
			app_rows.append(row)
			continue
		frappe.throw(
			_(
				"Row {0} is marked as a generated special discount row but does not have the "
				"required Actual / Total / Deduct structure."
			).format(row.idx)
		)
	return app_rows


def _remove_marker_rows(doc, app_rows):
	app_ids = {id(row) for row in app_rows}
	doc.set("taxes", [row for row in (doc.get("taxes") or []) if id(row) not in app_ids])


def _default_cost_center(doc):
	if doc.get("cost_center"):
		return doc.cost_center
	return frappe.get_cached_value("Company", doc.company, "cost_center")


def _apply_document_dimensions(row, doc):
	for field in _row_dimension_fields(row):
		if field == "cost_center":
			row.set(field, _default_cost_center(doc))
		elif doc.meta.has_field(field) and doc.get(field):
			row.set(field, doc.get(field))


def _recalculate(doc):
	doc.calculate_taxes_and_totals()


def _refresh_payment_schedule(doc):
	if doc.get("is_return") or doc.get("is_paid"):
		return
	if doc.meta.has_field("payment_schedule"):
		doc.set_payment_schedule()


def _collision_accounts(doc):
	accounts = set()
	for row in doc.get("taxes") or []:
		if not row.get(MARKER_FIELD) and row.get("account_head"):
			accounts.add(row.account_head)
	for item in doc.get("items") or []:
		if item.get("expense_account"):
			accounts.add(item.expense_account)
	if doc.get("write_off_account"):
		accounts.add(doc.write_off_account)
	return accounts


def _cleanup_disabled(doc, app_rows, had_marker):
	if app_rows:
		_remove_marker_rows(doc, app_rows)
	if had_marker:
		_recalculate(doc)
	precision = doc.precision("grand_total")
	doc.set("custom_discount_computed_amount", 0)
	doc.set("custom_discount_final_payable", float(q(doc.get("grand_total"), precision)))
	if had_marker:
		_refresh_payment_schedule(doc)


def _prepare_native_taxes(doc):
	"""Run native template loading before adding our generated row.

	Native validate() only appends template/item-tax rows when the taxes table
	is empty. If we add the generated discount row in before_validate first,
	native validate would see a non-empty table and skip template loading.
	Calling the same native helper here preserves template behavior.
	"""
	if doc.get("is_return") or doc.get("taxes"):
		return
	if not (doc.get(CHECKBOX_FIELD) or _previous_marker_rows(doc)):
		return
	if doc.meta.has_field("taxes_and_charges") and doc.get("taxes_and_charges"):
		setter = getattr(doc, "set_taxes_and_charges", None)
		if callable(setter):
			setter()


def _apply_inner(doc):
	_prepare_native_taxes(doc)
	app_rows = _classify_marker_rows(doc)
	had_marker = bool(app_rows) or bool(_previous_marker_rows(doc))

	if doc.get("is_return"):
		process_return(
			doc,
			app_rows,
			remove_marker_rows=lambda: _remove_marker_rows(doc, app_rows),
			recalculate=_recalculate,
		)
		return

	enabled = bool(doc.get(CHECKBOX_FIELD))
	if not enabled:
		# An ordinary invoice with no feature intent and no generated row must be
		# completely untouched. Only clean app-owned draft values/rows.
		if not app_rows and not had_marker:
			computed = as_decimal(doc.get("custom_discount_computed_amount") or 0)
			final = as_decimal(doc.get("custom_discount_final_payable") or 0)
			if not computed and not final:
				return
			precision = doc.precision("grand_total")
			doc.set("custom_discount_computed_amount", 0)
			doc.set("custom_discount_final_payable", float(q(doc.get("grand_total"), precision)))
			return
		_cleanup_disabled(doc, app_rows, had_marker)
		return

	validate_supported_combinations(doc)
	validate_discount_inputs(doc)

	if app_rows:
		_remove_marker_rows(doc, app_rows)
	_recalculate(doc)

	pre_total = q(doc.get("grand_total"), doc.precision("grand_total"))
	pre_base_total = q(doc.get("base_grand_total"), doc.precision("base_grand_total"))
	before = document_basis_snapshot(doc)

	try:
		discount, signed_amount, expected_final = compute_discount(
			pre_total,
			doc.get("custom_discount_type"),
			amount=doc.get("custom_discount_amount"),
			percentage=doc.get("custom_discount_percentage"),
			precision=doc.precision("grand_total"),
		)
	except ValueError as exc:
		frappe.throw(str(exc))

	if not discount:
		doc.set("custom_discount_computed_amount", 0)
		doc.set("custom_discount_final_payable", float(pre_total))
		validate_single_marker_row(doc)
		_refresh_payment_schedule(doc)
		return

	validate_discount_account(
		doc.get("custom_discount_account"),
		doc.company,
		doc=doc,
		require_approval=True,
		collision_accounts=_collision_accounts(doc),
	)

	row = doc.append(
		"taxes",
		{
			"charge_type": "Actual",
			"category": "Total",
			"add_deduct_tax": "Deduct",
			"account_head": doc.get("custom_discount_account"),
			"description": DESCRIPTION,
			"tax_amount": float(signed_amount),
			"cost_center": _default_cost_center(doc),
			MARKER_FIELD: 1,
			"included_in_print_rate": 0,
		},
	)
	_apply_document_dimensions(row, doc)
	row.rate = None
	row.row_id = None
	row.dont_recompute_tax = 0

	_recalculate(doc)
	validate_marker_row_position(doc)
	validate_single_marker_row(doc)
	validate_basis_invariance(before, doc)

	tx_precision = doc.precision("grand_total")
	base_precision = doc.precision("base_grand_total")
	if q(doc.get("grand_total"), tx_precision) != q(expected_final, tx_precision):
		frappe.throw(
			_(
				"Special discount calculation did not produce the expected Grand Total "
				"({0} expected, {1} calculated)."
			).format(expected_final, doc.get("grand_total"))
		)

	row_amount_precision = int(row.precision("tax_amount"))
	if q(row.get("tax_amount"), row_amount_precision) != q(signed_amount, row_amount_precision):
		frappe.throw(_("Generated discount row amount does not match the calculated discount."))

	row_base_precision = int(row.precision("base_tax_amount_after_discount_amount"))
	row_base_amount = row.get("base_tax_amount_after_discount_amount")
	conversion_rate = as_decimal(doc.get("conversion_rate") or 1)
	expected_row_base = q(signed_amount * conversion_rate, row_base_precision)
	if q(row_base_amount, row_base_precision) != expected_row_base:
		frappe.throw(_("Generated discount row base amount does not match the native currency conversion."))
	# Native ERPNext derives base_grand_total from the converted transaction Grand
	# Total. Summing individually rounded base components can differ by one minor
	# unit in foreign currency (e.g. USD -> SAR at a non-trivial exchange rate).
	expected_base_final = q(expected_final * conversion_rate, base_precision)
	if q(doc.get("base_grand_total"), base_precision) != expected_base_final:
		frappe.throw(
			_("Special discount calculation did not produce the expected base Grand Total.")
		)
	unit = q(1, base_precision)
	base_component_delta = abs(
		q(doc.get("base_grand_total"), base_precision)
		- q(pre_base_total - q(row_base_amount, base_precision), base_precision)
	)
	if base_component_delta > unit:
		frappe.throw(
			_("Special discount base Grand Total does not reconcile with the generated discount row.")
		)

	doc.set("custom_discount_computed_amount", float(discount))
	doc.set("custom_discount_final_payable", float(q(doc.get("grand_total"), tx_precision)))
	_refresh_payment_schedule(doc)
