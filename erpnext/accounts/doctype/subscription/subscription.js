// Copyright (c) 2026, Dokos SAS, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Subscription", {
	setup(frm) {
		frm.trigger("setup_listeners");
		frm.trigger("setup_formatters");
		frm.trigger("setup_queries");
		// @dokos: dimensions passed on to the generated orders and invoices, filtered by company
		erpnext.accounts.dimensions.setup_dimension_filters(frm, frm.doctype);

		// @dokos: the technical "Payment Request" make-method is replaced by the
		// functional "Request Payment" entry point wired in payment_collection.js.
		frm.make_methods = {
			"Payment Entry": () => frm.events.create_payment(frm),
		};
	},

	// @dokos: plan rows coloured through the shared status map (Active green, Upcoming amber, else gray)
	setup_formatters(frm) {
		frm.set_indicator_formatter("item", (doc) => erpnext.dokos.ui.indicator_color(doc.status));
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

		// @dokos
		const project_query = () => ({
			filters: {
				company: frm.doc.company,
				...(frm.doc.customer ? { customer: ["in", [frm.doc.customer, ""]] } : {}),
			},
		});
		frm.set_query("project", project_query);
		frm.set_query("project", "plans", project_query);
	},

	// @dokos
	company(frm) {
		erpnext.accounts.dimensions.update_dimension(frm, frm.doctype);
	},

	refresh(frm) {
		frm.trigger("build_action_menu");
		frm.trigger("set_defaults_for_new");
		frm.trigger("load_headline");
		frm.trigger("maybe_hide_plan_selector");
		frm.trigger("render_overview");
	},

	build_action_menu(frm) {
		frm.page.clear_actions_menu();
		if (frm.is_new()) return;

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

		// @dokos: keep a company that is already set (duplicate, mapped document)
		if (!frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}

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
					onchange: () => frm.events.show_ordered_period(frm, dialog), // @dokos
				},
				{
					fieldtype: "Check",
					label: __("Prorate last invoice"),
					fieldname: "prorate_last_invoice",
					onchange: () => frm.events.show_ordered_period(frm, dialog), // @dokos
				},
				// @dokos: what stopping does to a period already ordered (dokos/dokos#708)
				{
					fieldtype: "HTML",
					fieldname: "ordered_period",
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
		frm.events.show_ordered_period(frm, dialog); // @dokos
	},

	// @dokos: dokos/dokos#708
	show_ordered_period(frm, dialog) {
		const { cancellation_date, prorate_last_invoice } = dialog.get_values(true);
		const $wrapper = dialog.get_field("ordered_period").$wrapper.empty();
		if (!cancellation_date) return;

		frappe
			.xcall("erpnext.accounts.doctype.subscription.subscription.get_ordered_period", {
				name: frm.doc.name,
				cancellation_date,
			})
			.then((period) => {
				if (!period || !period.sales_order) return;

				const dates = [period.from_date, period.to_date].map((date) =>
					frappe.datetime.str_to_user(date)
				);
				let message;
				if (!prorate_last_invoice) {
					message = __(
						"The period from {0} to {1} is already ordered and stays billed in full. Check {2} to regularize the days after the cancellation date.",
						[...dates, `<strong>${__("Prorate last invoice")}</strong>`]
					);
				} else if (period.invoiced) {
					message = __(
						"The period from {0} to {1} is already invoiced. A draft credit note will be created for the days after the cancellation date. No refund is made.",
						dates
					);
				} else {
					message = __(
						"The period from {0} to {1} is already ordered. The order will be lowered to the days up to the cancellation date and its payment request issued again.",
						dates
					);
				}
				$wrapper.html(`<div class="alert alert-warning small" role="status">${message}</div>`);
			});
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
		if (!row.plan) return;
		const requested_plan = row.plan;

		frappe.call({
			method: "erpnext.accounts.doctype.subscription.subscription.get_plan_dimensions",
			type: "GET",
			args: {
				plan: requested_plan,
				company: frm.doc.company,
				party_type: frm.doc.party_type,
			},
			callback: function (r) {
				if (!r.message || locals[cdt]?.[cdn]?.plan !== requested_plan) return;
				// Only fill dimensions left empty, so a manual entry or an earlier plan is never overwritten.
				for (const [dimension, value] of Object.entries(r.message)) {
					if (frm.fields_dict[dimension] && !frm.doc[dimension]) {
						frm.set_value(dimension, value);
					}
				}
			},
		});
	},
});

// @dokos: Espresso stat tiles, alerts and progress bar (was hand-built cards, FontAwesome icons and
// hex-fallback alert boxes)
function render_subscription_overview(frm) {
	const wrapper = frm.fields_dict.subscription_overview_html?.wrapper;
	if (!wrapper) return;
	wrapper.innerHTML = "";

	const d = (date) => (date ? frappe.datetime.str_to_user(date) : "—");
	const curr = (v) => format_currency(v || 0, frm.doc.currency);

	let progress = 0;
	let daysLeft = null;

	if (frm.doc.current_invoice_start && frm.doc.current_invoice_end) {
		const start = new Date(frm.doc.current_invoice_start);
		const end = new Date(frm.doc.current_invoice_end);
		const now = new Date();
		const total = end - start;
		const elapsed = now - start;
		progress = Math.min(Math.max((elapsed / total) * 100, 0), 100);

		const msLeft = end - now;
		if (msLeft > 0) {
			daysLeft = Math.ceil(msLeft / (1000 * 60 * 60 * 24));
		}
	}

	if (frm.is_new()) {
		wrapper.innerHTML = `<div class="dk-muted sub-new-hint">${__(
			"Save the subscription to see its overview."
		)}</div>`;
		return;
	}

	const ui = erpnext.dokos.ui;
	const $root = $(`<div class="sub-overview"></div>`).appendTo(wrapper);

	if (frm.doc.cancellation_date) {
		$root.append(
			ui.alert({
				theme: "amber",
				icon: "calendar-x",
				title: `${__("Scheduled to cancel on")} ${d(frm.doc.cancellation_date)}`,
			})
		);
	}

	if (frm.doc.status === "Trial" && frm.doc.trial_period_end) {
		$root.append(
			ui.alert({
				theme: "blue",
				icon: "hourglass",
				title: `${__("Trial period ends on")} ${d(frm.doc.trial_period_end)}`,
			})
		);
	}

	const outstanding_pill =
		frm.doc.outstanding_amount > 0
			? ui.pill.html({
					label: `${__("Outstanding")}: ${curr(frm.doc.outstanding_amount)}`,
					theme: "amber",
			  })
			: "";

	const elapsed_label = `${Math.round(progress)}% ${__("elapsed")}`;
	const cycle_meta = [elapsed_label, daysLeft !== null ? `${daysLeft} ${__("days left")}` : ""]
		.filter(Boolean)
		.join(" · ");
	const adjust_btn =
		frm.doc.current_invoice_end && frm.doc.status !== "Cancelled"
			? ui.button.html({
					label: __("Adjust Cycle End"),
					icon: "pencil",
					variant: "ghost",
					size: "xs",
					title: __("Adjust the current billing cycle end date"),
					css_class: "sub-cycle-adjust-btn",
			  })
			: "";

	$root.append(
		ui.stat_grid([
			{
				label: __("Status"),
				value: `<span class="dk-row">${ui.pill.html({
					status: frm.doc.status,
				})}${outstanding_pill}</span>`,
				delta: `${__("Since")} ${d(frm.doc.start)}`,
			},
			{
				label: __("Current Billing Cycle"),
				value: `${d(frm.doc.current_invoice_start)} → ${d(frm.doc.current_invoice_end)}`,
				delta: `<span class="sub-cycle">
					${ui.progress.html({
						value: progress,
						theme: progress >= 90 ? "red" : progress >= 70 ? "amber" : "blue",
						label: elapsed_label,
					})}
					<span class="dk-row">${frappe.utils.escape_html(cycle_meta)}${adjust_btn}</span>
				</span>`,
			},
			{
				label: __("Net Total"),
				value: curr(frm.doc.net_total),
				delta: __("After discounts, before taxes"),
			},
			{
				label: __("Grand Total"),
				value: curr(frm.doc.grand_total),
				delta: __("Per billing period"),
			},
		])
	);

	$root.find(".sub-cycle-adjust-btn").on("click", () => frm.trigger("modify_current_invoicing_end_date"));
}
