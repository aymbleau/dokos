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
					type: "GET",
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

			// @dokos: replace the digest with an Automation Flow
			frm.add_custom_button(__("Create Automation Flow"), () => make_digest_flow(frm));
			frm.set_intro(
				__(
					"An Automation Flow can replace this digest: it can read any report or number card, summarise them with AI and email the result. Click Create Automation Flow to make one from this digest."
				),
				"blue"
			);
		}
	},
});

// @dokos: replace the digest with an Automation Flow
async function make_digest_flow(frm) {
	const method = "erpnext.setup.doctype.email_digest.digest_flow";
	const options = await frappe.xcall(`${method}.get_digest_flow_options`);
	if (!options.available) {
		frappe.msgprint(__("This version of the framework has no Run Report automation action"));
		return;
	}
	frappe.prompt(
		[
			{
				fieldname: "automation_user",
				fieldtype: "Link",
				options: "User",
				label: __("Automation User"),
				description: __("The flow reads the reports with the permissions of this user"),
				default: frappe.session.user,
				reqd: 1,
			},
			{
				fieldname: "use_ai",
				fieldtype: "Check",
				label: __("Summarise with AI"),
				default: options.ai_available ? 1 : 0,
				hidden: options.ai_available ? 0 : 1,
			},
		],
		(values) =>
			frappe
				.xcall(`${method}.make_digest_flow`, { email_digest: frm.doc.name, ...values })
				.then((name) => frappe.set_route("Form", "Automation Flow", name)),
		__("Create Automation Flow"),
		__("Create")
	);
}
