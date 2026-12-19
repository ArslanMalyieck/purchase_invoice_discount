import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from .purchase_invoice.validations import APPROVED_ACCOUNT_FIELD

CHECKBOX_FIELD = "custom_discount_without_tax_impact"
MARKER_FIELD = "custom_is_purchase_invoice_discount"


def get_custom_fields():
	return {
		"Purchase Invoice": [
			{
				"fieldname": CHECKBOX_FIELD,
				"fieldtype": "Check",
				"label": "Discount Without Tax Impact",
				"default": "0",
				"insert_after": "discount_amount",
				"description": "Apply a commercial discount after tax. VAT and item net amounts stay unchanged.",
			},
			{
				"fieldname": "custom_discount_section",
				"fieldtype": "Section Break",
				"label": "Post-Tax Discount",
				"insert_after": CHECKBOX_FIELD,
				"depends_on": f"eval:doc.{CHECKBOX_FIELD}",
			},
			{
				"fieldname": "custom_discount_type",
				"fieldtype": "Select",
				"label": "Discount Type",
				"options": "Amount\nPercentage",
				"default": "Amount",
				"insert_after": "custom_discount_section",
				"depends_on": f"eval:doc.{CHECKBOX_FIELD}",
				"reqd": 1,
			},
			{
				"fieldname": "custom_discount_percentage",
				"fieldtype": "Percent",
				"label": "Discount Percentage",
				"insert_after": "custom_discount_type",
				"depends_on": f'eval:doc.{CHECKBOX_FIELD} && doc.custom_discount_type=="Percentage"',
			},
			{
				"fieldname": "custom_discount_amount",
				"fieldtype": "Currency",
				"label": "Discount Amount",
				"options": "currency",
				"insert_after": "custom_discount_percentage",
				"depends_on": f'eval:doc.{CHECKBOX_FIELD} && doc.custom_discount_type=="Amount"',
			},
			{
				"fieldname": "custom_discount_computed_amount",
				"fieldtype": "Currency",
				"label": "Special Discount Amount",
				"options": "currency",
				"insert_after": "custom_discount_amount",
				"depends_on": f"eval:doc.{CHECKBOX_FIELD}",
				"read_only": 1,
			},
			{
				"fieldname": "custom_discount_account",
				"fieldtype": "Link",
				"label": "Discount Account",
				"options": "Account",
				"insert_after": "custom_discount_computed_amount",
				"depends_on": f"eval:doc.{CHECKBOX_FIELD}",
			},
			{
				"fieldname": "custom_discount_final_payable",
				"fieldtype": "Currency",
				"label": "Final Payable",
				"options": "currency",
				"insert_after": "custom_discount_account",
				"depends_on": f"eval:doc.{CHECKBOX_FIELD}",
				"read_only": 1,
			},
		],
		"Purchase Taxes and Charges": [
			{
				"fieldname": MARKER_FIELD,
				"fieldtype": "Check",
				"label": "Purchase Invoice Special Discount Row",
				"default": "0",
				"insert_after": "description",
				"hidden": 1,
				"read_only": 1,
				"print_hide": 1,
			},
		],
		"Account": [
			{
				"fieldname": APPROVED_ACCOUNT_FIELD,
				"fieldtype": "Check",
				"label": "Allow Post-Tax Purchase Discount",
				"default": "0",
				"insert_after": "account_type",
				"description": (
					"Finance-approved account allowed to receive the generated post-tax "
					"Purchase Invoice discount row. Only dedicated income/expense discount "
					"ledger accounts should be enabled."
				),
			},
		],
	}


def _validate_no_field_conflicts():
	for doctype, fields in get_custom_fields().items():
		meta = frappe.get_meta(doctype)
		for desired in fields:
			fieldname = desired["fieldname"]
			custom_name = f"{doctype}-{fieldname}"
			if frappe.db.exists("Custom Field", custom_name):
				existing = frappe.db.get_value(
					"Custom Field", custom_name, ["fieldtype", "options"], as_dict=True
				)
				if existing.fieldtype != desired["fieldtype"]:
					frappe.throw(
						_(
							"Custom Field {0} already exists with field type {1}, but this app "
							"requires {2}. Resolve the conflicting customization before migrating."
						).format(custom_name, existing.fieldtype, desired["fieldtype"])
					)
				if desired["fieldtype"] in ("Link", "Select"):
					if (existing.options or "") != (desired.get("options") or ""):
						frappe.throw(
							_(
								"Custom Field {0} already exists with options {1}, but this app "
								"requires {2}. Resolve the conflicting customization before migrating."
							).format(custom_name, existing.options or "", desired.get("options") or "")
						)
			elif meta.has_field(fieldname):
				frappe.throw(
					_(
						"Field {0} already exists on {1} as a non-app field. Rename or remove it "
						"before installing purchase_invoice_discount."
					).format(fieldname, doctype)
				)


def ensure_custom_fields():
	_validate_no_field_conflicts()
	# update=False preserves any site-specific layout or label changes while
	# creating fields that are missing after an upgrade.
	create_custom_fields(get_custom_fields(), update=False)
	# The generated row marker must survive copy_doc() so returns, amendments
	# and duplicate documents can remove and rebuild exactly one generated row.
	marker = f"Purchase Taxes and Charges-{MARKER_FIELD}"
	if frappe.db.exists("Custom Field", marker):
		if frappe.db.get_value("Custom Field", marker, "no_copy"):
			frappe.db.set_value("Custom Field", marker, "no_copy", 0)
	frappe.clear_cache(doctype="Purchase Invoice")
	frappe.clear_cache(doctype="Purchase Taxes and Charges")
	frappe.clear_cache(doctype="Account")


def after_install():
	ensure_custom_fields()


def after_migrate():
	ensure_custom_fields()
