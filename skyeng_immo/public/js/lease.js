// Defaults of the Lease form, read from the property; staff may still change every value.
//
// * a rent line (its Item has "Rent item (Sky Immo)" ticked) takes the property's monthly Rent;
// * the security deposit takes the property's Security Deposit;
// * lease lines and the deposit are in the company's currency, which PropMS defaults to USD
//   (the server refuses any other currency: skyeng_immo.sky_immo.validation).
//
// A value is filled only while it is empty, or still the one filled for the previous property.

frappe.ui.form.on("Lease", {
	onload(frm) {
		frm.sky_immo_filled = { deposit: null, rows: {} };
	},

	async company(frm) {
		const currency = await company_currency(frm);
		if (!currency) return;
		if (frm.is_new() || !flt(frm.doc.security_deposit)) {
			frm.set_value("security_deposit_currency", currency);
		}
		for (const row of frm.doc.lease_item || []) {
			if (row.__islocal) {
				frappe.model.set_value(row.doctype, row.name, "currency_code", currency);
			}
		}
	},

	async property(frm) {
		await fill_deposit(frm);
		for (const row of frm.doc.lease_item || []) {
			if (!row.property_unit) await fill_rent(frm, row);
		}
	},
});

frappe.ui.form.on("Lease Item", {
	async lease_item_add(frm, cdt, cdn) {
		const currency = await company_currency(frm);
		if (currency) frappe.model.set_value(cdt, cdn, "currency_code", currency);
	},

	async lease_item(frm, cdt, cdn) {
		await fill_rent(frm, locals[cdt][cdn]);
	},

	async property_unit(frm, cdt, cdn) {
		await fill_rent(frm, locals[cdt][cdn]);
	},
});

async function company_currency(frm) {
	if (!frm.doc.company) return null;
	const { message } = await frappe.db.get_value("Company", frm.doc.company, "default_currency");
	return message?.default_currency || null;
}

// Set `value` unless staff typed their own: the field is empty or holds what was filled before.
function may_fill(current, filled) {
	return !flt(current) || (filled !== null && filled !== undefined && flt(current) === flt(filled));
}

async function fill_deposit(frm) {
	if (!frm.doc.property) return;
	const { message } = await frappe.db.get_value("Property", frm.doc.property, "security_deposit");
	const deposit = flt(message?.security_deposit);
	if (!deposit || !may_fill(frm.doc.security_deposit, frm.sky_immo_filled?.deposit)) return;
	await frm.set_value("security_deposit", deposit);
	frm.sky_immo_filled.deposit = deposit;
}

async function fill_rent(frm, row) {
	const property = row.property_unit || frm.doc.property;
	if (!row.lease_item || !property) return;
	const { message: item } = await frappe.db.get_value("Item", row.lease_item, "sky_immo_is_rent");
	if (!item?.sky_immo_is_rent) return;
	const { message: unit } = await frappe.db.get_value("Property", property, "rent");
	const rent = flt(unit?.rent);
	const filled = frm.sky_immo_filled?.rows || {};
	if (!rent || !may_fill(row.amount, filled[row.name])) return;
	await frappe.model.set_value(row.doctype, row.name, "amount", rent);
	filled[row.name] = rent;
}
