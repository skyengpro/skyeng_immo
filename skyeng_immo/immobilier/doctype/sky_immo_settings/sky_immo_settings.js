// Grey help text shown under Operating mode, one per option.
const OPERATING_MODE_DESCRIPTIONS = {
	"Sky owns an instance": __("We own the instance"),
	"A customer owns an instance": __("A customer owns this instance"),
};

const SETTINGS_MODULE = "skyeng_immo.immobilier.doctype.sky_immo_settings.sky_immo_settings";

frappe.ui.form.on("Sky Immo Settings", {
	setup(frm) {
		frm.set_query("account", "direct_collection_accounts", (doc, cdt, cdn) => ({
			filters: {
				company: locals[cdt][cdn].company,
				is_group: 0,
				disabled: 0,
				account_type: ["in", ["Cash", "Bank"]],
			},
		}));
		frm.set_query("landlord_rent_item", () => ({ filters: { sky_immo_is_rent: 1, disabled: 0 } }));
		// Lists gateways paying into a direct-collection account. Save still checks every rule.
		frm.set_query("payment_gateway_account", "landlord_gateways", (doc) => ({
			filters: {
				payment_account: [
					"in",
					doc.direct_collection_accounts.map((r) => r.account).filter(Boolean),
				],
			},
		}));
	},

	refresh(frm) {
		frm.trigger("set_operating_mode_description");
		// A landlord gateway needs a local_payments provider, so the table is hidden without the app.
		frm.toggle_display("landlord_gateways", !!frm.doc.__onload?.has_local_payments);
		if (frappe.user.has_role("System Manager")) {
			frm.add_custom_button(__("Create modes"), () => frm.trigger("create_payment_modes"));
		}
	},

	operating_mode(frm) {
		frm.trigger("set_operating_mode_description");
	},

	set_operating_mode_description(frm) {
		const description = OPERATING_MODE_DESCRIPTIONS[frm.doc.operating_mode] || "";
		frm.set_df_property("operating_mode", "description", description);
	},

	create_payment_modes(frm) {
		// The server reads the saved company rows.
		if (frm.is_dirty()) {
			frappe.msgprint(__("Save the settings first."));
			return;
		}
		frappe.call({
			method: `${SETTINGS_MODULE}.create_payment_modes`,
			freeze: true,
			callback: () => {
				frappe.show_alert({
					message: __("Modes of payment are ready."),
					indicator: "green",
				});
				frm.reload_doc();
			},
		});
	},
});

frappe.ui.form.on("Sky Immo Company Account", {
	create_account(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		frappe.prompt(
			{
				fieldname: "parent_account",
				fieldtype: "Link",
				label: __("Parent group"),
				options: "Account",
				reqd: 1,
				get_query: () => ({
					filters: { company: row.company, is_group: 1, root_type: "Asset" },
				}),
			},
			({ parent_account }) =>
				frappe.call({
					method: `${SETTINGS_MODULE}.create_direct_collection_account`,
					args: { company: row.company, parent_account },
					freeze: true,
					callback: ({ message }) =>
						frappe.model.set_value(cdt, cdn, "account", message),
				}),
			__("Create account"),
			__("Create")
		);
	},
});
