const INVITER_ROLES = ["System Manager", "Property Manager"];

frappe.ui.form.on("Customer", {
	refresh(frm) {
		if (frm.is_new() || !INVITER_ROLES.some((role) => frappe.user.has_role(role))) {
			return;
		}
		frm.add_custom_button(__("Invite to Sky-immo"), () => open_invite_dialog(frm));
	},
});

function open_invite_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Send an invitation to {0}?", [frm.doc.customer_name]),
		fields: [
			{
				fieldname: "role",
				fieldtype: "Select",
				label: __("Sky Immo role"),
				options: ["", "Landlord", "Tenant"],
				default: frm.doc.sky_immo_role,
				description: __(
					"Leave empty to use their properties and active leases. A role lets you invite them before either exists."
				),
			},
		],
		primary_action_label: __("Send invitation"),
		primary_action({ role }) {
			dialog.hide();
			frappe.call({
				method: "skyeng_immo.invitation.invite_customer",
				args: { customer: frm.doc.name, role: role || null },
				freeze: true,
				callback: ({ message }) => {
					frappe.show_alert({
						message: __("Invitation sent to {0}", [message.user]),
						indicator: "green",
					});
					frm.reload_doc();
				},
			});
		},
	});
	dialog.show();
}
