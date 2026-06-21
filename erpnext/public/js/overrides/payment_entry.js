// @dokos
// Payment Entry UX layer — a frappe-ui-aligned overlay loaded via the `doctype_js`
// hook. It runs ALONGSIDE the upstream `payment_entry.js` events (Frappe merges
// doctype_js handlers, it does not replace them), so every native field, cascade
// and server call keeps working untouched.
//
// What it adds:
//   1. Balance Bar    — a live, sticky reconciliation meter (the signature element)
//   2. References strip — a discoverable "get & allocate" command header + empty state
//   3. FX/deduction chips — explain money that was absorbed rather than allocated
//   4. Status pills    — status + one-click reconcile surfaced in the headline
//   5. Soft stepper    — progress nav that jumps between sections; invoice-originated
//                        payments land straight on Review
//
// All colour comes from desk CSS variables (the tokens frappe-ui exposes in the
// desk), so it matches frappe-ui and respects dark mode automatically.

frappe.provide("erpnext.dokos.payment_entry_ux");

(() => {
	const UX = erpnext.dokos.payment_entry_ux;

	// ── helpers ────────────────────────────────────────────────────────────────
	const EPS = 0.005;

	// Party-account currency drives every figure on the bar (allocated / unallocated
	// / deductions are all stored in this currency).
	function party_currency(frm) {
		if (frm.doc.payment_type === "Receive") {
			return frm.doc.paid_from_account_currency || frm.doc.paid_to_account_currency;
		}
		return frm.doc.paid_to_account_currency || frm.doc.paid_from_account_currency;
	}

	function fmt(frm, value) {
		return format_currency(flt(value), party_currency(frm));
	}

	function esc(value) {
		return frappe.utils.escape_html(String(value == null ? "" : value));
	}

	// Sum the deduction rows, separating the auto-created exchange gain/loss row so we
	// can explain it on its own. `is_exchange_gain_loss` and
	// `auto_calculate_exchange_gain_loss` are the upstream flags.
	function deduction_breakdown(frm) {
		const rows = frm.doc.deductions || [];
		let fx = 0;
		let other = 0;
		const chips = [];
		for (const row of rows) {
			const amount = flt(row.amount);
			if (!amount) continue;
			if (row.is_exchange_gain_loss) {
				fx += amount;
				chips.push({ kind: "fx", amount, label: __("kept as exchange gain/loss") });
			} else {
				other += amount;
				const account = (row.account || "").split(" - ")[0] || __("Deduction");
				chips.push({ kind: "deduction", amount, label: esc(account) });
			}
		}
		return { fx, other, total: fx + other, chips };
	}

	// The reconciliation envelope, in party-account currency. allocated + |unallocated|
	// + deductions is an exact identity in the figures the user already sees, so the
	// bar segments always sum to the whole.
	function balance_figures(frm) {
		const allocated = flt(frm.doc.total_allocated_amount);
		const unallocated = flt(frm.doc.unallocated_amount);
		const { fx, other, total: deductions, chips } = deduction_breakdown(frm);
		const explained = deductions;
		const envelope = allocated + Math.abs(unallocated) + explained;
		const headline = flt(frm.doc.payment_type === "Pay" ? frm.doc.received_amount : frm.doc.paid_amount);
		return {
			allocated,
			unallocated,
			explained,
			fx,
			other,
			chips,
			envelope,
			headline,
			balanced: Math.abs(unallocated) < EPS,
		};
	}

	function pct(part, whole) {
		if (!whole) return 0;
		return Math.max(0, Math.min(100, (flt(part) / flt(whole)) * 100));
	}

	// Single host element above the form body; refilled on every render so we never
	// stack duplicates across refreshes.
	function host(frm) {
		let $host = frm.$pe_ux_host;
		if (!$host || !$host.parent().length) {
			$host = $('<div class="pe-ux"></div>').prependTo(frm.layout.wrapper);
			frm.$pe_ux_host = $host;
		}
		return $host;
	}

	function scroll_to_section(frm, fieldname) {
		const field = frm.get_field(fieldname);
		if (!field || !field.$wrapper) return;
		field.$wrapper[0].scrollIntoView({
			behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
			block: "start",
		});
		field.$wrapper.addClass("pe-ux-flash");
		setTimeout(() => field.$wrapper.removeClass("pe-ux-flash"), 900);
	}

	// ── module 1: Balance Bar (+ status pills, module 4) ─────────────────────────
	function render_balance_bar(frm, $host) {
		// Only meaningful for party payments that have a paid/received amount.
		if (!frm.doc.party || !["Receive", "Pay"].includes(frm.doc.payment_type)) return;
		const f = balance_figures(frm);
		if (!f.envelope && !f.headline) return;

		const status = esc(frm.doc.status || (frm.doc.docstatus === 1 ? __("Submitted") : __("Draft")));
		const status_theme = _status_theme(frm.doc.status, frm.doc.docstatus);

		const reconcile_pill =
			frm.doc.docstatus === 1 && flt(frm.doc.unreconciled_amount) > 0
				? `<button type="button" class="pe-pill pe-pill-amber pe-reconcile" title="${__(
						"Mark this payment as reconciled"
				  )}">${frappe.utils.icon("tick", "xs")} ${__("Unreconciled {0} — reconcile", [
						fmt(frm, frm.doc.unreconciled_amount),
				  ])}</button>`
				: "";

		const party_label = frm.doc.payment_type === "Receive" ? __("Receive from") : __("Pay to");

		const segments = [
			f.allocated > EPS
				? `<div class="pe-seg pe-seg-allocated" data-jump="references" style="flex-basis:${pct(
						f.allocated,
						f.envelope
				  )}%" title="${__("Allocated to invoices")}"></div>`
				: "",
			f.explained > EPS
				? `<div class="pe-seg pe-seg-explained" data-jump="deductions_or_loss_section" style="flex-basis:${pct(
						f.explained,
						f.envelope
				  )}%" title="${__("FX & deductions")}"></div>`
				: "",
			Math.abs(f.unallocated) > EPS
				? `<div class="pe-seg pe-seg-unallocated" data-jump="section_break_34" style="flex-basis:${pct(
						Math.abs(f.unallocated),
						f.envelope
				  )}%" title="${__("Unallocated")}"></div>`
				: "",
		].join("");

		const legend = [
			`<button type="button" class="pe-key pe-key-allocated" data-jump="references"><span class="pe-dot"></span>${__(
				"Allocated"
			)} <b>${fmt(frm, f.allocated)}</b></button>`,
			Math.abs(f.unallocated) > EPS || f.balanced
				? `<button type="button" class="pe-key pe-key-unallocated" data-jump="section_break_34"><span class="pe-dot"></span>${__(
						"Unallocated"
				  )} <b>${fmt(frm, f.unallocated)}</b></button>`
				: "",
			f.explained > EPS
				? `<button type="button" class="pe-key pe-key-explained" data-jump="deductions_or_loss_section"><span class="pe-dot"></span>${__(
						"FX / deductions"
				  )} <b>${fmt(frm, f.explained)}</b></button>`
				: "",
		].join("");

		const status_word = f.balanced
			? `<span class="pe-status pe-status-ok">${frappe.utils.icon("tick", "xs")} ${__(
					"Balanced"
			  )}</span>`
			: `<span class="pe-status pe-status-warn"><span class="pe-status-dot"></span> ${__(
					"Unbalanced"
			  )}</span>`;

		const chips = f.chips.length
			? `<div class="pe-chips">${f.chips
					.map(
						(c) =>
							`<span class="pe-chip pe-chip-${c.kind}">${fmt(frm, c.amount)} · ${
								c.label
							}</span>`
					)
					.join("")}</div>`
			: "";

		const $bar = $(`
			<section class="pe-balance ${f.balanced ? "is-balanced" : "is-unbalanced"}">
				<header class="pe-balance-head">
					<div class="pe-balance-title">
						<span class="pe-eyebrow">${party_label}</span>
						<span class="pe-party">${esc(frm.doc.party_name || frm.doc.party)}</span>
						<span class="pe-paid">${fmt(frm, f.headline)}</span>
					</div>
					<div class="pe-balance-meta">
						<span class="pe-pill pe-pill-${status_theme}">${status}</span>
						${reconcile_pill}
						${status_word}
					</div>
				</header>
				<div class="pe-bar" role="img" aria-label="${__("Payment allocation")}">${segments}</div>
				<div class="pe-legend">${legend}</div>
				${chips}
			</section>
		`);

		$bar.on("click", "[data-jump]", (e) => {
			scroll_to_section(frm, $(e.currentTarget).data("jump"));
		});
		$bar.find(".pe-reconcile").on("click", () => reconcile(frm));

		$host.append($bar);
	}

	function _status_theme(status, docstatus) {
		const s = (status || "").toLowerCase();
		if (s.includes("reconcil") && !s.includes("un")) return "green";
		if (s.includes("unreconcil")) return "amber";
		if (s.includes("cancel")) return "red";
		if (docstatus === 1) return "blue";
		return "gray";
	}

	function reconcile(frm) {
		frappe
			.xcall("erpnext.accounts.doctype.payment_entry.payment_entry.set_payment_entry_as_reconciled", {
				payment_entry: frm.doc.name,
			})
			.then(() => {
				frm.reload_doc();
				frappe.show_alert({ message: __("Entry set as reconciled"), indicator: "green" });
			});
	}

	// ── module 2/3: References command-strip ─────────────────────────────────────
	function render_references_strip(frm) {
		const field = frm.get_field("references");
		if (!field || !field.$wrapper || frm.doc.docstatus !== 0) return;
		if (!frm.doc.party || !["Receive", "Pay"].includes(frm.doc.payment_type)) return;

		field.$wrapper.find(".pe-ref-strip").remove();

		const rows = frm.doc.references || [];
		const outstanding = rows.reduce((s, r) => s + flt(r.outstanding_amount), 0);
		const allocated = rows.reduce((s, r) => s + flt(r.allocated_amount), 0);

		const cta = `<button type="button" class="btn btn-primary btn-sm pe-get-invoices">
				${frappe.utils.icon("download", "xs")} ${__("Get & allocate invoices")}
			</button>`;

		const body = rows.length
			? `<div class="pe-ref-summary">
					<span>${__("{0} selected", [rows.length])}</span>
					<span class="pe-ref-dot">·</span>
					<span>${__("Outstanding")} <b>${fmt(frm, outstanding)}</b></span>
					<span class="pe-ref-dot">·</span>
					<span>${__("Allocated")} <b>${fmt(frm, allocated)}</b></span>
				</div>`
			: `<div class="pe-ref-empty">${__("No invoices selected yet.")}</div>`;

		const $strip = $(`
			<div class="pe-ref-strip ${rows.length ? "has-rows" : "is-empty"}">
				${body}
				<div class="pe-ref-actions">
					${cta}
					${
						frm.doc.party_type === "Customer" || frm.doc.party_type === "Supplier"
							? `<button type="button" class="btn btn-default btn-sm pe-get-orders">${__(
									"Get orders"
							  )}</button>`
							: ""
					}
				</div>
			</div>
		`);

		$strip.find(".pe-get-invoices").on("click", () => frm.events.get_outstanding_invoices(frm));
		$strip.find(".pe-get-orders").on("click", () => frm.events.get_outstanding_orders(frm));

		field.$wrapper.prepend($strip);
	}

	// ── module 5: soft stepper ───────────────────────────────────────────────────
	const STEPS = [
		{ key: "party", label: () => __("Party"), section: "party_section" },
		{ key: "amount", label: () => __("Amount"), section: "payment_amounts_section" },
		{ key: "allocate", label: () => __("Allocate"), section: "section_break_14" },
		{ key: "review", label: () => __("Review"), section: "transaction_references" },
	];

	function render_stepper(frm, $host) {
		if (frm.doc.docstatus !== 0) return; // only while drafting
		if (!["Receive", "Pay"].includes(frm.doc.payment_type)) return;

		const active = frm._pe_ux_step != null ? frm._pe_ux_step : default_step(frm);
		frm._pe_ux_step = active;

		const $nav = $('<nav class="pe-steps" aria-label="' + __("Payment steps") + '"></nav>');
		STEPS.forEach((step, idx) => {
			const $item = $(`
				<button type="button" class="pe-step ${idx === active ? "is-active" : ""} ${idx < active ? "is-done" : ""}">
					<span class="pe-step-mark">${idx < active ? frappe.utils.icon("tick", "xs") : idx + 1}</span>
					<span class="pe-step-label">${step.label()}</span>
				</button>
			`);
			$item.on("click", () => {
				frm._pe_ux_step = idx;
				scroll_to_section(frm, step.section);
				render(frm); // re-render to move the active marker
			});
			$nav.append($item);
		});
		$host.append($nav);
	}

	// Invoice-originated payments (party + references + amount already set on a new
	// doc) land on Review; blank new payments start at Party.
	function default_step(frm) {
		const has_amount = flt(frm.doc.paid_amount) || flt(frm.doc.received_amount);
		if (frm.is_new() && frm.doc.party && (frm.doc.references || []).length && has_amount) {
			return STEPS.length - 1; // Review
		}
		return 0;
	}

	// ── orchestration ────────────────────────────────────────────────────────────
	let scheduled = null;
	function schedule_render(frm) {
		if (scheduled) clearTimeout(scheduled);
		scheduled = setTimeout(() => {
			scheduled = null;
			if (frm && frm.doc) render(frm);
		}, 120);
	}

	function render(frm) {
		try {
			const $host = host(frm);
			$host.empty();
			render_stepper(frm, $host);
			render_balance_bar(frm, $host);
			render_references_strip(frm);
		} catch (e) {
			// Never let the overlay break the native form.
			console.error("[payment_entry_ux] render failed", e); // eslint-disable-line no-console
		}
	}

	UX.render = render;
	UX.schedule_render = schedule_render;
})();

// These handlers MERGE with the upstream Payment Entry events.
frappe.ui.form.on("Payment Entry", {
	onload: function (frm) {
		frm._pe_ux_step = null; // recompute default step on load
	},
	refresh: function (frm) {
		erpnext.dokos.payment_entry_ux.schedule_render(frm);
	},
	payment_type: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
	party: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
	paid_amount: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
	received_amount: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
	unallocated_amount: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
	total_allocated_amount: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
});

// Re-render when allocation rows change so the bar stays live.
frappe.ui.form.on("Payment Entry Reference", {
	allocated_amount: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
	references_add: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
	references_remove: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
});

frappe.ui.form.on("Payment Entry Deduction", {
	amount: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
	deductions_remove: (frm) => erpnext.dokos.payment_entry_ux.schedule_render(frm),
});
