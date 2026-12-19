app_name = "purchase_invoice_discount"
app_title = "Purchase Invoice Discount"
app_publisher = "Saudi BNPL"
app_description = "Post-tax purchase discount that leaves VAT and item values unchanged"
app_email = "admin@example.com"
app_license = "MIT"

required_apps = ["erpnext"]

doctype_js = {
	"Purchase Invoice": "public/js/purchase_invoice.js",
}

doc_events = {
	"Purchase Invoice": {
		"before_validate": "purchase_invoice_discount.purchase_invoice.events.on_before_validate",
		"validate": "purchase_invoice_discount.purchase_invoice.events.on_validate",
		"before_submit": "purchase_invoice_discount.purchase_invoice.events.on_before_submit",
		"before_update_after_submit": "purchase_invoice_discount.purchase_invoice.events.on_before_update_after_submit",
		"on_update_after_submit": "purchase_invoice_discount.purchase_invoice.events.on_update_after_submit",
	},
}

after_install = "purchase_invoice_discount.install.after_install"
after_migrate = "purchase_invoice_discount.install.after_migrate"
