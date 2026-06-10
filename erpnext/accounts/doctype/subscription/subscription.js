// Copyright (c) 2026, Dokos SAS, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Subscription", {
	setup(frm) {
		frm.trigger("setup_listeners");
		frm.trigger("setup_formatters");
		frm.trigger("setup_queries");

		frm.make_methods = {
			"Payment Request": () => frm.events.create_payment_request(frm),
			"Payment Entry": () => frm.events.create_payment(frm),
		};
	},

	setup_formatters(frm) {
		frm.set_indicator_formatter("item", (doc) =>
			doc.status === "Active" ? "green" : doc.status === "Upcoming" ? "orange" : "darkgrey"
		);
	},

	setup_queries(frm) {
		frappe.dynamic_link = { doc: frm.doc, fieldname: "customer", doctype: "Customer" };

		frm.set_query("contact_person", erpnext.queries.contact_query);

		frm.set_query("print_format", () => ({
			filters: {
				doc_type: frm.doc.generate_invoice_before_payment ? "Sales Invoice" : "Sales Order",
				disabled: 0,
			},
		}));

		frm.set_query("item", "plans", () => ({
			query: "erpnext.controllers.queries.item_query",
			filters: { is_sales_item: 1 },
		}));

		frm.set_query("tax_template", () => ({
			filters: { company: frm.doc.company },
		}));
	},

	refresh(frm) {
		frm.trigger("build_action_menu");
		frm.trigger("set_defaults_for_new");
		frm.trigger("load_headline");
		frm.trigger("maybe_hide_plan_selector");
		frm.trigger("render_overview");
	},

	refresh: function (frm) {
		if (frm.is_new()) {
			// The field wrapper is reused across docs; clear any stale heatmap.
			frm.get_field("billing_heatmap").$wrapper.empty();
			return;
		}

		frm.trigger("render_billing_heatmap");

		const { status, cancellation_date, name } = frm.doc;

		if (status !== "Cancelled") {
			if (!cancellation_date) {
				frm.page.add_action_item(__("Stop Subscription"), () =>
					frm.events.cancel_this_subscription(frm)
				);
				frm.page.add_action_item(__("Link a Sales Invoice"), () =>
					frm.events.link_sales_invoice(frm)
				);
			} else {
				frm.page.add_action_item(__("Resume Subscription"), () =>
					frm.events.abort_cancel_this_subscription(frm)
				);
			}
			frm.add_custom_button(__("Fetch Updates"), () => frm.events.get_subscription_updates(frm));
		} else {
			frm.page.add_action_item(__("Restart Subscription"), () =>
				frm.events.renew_this_subscription(frm)
			);
		}
	},

	set_defaults_for_new(frm) {
		if (!frm.is_new()) return;

		frm.set_value("company", frappe.defaults.get_user_default("Company"));

		if (!frm.doc.print_format) {
			frappe.model.with_doctype("Sales Invoice", () => {
				frm.set_value("print_format", frappe.get_meta("Sales Invoice").default_print_format);
			});
		}
	},

	load_headline(frm) {
		if (frm.is_new()) return;
		frappe
			.xcall("erpnext.accounts.doctype.subscription.subscription.subscription_headline", {
				name: frm.doc.name,
			})
			.then((r) => {
				frm.dashboard.clear_headline();
				frm.dashboard.set_headline_alert(r);
			});
	},

	maybe_hide_plan_selector(frm) {
		if (!frappe.model.can_read("Subscription Plan")) return;
		frappe.db.get_list("Subscription Plan", { filters: { disabled: 0 } }).then((plans) => {
			frm.toggle_display("select_subscription_plan", !!plans.length);
		});
	},

	render_overview(frm) {
		render_subscription_overview(frm);
	},

	customer(frm) {
		if (!frm.doc.customer) return;
		frappe
			.xcall("erpnext.accounts.party.get_default_contact", {
				doctype: "Customer",
				name: frm.doc.customer,
			})
			.then((r) => frm.set_value("contact_person", r));
	},

	modify_current_invoicing_end_date(frm) {
		frappe.prompt(
			{
				fieldtype: "Date",
				label: __("New End Date"),
				fieldname: "end_date",
				reqd: 1,
				default: frm.doc.current_invoice_end,
			},
			(data) => {
				frappe
					.xcall("erpnext.accounts.doctype.subscription.subscription.new_invoice_end", {
						subscription: frm.doc.name,
						end_date: data.end_date,
					})
					.then(() => frm.reload_doc());
			},
			__("Set a New End Date"),
			__("Submit")
		);
	},

	cancel_this_subscription(frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Stop Subscription"),
			fields: [
				{
					fieldtype: "Date",
					label: __("Cancellation Date"),
					fieldname: "cancellation_date",
					default: frm.doc.current_invoice_end,
					reqd: 1,
				},
				{
					fieldtype: "Check",
					label: __("Prorate last invoice"),
					fieldname: "prorate_last_invoice",
				},
			],
			primary_action_label: __("Confirm Cancellation"),
			primary_action(values) {
				dialog.hide();
				frappe.call({
					method: "erpnext.accounts.doctype.subscription.subscription.cancel_subscription",
					args: { ...values, name: frm.doc.name },
					callback(data) {
						if (!data.exc) frm.reload_doc();
					},
				});
			},
		});
		dialog.show();
	},

	link_sales_invoice(frm) {
		frappe.prompt(
			{
				fieldtype: "Link",
				label: __("Select a Sales Invoice"),
				fieldname: "sales_invoice",
				reqd: 1,
				options: "Sales Invoice",
				get_query: () => ({
					filters: { subscription: ["is", "not set"], docstatus: 1 },
				}),
			},
			(data) => {
				frappe.call({ method: "link_sales_invoice", doc: frm.doc, args: data }).then(() => {
					frappe.show_alert({
						message: __("Sales invoice linked to this subscription"),
						indicator: "green",
					});
				});
			},
			__("Select a Sales Invoice to link to this subscription"),
			__("Confirm")
		);
	},

	abort_cancel_this_subscription(frm) {
		frappe.call({
			method: "erpnext.accounts.doctype.subscription.subscription.restart_subscription",
			args: { name: frm.doc.name },
			callback(data) {
				if (!data.exc) frm.reload_doc();
			},
		});
	},

	renew_this_subscription(frm) {
		frappe.confirm(__("Are you sure you want to restart this subscription?"), () => {
			frappe.call({
				method: "erpnext.accounts.doctype.subscription.subscription.restart_subscription",
				args: { name: frm.doc.name },
				callback(data) {
					if (!data.exc) frm.reload_doc();
				},
			});
		});
	},

	get_subscription_updates(frm) {
		frappe.show_alert({ message: __("Fetching subscription updates…"), indicator: "orange" });
		frappe
			.call({
				method: "erpnext.accounts.doctype.subscription.subscription.get_subscription_updates",
				args: { name: frm.doc.name },
			})
			.then((r) => {
				if (!r.exc) {
					frm.reload_doc();
					frappe.show_alert({ message: __("Subscription is up to date"), indicator: "green" });
				} else {
					frappe.show_alert({
						message: __("Update failed. Check the error log."),
						indicator: "red",
					});
				}
			});
	},

	create_payment(frm) {
		return frappe
			.call({
				method: "erpnext.accounts.doctype.subscription.subscription.get_payment_entry",
				args: { name: frm.doc.name },
			})
			.then((r) => {
				const doclist = frappe.model.sync(r.message);
				frappe.set_route("Form", doclist[0].doctype, doclist[0].name);
			});
	},

	create_payment_request(frm) {
		return frappe
			.call({
				method: "erpnext.accounts.doctype.subscription.subscription.get_payment_request",
				args: { name: frm.doc.name },
			})
			.then((r) => {
				const doclist = frappe.model.sync(r.message);
				frappe.set_route("Form", doclist[0].doctype, doclist[0].name);
			});
	},

	setup_listeners(frm) {
		frappe.realtime.on("payment_gateway_updated", (data) => {
			const fmt = (v) => format_currency(v / 100, frm.doc.currency);
			if (data.initial_amount && data.updated_amount) {
				frappe.show_alert({
					message: __("Payment gateway amount updated from {0} to {1}", [
						fmt(data.initial_amount),
						fmt(data.updated_amount),
					]),
					indicator: "green",
				});
			}
		});
	},

	async select_subscription_plan(frm) {
		const subscription_plans = await frappe.db.get_list("Subscription Plan", {
			filters: { disabled: 0 },
			fields: ["plan_name", "portal_image", "portal_description"],
		});

		const dialog = new frappe.ui.Dialog({
			title: __("Select a Plan"),
			size: "large",
			fields: [{ fieldname: "plan_html", fieldtype: "HTML" }],
		});

		const cards = subscription_plans.map((sub) => ({
			title: sub.plan_name,
			description: sub.portal_description,
			image: sub.portal_image,
			image_alt: sub.plan_name,
			primary_button_label: __("Select"),
			primary_button_action: () => {
				frappe
					.xcall("erpnext.accounts.doctype.subscription.subscription.get_subscription_plan", {
						plan: sub.plan_name,
					})
					.then((plans) => {
						if (frm.is_new() && frm.doc.plans.length) {
							frm.doc.plans = frm.doc.plans.filter((f) => f.item != undefined);
						}
						plans.forEach((values) => frm.add_child("plans", values));
						frm.refresh_field("plans");
						dialog.hide();
					});
			},
		}));

		new frappe.ui.CardGroup({
			wrapper: dialog.fields_dict.plan_html.wrapper,
			cards,
		});

		dialog.show();
	},
});

frappe.ui.form.on("Subscription Plan Detail", {
	item(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		frappe.model.with_doc("Item", row.item, () => {
			const item = frappe.get_doc("Item", row.item);
			if (item.description) {
				frappe.model.set_value(cdt, cdn, "description", item.description);
			}
			frappe.model.set_value(cdt, cdn, "uom", item.sales_uom || item.stock_uom);
		});
	},

	render_billing_heatmap: function (frm) {
		frm.call("get_billing_heatmap").then((r) => {
			if (!r.message || !r.message.length) return;
			render_heatmap(frm.get_field("billing_heatmap").$wrapper, r.message, frm.doc);
		});
	},
});

// Status -> colour and label for the calendar heatmap. Keys are Title-case to
// match the value frappe-charts shows in its hover tooltip.
const HEATMAP_COLORS = {
	Paid: "#39d353",
	Unpaid: "#388bfd",
	Overdue: "#f0883e",
	Cancelled: "#f85149",
	Refunded: "#a371f7",
	Planned: "#87ceeb",
};

// Days inside the window but outside the subscription's active span stay faded.
const EMPTY_COLOR = "#ebedf0";

function title_case(status) {
	return status.charAt(0).toUpperCase() + status.slice(1);
}

function render_heatmap($wrapper, days, doc) {
	const data_points = {};
	days.forEach((day) => {
		data_points[day.date] = title_case(day.status);
	});

	$wrapper.empty();
	const chart_el = $('<div class="subscription-billing-heatmap"></div>').appendTo($wrapper)[0];

	new frappe.Chart(chart_el, {
		type: "heatmap",
		data: {
			dataPoints: data_points,
			start: new Date(days[0].date),
			end: new Date(days[days.length - 1].date),
		},
		discreteDomains: 1,
		showLegend: 0,
		// frappe-charts only does an intensity scale; we recolour each square by
		// its own status below, so the scale colours are placeholders.
		colors: ["#ebedf0", "#ebedf0", "#ebedf0", "#ebedf0", "#ebedf0"],
	});

	// Paint every day square with its status colour (data-value holds the status).
	// The chart re-renders once for its entry animation, so repaint on each redraw.
	const within_subscription = (date) =>
		(!doc.start_date || date >= doc.start_date) && (!doc.end_date || date <= doc.end_date);

	const paint = () =>
		chart_el.querySelectorAll("[data-date]").forEach((square) => {
			const status = square.getAttribute("data-value");
			if (status === "Planned" && !within_subscription(square.getAttribute("data-date"))) {
				// Outside the subscription's span: render blank and drop the status so the
				// hover tooltip shows only the date, not "Planned".
				square.setAttribute("fill", EMPTY_COLOR);
				square.setAttribute("data-value", "");
				return;
			}
			square.setAttribute("fill", HEATMAP_COLORS[status] || EMPTY_COLOR);
		});

	paint();
	new MutationObserver(paint).observe(chart_el, { childList: true, subtree: true });

	const legend = Object.keys(HEATMAP_COLORS)
		.map(
			(status) =>
				`<span style="display:inline-flex;align-items:center;gap:4px;margin-right:12px;">
					<span style="width:11px;height:11px;border-radius:2px;background:${HEATMAP_COLORS[status]};"></span>
					${__(status)}
				</span>`
		)
		.join("");

	$(`<div style="margin-top:8px;font-size:11px;color:var(--text-muted);">${legend}</div>`).appendTo(
		$wrapper
	);
}
