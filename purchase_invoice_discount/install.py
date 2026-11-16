import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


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
	}


def ensure_custom_fields():
	# update=False preserves any site-specific layout or label changes.
	create_custom_fields(get_custom_fields(), update=False)
	# The generated row marker must survive copy_doc() so returns, amendments
	# and duplicate documents can remove and rebuild exactly one generated row.
	marker = f"Purchase Taxes and Charges-{MARKER_FIELD}"
	if frappe.db.exists("Custom Field", marker):
		if frappe.db.get_value("Custom Field", marker, "no_copy"):
			frappe.db.set_value("Custom Field", marker, "no_copy", 0)
	frappe.clear_cache(doctype="Purchase Invoice")
	frappe.clear_cache(doctype="Purchase Taxes and Charges")


def after_install():
	ensure_custom_fields()


def after_migrate():
	ensure_custom_fields()
