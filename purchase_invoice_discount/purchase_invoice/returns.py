import frappe
from frappe import _
from frappe.utils import cint

from .calculations import DISCOUNT_TYPES, as_decimal, compute_discount, quantize
from .validations import (
	CHECKBOX_FIELD,
	DESCRIPTION,
	MARKER_FIELD,
	item_basis_snapshot,
	item_wise_tax_snapshot,
	looks_like_generated_marker_row,
	q,
	tax_snapshot,
	tax_snapshot_negated,
	validate_basis_invariance,
	validate_marker_row_position,
	validate_supported_combinations,
)


def _throw(message):
	frappe.throw(_(message))


def _dimension_fields(row):
	fields = {"cost_center", "project"}
	try:
		for row_dim in frappe.get_all("Accounting Dimension", fields=["fieldname"]):
			if row_dim.get("fieldname"):
				fields.add(row_dim.fieldname)
	except Exception:
		pass
	return {field for field in fields if row.meta.has_field(field)}


def _extract_dimensions(row):
	return {field: row.get(field) for field in _dimension_fields(row) if row.get(field)}


def _apply_dimensions(target, values):
	for field, value in (values or {}).items():
		if target.meta.has_field(field):
			target.set(field, value)


def _row_precision(row, field):
	try:
		return int(row.precision(field))
	except Exception:
		return 2


def _lock_source(source_name):
	frappe.db.sql("select name from `tabPurchase Invoice` where name=%s for update", source_name)


def _submitted_siblings(source_name, exclude_name=None):
	return frappe.db.sql(
		"""
		select name from `tabPurchase Invoice`
		where return_against=%s and is_return=1 and docstatus=1 and name != %s
		for update
		""",
		(source_name, exclude_name or ""),
		as_dict=True,
	)


def _validate_source_account(account, company, source_name):
	details = frappe.db.get_value(
		"Account", account, ["company", "is_group"], as_dict=True
	)
	if not details:
		_throw("Original invoice {0} has a missing Discount Account {1}.").format(source_name, account)
	if details.company != company:
		_throw("Original invoice {0} Discount Account belongs to a different company.").format(source_name)
	if details.is_group:
		_throw("Original invoice {0} Discount Account is not a leaf account.").format(source_name)


def _source_discount_info(source):
	"""Validate and return posted discount info from the submitted source invoice.

	Returns None when the source has no posted special discount. Any partially
	written, stale or inconsistent source record fails closed.
	"""
	markers = [row for row in (source.get("taxes") or []) if row.get(MARKER_FIELD)]
	checkbox = bool(source.get(CHECKBOX_FIELD))
	computed = as_decimal(source.get("custom_discount_computed_amount") or 0)

	if not markers:
		if checkbox and computed:
			_throw(
				"Original invoice {0} has special-discount fields but no generated discount row; "
				"Finance review is required before creating a return."
			).format(source.name)
		return None

	if not checkbox:
		_throw(
			"Original invoice {0} has a generated discount row while the feature checkbox is off; "
			"Finance review is required."
		).format(source.name)
	if len(markers) > 1:
		_throw(
			"Original invoice {0} has multiple generated discount rows; Finance review is required."
		).format(source.name)

	row = markers[0]
	if not looks_like_generated_marker_row(row):
		_throw(
			"Original invoice {0} generated discount row has an invalid structure; "
			"Finance review is required."
		).format(source.name)
	if cint(row.idx) != len(source.get("taxes") or []):
		_throw(
			"Original invoice {0} generated discount row is not the last tax row; "
			"Finance review is required."
		).format(source.name)

	tx_precision = _row_precision(row, "tax_amount")
	base_precision = _row_precision(row, "base_tax_amount_after_discount_amount")
	amount = q(row.get("tax_amount"), tx_precision)
	if amount <= 0:
		_throw(
			"Original invoice {0} has a non-positive posted discount amount; "
			"Finance review is required."
		).format(source.name)
	base_amount = q(row.get("base_tax_amount_after_discount_amount"), base_precision)
	if base_amount <= 0:
		_throw(
			"Original invoice {0} has a non-positive base discount amount; "
			"Finance review is required."
		).format(source.name)
	if q(computed, tx_precision) != amount:
		_throw(
			"Original invoice {0} stored discount amount does not agree with its generated row; "
			"Finance review is required."
		).format(source.name)
	account = source.get("custom_discount_account")
	if not account or account != row.get("account_head"):
		_throw(
			"Original invoice {0} Discount Account does not agree with its generated row; "
			"Finance review is required."
		).format(source.name)
	_validate_source_account(account, source.company, source.name)

	discount_type = source.get("custom_discount_type")
	if discount_type not in DISCOUNT_TYPES:
		_throw(
			"Original invoice {0} has an invalid Discount Type; Finance review is required."
		).format(source.name)

	source_grand = q(source.get("grand_total"), source.precision("grand_total"))
	source_base_grand = q(source.get("base_grand_total"), source.precision("base_grand_total"))
	if q(source.get("custom_discount_final_payable"), source.precision("grand_total")) != source_grand:
		_throw(
			"Original invoice {0} Final Payable does not agree with its posted Grand Total; "
			"Finance review is required."
		).format(source.name)

	try:
		if discount_type == "Amount":
			if q(source.get("custom_discount_amount"), tx_precision) != amount:
				_throw(
					"Original invoice {0} fixed discount input does not agree with its generated row; "
					"Finance review is required."
				).format(source.name)
		else:
			pre_total = source_grand + amount
			expected_discount, _, _ = compute_discount(
				pre_total,
				"Percentage",
				percentage=source.get("custom_discount_percentage"),
				precision=tx_precision,
			)
			if q(expected_discount, tx_precision) != amount:
				_throw(
					"Original invoice {0} percentage discount input does not agree with its generated row; "
					"Finance review is required."
				).format(source.name)
	except ValueError as exc:
		_throw("Original invoice {0} discount record is invalid: {1}").format(source.name, exc)

	if source_grand - amount < 0 and source_base_grand - base_amount < 0:
		_throw(
			"Original invoice {0} totals are inconsistent with its generated discount row."
		).format(source.name)

	return {
		"amount": amount,
		"base_amount": base_amount,
		"account": account,
		"discount_type": discount_type,
		"row": row,
		"dimensions": _extract_dimensions(row),
		"source_pre_grand_total": source_grand + amount,
		"source_pre_base_grand_total": source_base_grand + base_amount,
	}


def _validate_basic_source(doc, source):
	if source.docstatus != 1:
		_throw("The original Purchase Invoice {0} must be submitted.").format(source.name)
	if source.get("is_return"):
		_throw("A return cannot be created against another return ({0}).").format(source.name)
	if source.get("return_against"):
		_throw("The original Purchase Invoice {0} must not itself be linked to another return.").format(
			source.name
		)
	if source.company != doc.company:
		_throw("The return must belong to the same company as the original invoice.")
	if source.supplier != doc.supplier:
		_throw("The return must belong to the same supplier as the original invoice.")
	if source.get("currency") != doc.get("currency"):
		_throw("The return currency must match the original invoice currency.")
	if (source.get("credit_to") or "") != (doc.get("credit_to") or ""):
		_throw("The return Supplier Payable account must match the original invoice.")
	rate_precision = max(6, _row_precision(doc, "conversion_rate"))
	if q(source.get("conversion_rate"), rate_precision) != q(doc.get("conversion_rate"), rate_precision):
		_throw("The return exchange rate must match the original invoice exchange rate.")


def _return_line_pairs(doc, source):
	"""Map every return line to a unique source line using the pinned mapping."""
	source_items = {row.name: row for row in (source.get("items") or []) if row.get("name")}
	if not source_items:
		_throw("The original Purchase Invoice has no item rows to reverse.")

	has_ref_field = frappe.get_meta("Purchase Invoice Item").has_field("purchase_invoice_item")
	used_refs = set()
	pairs = []

	if has_ref_field and all(row.get("purchase_invoice_item") for row in (doc.get("items") or [])):
		if len(doc.get("items") or []) != len(source_items):
			_throw(
				"Partial returns against a discounted Purchase Invoice are not supported. "
				"Create a full return covering every original item, or contact Finance."
			)
		for ret in doc.items:
			ref = ret.get("purchase_invoice_item")
			if ref not in source_items:
				_throw(
					"Return row {0} does not reference an item row of the original invoice."
				).format(ret.idx)
			if ref in used_refs:
				_throw(
					"Return row {0} references an original item row that is already covered by another return row."
				).format(ret.idx)
			used_refs.add(ref)
			pairs.append((source_items[ref], ret))
	else:
		# Compatibility fallback for older branches where the mapper does not copy the
		# child-row reference: only unambiguous unique item codes are accepted.
		source_by_code = {}
		for row in source_items.values():
			source_by_code.setdefault(row.item_code, []).append(row)
		return_by_code = {}
		for row in doc.get("items") or []:
			return_by_code.setdefault(row.item_code, []).append(row)
		if any(len(rows) > 1 for rows in source_by_code.values()) or any(
			len(rows) > 1 for rows in return_by_code.values()
		):
			_throw(
				"Duplicate item codes require linked return item references; "
				"this return cannot be matched safely to the original invoice."
			)
		if set(source_by_code) != set(return_by_code):
			_throw(
				"Partial returns against a discounted Purchase Invoice are not supported. "
				"Create a full return covering every original item, or contact Finance."
			)
		for code, src_rows in source_by_code.items():
			pairs.append((src_rows[0], return_by_code[code][0]))

	if len(pairs) != len(source_items):
		_throw(
			"Full return coverage is required for a discounted Purchase Invoice. "
			"Every original item row must be returned exactly once."
		)

	for src, ret in pairs:
		if src.item_code != ret.item_code:
			_throw("Return row {0} item does not match the original item row.").format(ret.idx)
		qty_precision = _row_precision(ret, "qty")
		if q(ret.get("qty"), qty_precision) != -q(src.get("qty"), qty_precision):
			_throw(
				"Partial returns against a discounted Purchase Invoice are not supported "
				"(row {0} quantity differs from the original)."
			).format(ret.idx)
		rate_precision = _row_precision(ret, "rate")
		if q(ret.get("rate"), rate_precision) != q(src.get("rate"), rate_precision):
			_throw(
				"Return row {0} rate does not match the original invoice rate; "
				"Finance review is required."
			).format(ret.idx)
		if (ret.get("uom") or "") != (src.get("uom") or ""):
			_throw("Return row {0} UOM does not match the original item row.").format(ret.idx)
		cf_precision = max(6, _row_precision(ret, "conversion_factor"))
		if q(ret.get("conversion_factor"), cf_precision) != q(src.get("conversion_factor"), cf_precision):
			_throw("Return row {0} UOM conversion does not match the original item row.").format(ret.idx)
	return pairs


def _assert_sequence_equal(expected, actual, label):
	if len(expected) != len(actual):
		_throw(
			"{0} do not match the original invoice ({1} expected rows, {2} found). "
			"Finance review is required."
		).format(label, len(expected), len(actual))
	for index, ((exp_key, exp_values), (act_key, act_values)) in enumerate(
		zip(expected, actual), start=1
	):
		if exp_key != act_key:
			_throw(
				"{0} row {1} does not match the original invoice; Finance review is required."
			).format(label, index)
		if exp_values != act_values:
			_throw(
				"{0} row {1} values differ from the original invoice reversal; "
				"Finance review is required."
			).format(label, index)


SIGNED_RETURN_ITEM_FIELDS = {
	"qty",
	"stock_qty",
	"amount",
	"base_amount",
	"net_amount",
	"base_net_amount",
	"taxable_value",
	"discount_amount",
	"base_discount_amount",
}
SAME_SIGN_RETURN_ITEM_FIELDS = {
	"rate",
	"base_rate",
	"net_rate",
	"base_net_rate",
	"discount_percentage",
	"conversion_factor",
}


def _assert_return_baseline_matches_source(doc, source, pairs, info):
	# A posted document loaded from the database has no in-memory item-wise tax
	# detail. Recompute it in memory only so the return baseline can be compared
	# against the source's item-wise tax output.
	if not source.get("_item_wise_tax_details"):
		source.calculate_taxes_and_totals()

	# Tax rows: baseline must be the exact negation of the source's other tax rows.
	expected_taxes = tax_snapshot_negated(tax_snapshot(source))
	_assert_sequence_equal(expected_taxes, tax_snapshot(doc), _("Purchase Taxes and Charges"))

	# Item-wise tax detail: baseline must be the exact negation of source tax detail
	# for all non-discount rows.
	_assert_sequence_equal(
		tax_snapshot_negated(item_wise_tax_snapshot(source)),
		item_wise_tax_snapshot(doc),
		_("Item Wise Tax Detail"),
	)

	# Item basis: mapped source rows vs return rows before adding the discount row.
	source_items = {row.name: row for row in (source.get("items") or [])}
	return_items = {row.get("purchase_invoice_item"): row for row in (doc.get("items") or [])}
	for src, ret in pairs:
		source_row = source_items.get(src.name) or src
		return_row = return_items.get(src.name) or ret
		for field in SIGNED_RETURN_ITEM_FIELDS:
			if not return_row.meta.has_field(field) or not source_row.meta.has_field(field):
				continue
			precision = _row_precision(return_row, field)
			if q(return_row.get(field), precision) != -q(source_row.get(field), precision):
				_throw(
					"Return row {0} {1} does not equal the negation of the original item row; "
					"partial or changed returns are not supported."
				).format(return_row.idx, field)
		for field in SAME_SIGN_RETURN_ITEM_FIELDS:
			if not return_row.meta.has_field(field) or not source_row.meta.has_field(field):
				continue
			precision = _row_precision(return_row, field)
			if q(return_row.get(field), precision) != q(source_row.get(field), precision):
				_throw(
					"Return row {0} {1} does not match the original item row; Finance review is required."
				).format(return_row.idx, field)

	expected_tx = -info["source_pre_grand_total"]
	expected_base = -info["source_pre_base_grand_total"]
	if q(doc.get("grand_total"), doc.precision("grand_total")) != q(
		expected_tx, doc.precision("grand_total")
	):
		_throw(
			"Return totals before discount reversal do not match the original invoice; "
			"partial or changed returns are not supported."
		)
	if q(doc.get("base_grand_total"), doc.precision("base_grand_total")) != q(
		expected_base, doc.precision("base_grand_total")
	):
		_throw(
			"Return base totals before discount reversal do not match the original invoice; "
			"partial or changed returns are not supported."
		)


def _append_return_discount_row(doc, source, info):
	amount = info["amount"]
	row = doc.append(
		"taxes",
		{
			"charge_type": "Actual",
			"category": "Total",
			"add_deduct_tax": "Deduct",
			"account_head": info["account"],
			"description": DESCRIPTION,
			"tax_amount": float(-amount),
			"cost_center": info["dimensions"].get("cost_center")
			or source.get("cost_center")
			or _default_cost_center(doc),
			MARKER_FIELD: 1,
			"included_in_print_rate": 0,
		},
	)
	_apply_dimensions(row, info["dimensions"])
	row.rate = None
	row.row_id = None
	row.dont_recompute_tax = 0
	return row


def _default_cost_center(doc):
	if doc.get("cost_center"):
		return doc.cost_center
	return frappe.get_cached_value("Company", doc.company, "cost_center")


def _cleanup_stale_non_discount_source_fields(doc, source):
	"""Allow stale mapper copies only when they exactly match a non-discounted source."""
	if marker_rows := [row for row in (doc.get("taxes") or []) if row.get(MARKER_FIELD)]:
		_throw(
			"A special discount row cannot be applied to a return whose original invoice "
			"has no posted special discount."
		)
	active = bool(doc.get(CHECKBOX_FIELD)) or bool(as_decimal(doc.get("custom_discount_computed_amount") or 0))
	if not active:
		return
	fields = (
		CHECKBOX_FIELD,
		"custom_discount_type",
		"custom_discount_amount",
		"custom_discount_percentage",
		"custom_discount_computed_amount",
		"custom_discount_account",
	)
	for field in fields:
		if (doc.get(field) or 0) != (source.get(field) or 0):
			_throw(
				"Special-discount values cannot be injected into a return whose original invoice "
				"has no posted special discount. Remove the special-discount values."
			)
	# Stale values copied verbatim from a non-discounted source: clear them.
	doc.set(CHECKBOX_FIELD, 0)
	doc.set("custom_discount_amount", 0)
	doc.set("custom_discount_percentage", 0)
	doc.set("custom_discount_computed_amount", 0)
	doc.set("custom_discount_final_payable", 0)
	doc.set("custom_discount_account", None)


def process_return(doc, marker_rows, remove_marker_rows, recalculate):
	"""Handle app behavior for returns. Returns True when native no-op should continue."""
	if not doc.get("return_against"):
		active = (
			bool(marker_rows)
			or bool(doc.get(CHECKBOX_FIELD))
			or bool(as_decimal(doc.get("custom_discount_computed_amount") or 0))
			or bool(as_decimal(doc.get("custom_discount_amount") or 0))
			or bool(as_decimal(doc.get("custom_discount_percentage") or 0))
		)
		if active:
			_throw(
				"Post-tax purchase discount cannot be applied to a standalone return. "
				"Create a Debit Note against the original Purchase Invoice instead."
			)
		return True

	source_name = doc.get("return_against")
	if not frappe.db.exists("Purchase Invoice", source_name):
		_throw("Original Purchase Invoice {0} does not exist.").format(source_name)

	_lock_source(source_name)
	source = frappe.get_doc("Purchase Invoice", source_name)
	_validate_basic_source(doc, source)
	validate_supported_combinations(doc)

	info = _source_discount_info(source)
	if not info:
		_cleanup_stale_non_discount_source_fields(doc, source)
		return True

	# Serialize duplicate/concurrent full reversals on the submitted source invoice.
	siblings = _submitted_siblings(source_name, exclude_name=doc.name)
	if siblings:
		_throw(
			"A submitted return ({0}) already reverses this discounted Purchase Invoice. "
			"Duplicate full reversal is not allowed; cancel or amend the existing return instead."
		).format(siblings[0].name)

	pairs = _return_line_pairs(doc, source)

	# Ignore any return-side copied/tampered custom values and use the submitted source.
	doc.set(CHECKBOX_FIELD, 1)
	doc.set("custom_discount_type", info["discount_type"])
	if info["discount_type"] == "Amount":
		doc.set("custom_discount_amount", float(info["amount"]))
		doc.set("custom_discount_percentage", 0)
	else:
		doc.set("custom_discount_amount", 0)
		doc.set("custom_discount_percentage", source.get("custom_discount_percentage"))
	doc.set("custom_discount_account", info["account"])
	doc.set("custom_discount_computed_amount", float(info["amount"]))

	remove_marker_rows()
	recalculate(doc)

	_assert_return_baseline_matches_source(doc, source, pairs, info)
	before = {
		"taxes": tax_snapshot(doc),
		"items": item_basis_snapshot(doc),
		"item_wise_tax_details": item_wise_tax_snapshot(doc),
	}
	row = _append_return_discount_row(doc, source, info)
	recalculate(doc)

	validate_marker_row_position(doc)
	validate_basis_invariance(before, doc)

	replace_precision = doc.precision("grand_total")
	base_precision = doc.precision("base_grand_total")
	expected_grand = -q(source.get("grand_total"), source.precision("grand_total"))
	expected_base = -q(source.get("base_grand_total"), source.precision("base_grand_total"))
	if q(doc.get("grand_total"), replace_precision) != q(expected_grand, replace_precision):
		_throw(
			"Return Grand Total did not fully reverse the original invoice "
			"({0} expected, {1} calculated)."
		).format(expected_grand, doc.get("grand_total"))
	if q(doc.get("base_grand_total"), base_precision) != q(expected_base, base_precision):
		_throw(
			"Return base Grand Total did not fully reverse the original invoice "
			"({0} expected, {1} calculated)."
		).format(expected_base, doc.get("base_grand_total"))

	row_amount_precision = _row_precision(row, "tax_amount")
	if q(row.get("tax_amount"), row_amount_precision) != -q(
		info["amount"], row_amount_precision
	):
		_throw("Generated return discount row amount is not the exact source discount reversal.")
	row_base_precision = _row_precision(row, "base_tax_amount_after_discount_amount")
	if q(row.get("base_tax_amount_after_discount_amount"), row_base_precision) != -q(
		info["base_amount"], row_base_precision
	):
		_throw("Generated return discount row base amount is not the exact source discount reversal.")

	doc.set("custom_discount_computed_amount", float(info["amount"]))
	doc.set("custom_discount_final_payable", float(q(doc.get("grand_total"), replace_precision)))
	return False
