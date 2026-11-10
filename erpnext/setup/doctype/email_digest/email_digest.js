// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("Email Digest", {
	setup: function (frm) {
		frm.set_query("recipients", () => ({
			filters: { enabled: 1, user_type: "System User" },
		}));
	},
	refresh: function (frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("View Now"), function () {
				frappe.call({
					method: "erpnext.setup.doctype.email_digest.email_digest.get_digest_msg",
					args: {
						name: frm.doc.name,
					},
					callback: function (r) {
						let d = new frappe.ui.Dialog({
							title: __("Email Digest: {0}", [frm.doc.name]),
							width: 800,
						});
						$(d.body).html(r.message);
						d.show();
					},
				});
			});

			frm.add_custom_button(__("Send Now"), function () {
				return frm.call("send", null, () => {
					frappe.show_alert({ message: __("Message Sent"), indicator: "green" });
				});
			});

			// @dokos: replace the digest with a scheduled notification written by AI
			frm.add_custom_button(__("Convert to AI notification"), () => {
				frappe.prompt(
					{
						fieldname: "run_as",
						fieldtype: "Link",
						options: "User",
						label: __("Run As"),
						description: __("The data is read with the permissions of this user"),
						default: frappe.session.user === "Administrator" ? null : frappe.session.user,
						reqd: 1,
					},
					({ run_as }) =>
						frappe
							.xcall(
								"erpnext.setup.doctype.email_digest.ai_notification.make_ai_notification",
								{
									email_digest: frm.doc.name,
									run_as,
								}
							)
							.then((name) => frappe.set_route("Form", "Notification", name)),
					__("Convert to AI notification"),
					__("Create")
				);
			});
		}
	},
});
