import frappe
from frappe import _
from frappe.utils import cint, flt

from .calculations import DISCOUNT_TYPES, as_decimal, quantize

MARKER_FIELD = "custom_is_purchase_invoice_discount"
CHECKBOX_FIELD = "custom_discount_without_tax_impact"
DESCRIPTION = "Purchase Invoice Special Discount"
APPROVED_ACCOUNT_FIELD = "custom_allow_purchase_invoice_discount"

FORBIDDEN_ACCOUNT_TYPES = {
	"Payable",
	"Receivable",
	"Tax",
	"Stock",
	"Stock Adjustment",
	"Cost of Goods Sold",
	"Expenses Included In Valuation",
	"Expenses Included In Asset Valuation",
	"Stock Received But Not Billed",
	"Asset Received But Not Billed",
	"Service Received But Not Billed",
	"Bank",
	"Cash",
	"Fixed Asset",
	"Capital Work in Progress",
	"Accumulated Depreciation",
	"Depreciation",
	"Equity",
	"Round Off",
	"Round Off for Opening",
	"Temporary",
}
ALLOWED_ACCOUNT_TYPES = {
	"",
	"Income Account",
	"Direct Income",
	"Indirect Income",
	"Expense Account",
	"Direct Expense",
	"Indirect Expense",
}
ALLOWED_ROOT_TYPES = {"Income", "Expense"}


def precision_for(doc, field, table=None):
	try:
		return int(doc.precision(field, table) if table else doc.precision(field))
	except Exception:
		return 2


def q(value, precision=2):
	return quantize(value, precision)


def validate_discount_account(
	account,
	company,
	*,
	doc=None,
	require_approval=True,
	allow_disabled=False,
	collision_accounts=None,
	credit_to=None,
):
	if doc is not None:
		company = doc.company
		credit_to = credit_to or doc.get("credit_to")
	if not account:
		frappe.throw(_("Discount Account is required when a special discount is applied."))

	meta = frappe.get_meta("Account")
	fields = ["company", "is_group", "disabled", "root_type", "report_type", "account_type", "account_currency"]
	has_approval_field = meta.has_field(APPROVED_ACCOUNT_FIELD)
	if has_approval_field:
		fields.append(APPROVED_ACCOUNT_FIELD)
	details = frappe.db.get_value("Account", account, fields, as_dict=True)
	if not details:
		frappe.throw(_("Discount Account {0} does not exist.").format(account))
	if details.company != company:
		frappe.throw(_("Discount Account must belong to the Purchase Invoice company."))
	if details.is_group:
		frappe.throw(_("Discount Account must be a leaf account, not an account group."))
	if details.disabled and not allow_disabled:
		frappe.throw(_("Discount Account {0} is disabled.").format(account))
	if details.root_type not in ALLOWED_ROOT_TYPES:
		frappe.throw(
			_(
				"Discount Account {0} must be an Income or Expense ledger account; "
				"Payable, Receivable, Tax, Asset and Equity accounts are not allowed."
			).format(account)
		)
	if details.account_type and (
		details.account_type in FORBIDDEN_ACCOUNT_TYPES or details.account_type not in ALLOWED_ACCOUNT_TYPES
	):
		frappe.throw(
			_(
				"Discount Account {0} has account type {1}, which is not allowed for the "
				"generated post-tax discount row."
			).format(account, details.account_type)
		)

	company_currency = frappe.get_cached_value("Company", company, "default_currency")
	account_currency = details.account_currency or company_currency
	if account_currency and company_currency and account_currency != company_currency:
		frappe.throw(
			_(
				"Discount Account {0} uses currency {1}, which is incompatible with the "
				"company currency {2}."
			).format(account, account_currency, company_currency)
		)

	if require_approval:
		if not has_approval_field:
			frappe.throw(
				_(
					"The Discount Account approval field {0} is missing. "
					"Run bench migrate to install the latest app schema before posting a discount."
				).format(APPROVED_ACCOUNT_FIELD)
			)
		if not cint(details.get(APPROVED_ACCOUNT_FIELD)):
			frappe.throw(
				_(
					"Discount Account {0} is not approved for post-tax purchase discounts. "
					"After finance approval, enable '{1}' on the Account."
				).format(account, _("Allow Post-Tax Purchase Discount"))
			)

	if credit_to and account == credit_to:
		frappe.throw(_("Discount Account cannot be the same as the Supplier Payable account."))

	for collision in collision_accounts or ():
		if collision and account == collision:
			frappe.throw(
				_(
					"Discount Account {0} is already used by an expense, tax or valuation row "
					"on this invoice. Select a dedicated discount account."
				).format(account)
			)
	return details


def validate_discount_inputs(doc):
	if doc.get("custom_discount_type") not in DISCOUNT_TYPES:
		frappe.throw(_("Discount Type must be Amount or Percentage."))

	try:
		if doc.get("custom_discount_type") == "Percentage":
			percent = as_decimal(doc.get("custom_discount_percentage"))
			if percent < 0:
				frappe.throw(_("Discount Percentage cannot be negative."))
			if percent > 100:
				frappe.throw(_("Discount Percentage cannot exceed 100."))
		else:
			amount = as_decimal(doc.get("custom_discount_amount"))
			if amount < 0:
				frappe.throw(_("Discount Amount cannot be negative."))
	except ValueError as exc:
		frappe.throw(str(exc))


def marker_rows(doc):
	return [row for row in (doc.get("taxes") or []) if row.get(MARKER_FIELD)]


def looks_like_generated_marker_row(row):
	"""Structural test for a generated row, without trusting description text."""
	return bool(
		row.get(MARKER_FIELD)
		and row.get("charge_type") == "Actual"
		and row.get("category") == "Total"
		and row.get("add_deduct_tax") == "Deduct"
		and not cint(row.get("included_in_print_rate"))
		and not row.get("row_id")
	)


def validate_single_marker_row(doc):
	rows = marker_rows(doc)
	if len(rows) > 1:
		frappe.throw(_("Only one generated special discount row is allowed."))
	return rows[0] if rows else None


def validate_marker_row_position(doc):
	row = validate_single_marker_row(doc)
	if not row:
		return None
	taxes = doc.get("taxes") or []
	if cint(row.idx) != len(taxes):
		frappe.throw(_("The generated special discount row must be the last tax row."))
	if not looks_like_generated_marker_row(row):
		frappe.throw(_("The generated special discount row has an invalid structure."))
	return row


def validate_supported_combinations(doc):
	native_discount = as_decimal(doc.get("discount_amount") or 0) or as_decimal(
		doc.get("additional_discount_percentage") or 0
	)
	if not native_discount:
		return
	apply_on = doc.get("apply_discount_on")
	if doc.get("is_cash_or_non_trade_discount") or apply_on != "Net Total":
		frappe.throw(
			_(
				"The post-tax purchase discount cannot be combined with a native Additional "
				"Discount applied on Grand Total or a non-trade/cash discount. "
				"Use Apply Discount On = Net Total or remove the native Additional Discount."
			)
		)


def _qrow(row, field, default_precision=2):
	if not row.meta.has_field(field):
		return None
	try:
		precision = int(row.precision(field))
	except Exception:
		precision = default_precision
	return q(row.get(field), precision)


def _tax_key(row):
	rate = row.get("rate")
	rate_precision = 6
	try:
		rate_precision = int(row.precision("rate"))
	except Exception:
		pass
	return (
		row.get("account_head"),
		row.get("charge_type"),
		row.get("add_deduct_tax"),
		row.get("category"),
		cint(row.get("row_id")),
		q(rate or 0, rate_precision),
		cint(row.get("included_in_print_rate")),
		cint(row.get("dont_recompute_tax")),
		row.get("cost_center"),
		row.get("project"),
	)


def tax_snapshot(doc):
	"""Snapshot non-marker tax rows in order, keyed by stable attributes.

	Description is deliberately not used as row identity. Values are exact at
	each row field's configured precision instead of a fixed 0.005 tolerance.
	"""
	result = []
	for row in doc.get("taxes") or []:
		if row.get(MARKER_FIELD):
			continue
		values = (
			_qrow(row, "tax_amount"),
			_qrow(row, "base_tax_amount"),
			_qrow(row, "tax_amount_after_discount_amount"),
			_qrow(row, "base_tax_amount_after_discount_amount"),
			_qrow(row, "net_amount"),
			_qrow(row, "base_net_amount"),
			_qrow(row, "total"),
			_qrow(row, "base_total"),
		)
		result.append((_tax_key(row), values))
	return result


def tax_snapshot_negated(snapshot):
	result = []
	for key, values in snapshot:
		result.append((key, tuple(-value if value is not None else None for value in values)))
	return result


ITEM_BASIS_FIELDS = (
	"qty",
	"rate",
	"base_rate",
	"net_rate",
	"base_net_rate",
	"amount",
	"base_amount",
	"net_amount",
	"base_net_amount",
	"discount_percentage",
	"discount_amount",
	"base_discount_amount",
	"taxable_value",
	"stock_qty",
	"conversion_factor",
)


def item_basis_snapshot(doc):
	result = []
	meta = frappe.get_meta("Purchase Invoice Item")
	for item in doc.get("items") or []:
		values = {}
		for field in ITEM_BASIS_FIELDS:
			if not meta.has_field(field):
				continue
			try:
				precision = int(item.precision(field))
			except Exception:
				precision = 2
			values[field] = q(item.get(field), precision)
		result.append(
			(
				(
					item.get("item_code"),
					item.get("purchase_invoice_item"),
					item.get("pr_detail"),
					item.get("po_detail"),
					item.get("uom"),
				),
				values,
			)
		)
	return result


def item_wise_tax_snapshot(doc):
	result = []
	for row in doc.get("_item_wise_tax_details") or []:
		item = row.get("item")
		tax = row.get("tax")
		if not item or not tax or tax.get(MARKER_FIELD):
			continue
		try:
			amount_precision = int(tax.precision("base_tax_amount"))
		except Exception:
			amount_precision = 2
		try:
			taxable_precision = int(tax.precision("base_net_amount"))
		except Exception:
			taxable_precision = 2
		try:
			rate_precision = int(tax.precision("rate"))
		except Exception:
			rate_precision = 6
		key = (
			item.get("item_code"),
			cint(item.get("idx")),
			tax.get("account_head"),
			tax.get("charge_type"),
			tax.get("add_deduct_tax"),
			tax.get("category"),
			cint(tax.get("row_id")),
			q(row.get("rate"), rate_precision),
		)
		result.append(
			(
				key,
				(
					q(row.get("amount"), amount_precision),
					q(row.get("taxable_amount"), taxable_precision),
				),
			)
		)
	return result


def document_basis_snapshot(doc):
	return {
		"taxes": tax_snapshot(doc),
		"items": item_basis_snapshot(doc),
		"item_wise_tax_details": item_wise_tax_snapshot(doc),
	}


def _compare_sequences(before, after, label, throw_message):
	if len(before) != len(after):
		frappe.throw(
			_("{0} changed from {1} rows to {2} rows. {3}").format(
				label, len(before), len(after), throw_message
			)
		)
	for index, ((old_key, old_values), (new_key, new_values)) in enumerate(zip(before, after), start=1):
		if old_key != new_key:
			frappe.throw(
				_("{0} row {1} identity/order changed. {2}").format(label, index, throw_message)
			)
		if old_values != new_values:
			frappe.throw(
				_("{0} row {1} values changed from {2} to {3}. {4}").format(
					label, index, old_values, new_values, throw_message
				)
			)


def validate_basis_invariance(before, doc):
	message = _(
		"The post-tax discount must not add, remove, reorder or change non-discount "
		"tax rows, item net values or item-wise tax details."
	)
	_compare_sequences(before["taxes"], tax_snapshot(doc), _("Purchase Taxes and Charges"), message)
	_compare_sequences(before["items"], item_basis_snapshot(doc), _("Purchase Invoice Item"), message)
	_compare_sequences(
		before["item_wise_tax_details"],
		item_wise_tax_snapshot(doc),
		_("Item Wise Tax Detail"),
		message,
	)


def validate_tax_invariance(before, doc, before_items=None, before_item_details=None):
	"""Backward-compatible wrapper around the full basis invariant."""
	message = _(
		"The post-tax discount must not add, remove, reorder or change non-discount tax rows."
	)
	if isinstance(before, dict) and "taxes" in before:
		validate_basis_invariance(before, doc)
		return
	_compare_sequences(before, tax_snapshot(doc), _("Purchase Taxes and Charges"), message)
	if before_items is not None:
		_compare_sequences(before_items, item_basis_snapshot(doc), _("Purchase Invoice Item"), message)
	if before_item_details is not None:
		_compare_sequences(
			before_item_details, item_wise_tax_snapshot(doc), _("Item Wise Tax Detail"), message
		)
