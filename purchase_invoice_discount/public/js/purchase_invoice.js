frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		render_special_discount(frm);
	},
	custom_discount_without_tax_impact(frm) {
		render_special_discount(frm);
	},
	custom_discount_type(frm) {
		render_special_discount(frm);
	},
	custom_discount_percentage(frm) {
		update_special_discount_preview(frm);
	},
	custom_discount_amount(frm) {
		update_special_discount_preview(frm);
	},
	custom_discount_account(frm) {
		update_special_discount_preview(frm);
	},
});

function special_discount_row(frm) {
	return (frm.doc.taxes || []).find(row => row.custom_is_purchase_invoice_discount);
}

function render_special_discount(frm) {
	const enabled = Boolean(frm.doc.custom_discount_without_tax_impact);
	frm.toggle_display([
		"custom_discount_type",
		"custom_discount_computed_amount",
		"custom_discount_account",
		"custom_discount_final_payable",
	], enabled);
	frm.toggle_display(
		"custom_discount_percentage",
		enabled && frm.doc.custom_discount_type === "Percentage"
	);
	frm.toggle_display(
		"custom_discount_amount",
		enabled && frm.doc.custom_discount_type === "Amount"
	);
	if (enabled) {
		frm.set_df_property(
			"custom_discount_amount",
			"read_only",
			frm.doc.custom_discount_type === "Percentage"
		);
		update_special_discount_preview(frm);
	}
}

function update_special_discount_preview(frm) {
	if (!frm.doc.custom_discount_without_tax_impact) return;

	const marker = special_discount_row(frm);
	const signed_discount = marker ? flt(marker.tax_amount, 2) : 0;
	const pre_total = flt(frm.doc.grand_total, 2) + signed_discount;
	let discount = 0;

	if (frm.doc.custom_discount_type === "Percentage") {
		discount = flt(Math.abs(pre_total) * flt(frm.doc.custom_discount_percentage, 2) / 100, 2);
	} else {
		discount = flt(frm.doc.custom_discount_amount, 2);
	}

	if (discount < 0) discount = 0;
	if (discount > Math.abs(pre_total)) discount = Math.abs(pre_total);

	const signed = pre_total >= 0 ? discount : -discount;
	frm.set_value("custom_discount_computed_amount", discount);
	frm.set_value("custom_discount_final_payable", flt(pre_total - signed, 2));
}
