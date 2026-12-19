"""Deterministic, disposable-site fixtures for purchase_invoice_discount tests.

No fixture depends on live company names, a pre-existing chart of accounts,
or a skipped test. If a mandatory fixture cannot be created, tests fail.
"""

from datetime import date, timedelta

import frappe
from frappe.utils import today

COMPANY = "PID Test Company A"
COMPANY_ABBR = "PIDA"
COMPANY_CURRENCY = "AED"
COMPANY_COUNTRY = "United Arab Emirates"

SECOND_COMPANY = "PID Test Company B"
SECOND_ABBR = "PIDB"
SECOND_CURRENCY = "SAR"
SECOND_COUNTRY = "Saudi Arabia"

SUPPLIER = "PID Test Supplier"
SERVICE_ITEM = "PID-TEST-SERVICE"
STOCK_ITEM = "PID-TEST-STOCK"
WAREHOUSE = "Stores - PIDA"
SECOND_WAREHOUSE = "Stores - PIDB"
ITEM_GROUP = "PID Test Items"
SUPPLIER_GROUP = "PID Test Suppliers"
UOM = "Nos"
PAYMENT_TERM_30 = "PID 30 Days"
PAYMENT_TERM_60 = "PID 60 Days"
PAYMENT_TEMPLATE = "PID 50-50"


def _ensure_warehouse_type():
	if not frappe.db.exists("Warehouse Type", "Transit"):
		frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)


def _ensure_groups():
	if not frappe.db.exists("Item Group", "All Item Groups"):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": "All Item Groups",
				"is_group": 1,
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("Item Group", ITEM_GROUP):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": ITEM_GROUP,
				"parent_item_group": "All Item Groups",
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("Supplier Group", "All Supplier Groups"):
		frappe.get_doc(
			{
				"doctype": "Supplier Group",
				"supplier_group_name": "All Supplier Groups",
				"is_group": 1,
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("Supplier Group", SUPPLIER_GROUP):
		frappe.get_doc(
			{
				"doctype": "Supplier Group",
				"supplier_group_name": SUPPLIER_GROUP,
				"parent_supplier_group": "All Supplier Groups",
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("UOM", UOM):
		frappe.get_doc({"doctype": "UOM", "uom_name": UOM}).insert(ignore_permissions=True)
	for party_type in ("Supplier", "Customer", "Employee"):
		if not frappe.db.exists("Party Type", party_type):
			frappe.get_doc({"doctype": "Party Type", "party_type": party_type}).insert(
				ignore_permissions=True
			)


def _ensure_fiscal_year():
	year = date.today().year
	if frappe.db.exists("Fiscal Year", str(year)):
		return
	if frappe.db.exists(
		"Fiscal Year",
		{"year_start_date": ["<=", today()], "year_end_date": [">=", today()]},
	):
		return
	frappe.get_doc(
		{
			"doctype": "Fiscal Year",
			"year": str(year),
			"year_start_date": f"{year}-01-01",
			"year_end_date": f"{year}-12-31",
		}
	).insert(ignore_permissions=True)


def _ensure_company(name, abbr, country, currency):
	if not frappe.db.exists("Company", name):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": name,
				"abbr": abbr,
				"country": country,
				"default_currency": currency,
				"chart_of_accounts": "Standard",
				"create_chart_of_accounts_based_on": "Standard Template",
			}
		).insert(ignore_permissions=True)


def _parent_group(company, root_type, preferred_terms=()):
	rows = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 1, "root_type": root_type},
		fields=["name"],
		order_by="lft asc",
	)
	names = [row.name for row in rows]
	for term in preferred_terms:
		for name in names:
			if term in name:
				return name
	if not names:
		raise RuntimeError(f"No group Account found for {company} / {root_type}")
	return names[0]


def _ensure_account(company, abbr, account_name, parent, account_type, root_type, approved=False):
	existing = frappe.db.get_value(
		"Account", {"company": company, "account_name": account_name}, "name"
	)
	if existing:
		if approved and not frappe.db.get_value("Account", existing, "custom_allow_purchase_invoice_discount"):
			frappe.db.set_value("Account", existing, "custom_allow_purchase_invoice_discount", 1)
		return existing
	doc = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": account_name,
			"company": company,
			"parent_account": parent,
			"is_group": 0,
			"account_type": account_type,
			"root_type": root_type,
			"account_currency": frappe.get_cached_value("Company", company, "default_currency"),
			"custom_allow_purchase_invoice_discount": 1 if approved else 0,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _ensure_company_accounts(company, abbr):
	income_parent = _parent_group(company, "Income", ("Indirect Income", "Income"))
	expense_parent = _parent_group(company, "Expense", ("Direct Expenses", "Expenses"))
	bank_parent = _parent_group(company, "Asset", ("Bank Accounts", "Cash In Hand", "Current Assets"))
	_ensure_account(
		company, abbr, "PID Discount Received", income_parent, "Indirect Income", "Income", approved=True
	)
	_ensure_account(
		company, abbr, "PID Discount Received 2", income_parent, "Indirect Income", "Income", approved=True
	)
	_ensure_account(
		company, abbr, "PID Purchase Expense", expense_parent, "Expense Account", "Expense", approved=False
	)
	_ensure_account(
		company, abbr, "PID Ordinary Rebate", expense_parent, "Expense Account", "Expense", approved=False
	)
	tax_parent = _parent_group(company, "Liability", ("Duties and Taxes", "Current Liabilities"))
	_ensure_account(company, abbr, "PID Input VAT", tax_parent, "Tax", "Liability", approved=False)
	_ensure_account(company, abbr, "PID Bank", bank_parent, "Bank", "Asset", approved=False)

	group_cc = frappe.db.get_value(
		"Cost Center", {"company": company, "is_group": 1}, "name"
	)
	if group_cc and not frappe.db.exists("Cost Center", {"company": company, "cost_center_name": "PID Alt Cost Center"}):
		frappe.get_doc(
			{
				"doctype": "Cost Center",
				"cost_center_name": "PID Alt Cost Center",
				"company": company,
				"is_group": 0,
				"parent_cost_center": group_cc,
			}
		).insert(ignore_permissions=True)


def _first_leaf(doctype, company=None, **filters):
	query = {"is_group": 0, **filters}
	if company:
		query["company"] = company
	name = frappe.db.get_value(doctype, query, "name")
	if not name:
		raise RuntimeError(f"Missing fixture {doctype} {query}")
	return name


def _ensure_supplier_items_terms():
	if not frappe.db.exists("Supplier", SUPPLIER):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": SUPPLIER,
				"supplier_group": SUPPLIER_GROUP,
				"supplier_type": "Company",
			}
		).insert(ignore_permissions=True)
	for code, is_stock in ((SERVICE_ITEM, 0), (STOCK_ITEM, 1)):
		if not frappe.db.exists("Item", code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": code,
					"item_group": ITEM_GROUP,
					"is_stock_item": is_stock,
					"stock_uom": UOM,
				}
			).insert(ignore_permissions=True)

	for term_name, days in ((PAYMENT_TERM_30, 30), (PAYMENT_TERM_60, 60)):
		if not frappe.db.exists("Payment Term", term_name):
			frappe.get_doc(
				{
					"doctype": "Payment Term",
					"payment_term_name": term_name,
					"invoice_portion": 50,
					"due_date_based_on": "Day(s) after invoice date",
					"credit_days": days,
				}
			).insert(ignore_permissions=True)
	if not frappe.db.exists("Payment Terms Template", PAYMENT_TEMPLATE):
		frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": PAYMENT_TEMPLATE,
				"terms": [
					{"payment_term": PAYMENT_TERM_30, "invoice_portion": 50},
					{"payment_term": PAYMENT_TERM_60, "invoice_portion": 50},
				],
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("Print Heading", "PID Print Heading"):
		frappe.get_doc(
			{"doctype": "Print Heading", "print_heading": "PID Print Heading"}
		).insert(ignore_permissions=True)


def _ensure_currency_exchange():
	if not frappe.db.exists("Currency", "USD"):
		frappe.get_doc({"doctype": "Currency", "currency_name": "USD", "enabled": 1}).insert(
			ignore_permissions=True
		)
	elif not frappe.db.get_value("Currency", "USD", "enabled"):
		frappe.db.set_value("Currency", "USD", "enabled", 1)
	exchange_date = (date.today() - timedelta(days=1)).isoformat()
	for from_currency, to_currency, rate in (("USD", COMPANY_CURRENCY, 3.7742),):
		existing = frappe.db.get_value(
			"Currency Exchange",
			{"from_currency": from_currency, "to_currency": to_currency, "date": exchange_date},
			"name",
		)
		if existing:
			frappe.db.set_value(
				"Currency Exchange", existing, {"exchange_rate": rate, "for_buying": 1, "for_selling": 1}
			)
		else:
			frappe.get_doc(
				{
					"doctype": "Currency Exchange",
					"date": exchange_date,
					"from_currency": from_currency,
					"to_currency": to_currency,
					"exchange_rate": rate,
					"for_buying": 1,
					"for_selling": 1,
				}
			).insert(ignore_permissions=True)


def ensure_fixtures():
	_ensure_warehouse_type()
	_ensure_groups()
	_ensure_fiscal_year()
	_ensure_company(COMPANY, COMPANY_ABBR, COMPANY_COUNTRY, COMPANY_CURRENCY)
	_ensure_company(SECOND_COMPANY, SECOND_ABBR, SECOND_COUNTRY, SECOND_CURRENCY)
	_ensure_company_accounts(COMPANY, COMPANY_ABBR)
	_ensure_company_accounts(SECOND_COMPANY, SECOND_ABBR)
	_ensure_supplier_items_terms()
	_ensure_currency_exchange()
	return get_fixture_summary()


def get_accounts(company=COMPANY):
	abbr = COMPANY_ABBR if company == COMPANY else SECOND_ABBR
	currency = COMPANY_CURRENCY if company == COMPANY else SECOND_CURRENCY
	discount = frappe.db.get_value(
		"Account", {"company": company, "account_name": "PID Discount Received"}, "name"
	)
	discount2 = frappe.db.get_value(
		"Account", {"company": company, "account_name": "PID Discount Received 2"}, "name"
	)
	expense = frappe.db.get_value(
		"Account", {"company": company, "account_name": "PID Purchase Expense"}, "name"
	)
	rebate = frappe.db.get_value(
		"Account", {"company": company, "account_name": "PID Ordinary Rebate"}, "name"
	)
	bank = frappe.db.get_value("Account", {"company": company, "account_name": "PID Bank"}, "name")
	vat = frappe.db.get_value(
		"Account", {"company": company, "account_name": "PID Input VAT"}, "name"
	)
	payable = frappe.get_cached_value("Company", company, "default_payable_account")
	cost_center = frappe.get_cached_value("Company", company, "cost_center")
	alt_cost_center = frappe.db.get_value(
		"Cost Center", {"company": company, "cost_center_name": "PID Alt Cost Center"}, "name"
	)
	company_currency = frappe.get_cached_value("Company", company, "default_currency")
	warehouse = frappe.db.get_value(
		"Warehouse", {"company": company, "warehouse_name": "Stores"}, "name"
	)
	missing = [
		key
		for key, value in {
			"discount": discount,
			"discount2": discount2,
			"expense": expense,
			"rebate": rebate,
			"bank": bank,
			"vat": vat,
			"payable": payable,
			"cost_center": cost_center,
			"alt_cost_center": alt_cost_center,
			"warehouse": warehouse,
		}.items()
		if not value
	]
	if missing:
		raise RuntimeError(f"Mandatory fixture accounts missing for {company}: {missing}")
	return frappe._dict(
		company=company,
		abbr=abbr,
		currency=company_currency,
		discount=discount,
		discount2=discount2,
		expense=expense,
		rebate=rebate,
		bank=bank,
		vat=vat,
		payable=payable,
		cost_center=cost_center,
		alt_cost_center=alt_cost_center,
		warehouse=warehouse,
	)


def get_fixture_summary():
	first = get_accounts(COMPANY)
	second = get_accounts(SECOND_COMPANY)
	return {
		"companies": [COMPANY, SECOND_COMPANY],
		"first": first,
		"second": second,
		"supplier": SUPPLIER,
		"service_item": SERVICE_ITEM,
		"stock_item": STOCK_ITEM,
		"payment_terms_template": PAYMENT_TEMPLATE,
	}
