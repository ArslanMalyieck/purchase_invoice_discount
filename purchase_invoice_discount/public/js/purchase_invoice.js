frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		setup_read_only_state(frm);
		render_special_discount(frm);
	},
	custom_discount_without_tax_impact(frm) {
		render_special_discount(frm);
		if (frm.doc.custom_discount_without_tax_impact && !is_linked_return(frm)) {
			update_special_discount_preview(frm);
		}
	},
	custom_discount_type(frm) {
		render_special_discount(frm);
		update_special_discount_preview(frm);
	},
	custom_discount_percentage(frm) {
		update_special_discount_preview(frm);
	},
	custom_discount_amount(frm) {
		update_special_discount_preview(frm);
	},
});

function is_linked_return(frm) {
	return Boolean(frm.doc.is_return && frm.doc.return_against);
}

function field_precision(frm, field, doc) {
	try {
		if (typeof precision === "function") {
			return precision(field, doc || frm.doc);
		}
	} catch (e) {
		// Fall through to two decimals for older desk builds.
	}
	return 2;
}

function setup_read_only_state(frm) {
	const linked_return = is_linked_return(frm);
	[
		"custom_discount_without_tax_impact",
		"custom_discount_type",
		"custom_discount_percentage",
		"custom_discount_amount",
		"custom_discount_account",
	].forEach((field) => {
		frm.set_df_property(field, "read_only", linked_return ? 1 : 0);
	});
	frm.set_df_property("custom_discount_computed_amount", "read_only", 1);
	frm.set_df_property("custom_discount_final_payable", "read_only", 1);
}

function special_discount_row(frm) {
	return (frm.doc.taxes || []).find((row) => row.custom_is_purchase_invoice_discount);
}

function render_special_discount(frm) {
	const enabled = Boolean(frm.doc.custom_discount_without_tax_impact);
	frm.toggle_display(
		[
			"custom_discount_type",
			"custom_discount_computed_amount",
			"custom_discount_account",
			"custom_discount_final_payable",
		],
		enabled
	);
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
			is_linked_return(frm) || frm.doc.custom_discount_type === "Percentage"
				? 1
				: 0
		);
		frm.set_df_property(
			"custom_discount_percentage",
			"read_only",
			is_linked_return(frm) || frm.doc.custom_discount_type !== "Percentage"
				? 1
				: 0
		);
	}
}

function set_if_changed(frm, field, value) {
	if (flt(frm.doc[field] || 0, 6) !== flt(value || 0, 6)) {
		frm.set_value(field, value);
	}
}

function update_special_discount_preview(frm) {
	if (!frm.doc.custom_discount_without_tax_impact) return;
	if (is_linked_return(frm)) return; // Saved server totals on Debit Notes are authoritative.

	const grand_precision = field_precision(frm, "grand_total");
	const marker = special_discount_row(frm);
	const marker_precision = marker ? field_precision(frm, "tax_amount", marker) : grand_precision;
	const signed_discount = marker ? flt(marker.tax_amount || 0, marker_precision) : 0;
	const pre_total = flt(flt(frm.doc.grand_total || 0, grand_precision) + signed_discount, grand_precision);
	let discount = 0;

	if (frm.doc.custom_discount_type === "Percentage") {
		const pct = flt(frm.doc.custom_discount_percentage || 0, 6);
		discount = flt((Math.abs(pre_total) * pct) / 100, grand_precision);
	} else {
		discount = flt(frm.doc.custom_discount_amount || 0, grand_precision);
	}

	if (!Number.isFinite(discount) || discount < 0) discount = 0;
	if (!pre_total) discount = 0;
	if (discount > Math.abs(pre_total)) discount = Math.abs(pre_total);

	const signed = pre_total >= 0 ? discount : -discount;
	set_if_changed(frm, "custom_discount_computed_amount", discount);
	set_if_changed(frm, "custom_discount_final_payable", flt(pre_total - signed, grand_precision));
}
