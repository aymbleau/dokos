frappe.provide("erpnext.accounts"); // @dokos

/**
 * Payment collection wiring for Sales Invoice, Sales Order and Subscription. // @dokos
 *
 * Adds a single functional "Request Payment" entry point and renders the payment
 * lifecycle (link sent / awaiting / paid / failed) in the dedicated
 * "Payment Collection" tab — so users never have to navigate the technical
 * Payment Request document. These handlers are *additive*: they stack on top of
 * the doctype's own form scripts rather than replacing them.
 */

const PR_CONTEXT_METHOD =
	"erpnext.accounts.doctype.payment_request.payment_request.get_payment_request_context";

const STATUS_INDICATOR = {
	Draft: "gray",
	Requested: "orange",
	Initiated: "orange",
	Pending: "blue",
	"Partially Paid": "blue",
	Paid: "green",
	Completed: "green",
	Failed: "red",
	Cancelled: "gray",
};

erpnext.accounts.setup_payment_collection = function (frm) {
	if (frm.is_new() || frm.doc.is_return) return;

	// Sales Invoice / Sales Order only make sense once submitted; Subscription is
	// not submittable, so a saved document is enough.
	if (["Sales Invoice", "Sales Order"].includes(frm.doctype) && frm.doc.docstatus !== 1) {
		return;
	}

	frappe.call({
		method: PR_CONTEXT_METHOD,
		args: { reference_doctype: frm.doctype, reference_name: frm.doc.name },
		callback: ({ message }) => {
			if (!message || !message.eligible) {
				erpnext.accounts._render_payment_section(frm, message);
				return;
			}
			erpnext.accounts._add_request_button(frm, message);
			erpnext.accounts._render_payment_section(frm, message);
		},
	});
};

erpnext.accounts._open_panel = function (frm, context) {
	new erpnext.accounts.PaymentRequestPanel({ frm, context }).show();
};

erpnext.accounts._add_request_button = function (frm, context) {
	if (!context.can_create || flt(context.amount_due) <= 0) return;
	if (!frappe.boot.user.in_create.includes("Payment Request")) return;

	frm.add_custom_button(
		__("Request Payment"),
		() => erpnext.accounts._open_panel(frm, context),
		__("Create")
	);
};

erpnext.accounts._render_payment_section = function (frm, context) {
	const field = frm.get_field("dokos_payment_request_status");
	if (!field || !field.$wrapper) return;

	const $wrap = field.$wrapper.empty();
	$wrap.css("margin-bottom", "1.5rem");
	const requests = (context && context.payment_requests) || [];

	if (!requests.length) {
		const eligible = context && context.eligible && flt(context.amount_due) > 0;
		$wrap.append($('<div class="text-muted">').text(__("No payment has been requested yet.")));
		if (eligible && context.can_create) {
			$('<button class="btn btn-primary btn-sm" style="margin-top:0.5rem">')
				.text(__("Request Payment"))
				.on("click", () => erpnext.accounts._open_panel(frm, context))
				.appendTo($wrap);
		}
		return;
	}

	const latest = requests[0];
	const indicator = STATUS_INDICATOR[latest.status] || "gray";

	const $card = $('<div class="prp-status-card">').appendTo($wrap);

	$('<div class="d-flex align-items-center" style="gap:0.5rem">')
		.append(
			$(`<span class="indicator-pill ${indicator}">`).text(__(latest.status || "Draft")),
			$('<span class="text-muted">').text(
				format_currency(latest.grand_total, latest.currency || context.currency)
			)
		)
		.appendTo($card);

	if (requests.length > 1) {
		$('<div class="text-muted small" style="margin-top:0.25rem">')
			.text(__("{0} payment requests — latest shown above.", [requests.length]))
			.appendTo($card);
	}

	const $actions = $(
		'<div class="prp-status-actions" style="margin-top:0.75rem;display:flex;gap:0.5rem;flex-wrap:wrap">'
	).appendTo($card);

	if (latest.payment_url) {
		$('<button class="btn btn-default btn-sm">')
			.text(__("Copy payment link"))
			.on("click", () => {
				frappe.utils.copy_to_clipboard(latest.payment_url);
			})
			.appendTo($actions);
	}

	const is_open = !["Paid", "Completed", "Cancelled"].includes(latest.status);

	if (is_open && latest.email_to && !latest.mute_email) {
		$('<button class="btn btn-default btn-sm">')
			.text(__("Resend email"))
			.on("click", () => {
				frappe
					.xcall("erpnext.accounts.doctype.payment_request.payment_request.resend_payment_email", {
						docname: latest.name,
					})
					.then(() => frappe.show_alert({ message: __("Email sent"), indicator: "green" }));
			})
			.appendTo($actions);
	}

	$('<button class="btn btn-default btn-sm">')
		.text(__("View request"))
		.on("click", () => frappe.set_route("Form", "Payment Request", latest.name))
		.appendTo($actions);

	if (is_open && latest.docstatus === 1) {
		$('<button class="btn btn-default btn-sm">')
			.text(__("Cancel request"))
			.on("click", () => {
				frappe.confirm(__("Cancel this payment request?"), () => {
					frappe
						.xcall("frappe.client.cancel", {
							doctype: "Payment Request",
							name: latest.name,
						})
						.then(() => {
							frappe.show_alert({ message: __("Request cancelled"), indicator: "orange" });
							erpnext.accounts.setup_payment_collection(frm);
						});
				});
			})
			.appendTo($actions);
	}
};

["Sales Invoice", "Sales Order", "Subscription"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			erpnext.accounts.setup_payment_collection(frm);
		},
	});
});
