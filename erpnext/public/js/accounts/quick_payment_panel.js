frappe.provide("erpnext.accounts"); // @dokos

/**
 * QuickPaymentPanel – a slide-in side panel for recording a Payment Entry
 * directly from a submitted Sales Invoice or Purchase Invoice form.
 *
 * Usage:
 *   new erpnext.accounts.QuickPaymentPanel({
 *       frm: this.frm,
 *       make_payment_entry_fn: this.make_payment_entry.bind(this),
 *   });
 *
 * The backend method is auto-derived from the doctype:
 *   Sales Invoice   → sales_invoice.make_quick_payment_entry
 *   Purchase Invoice → purchase_invoice.make_quick_payment_entry
 */
erpnext.accounts.QuickPaymentPanel = class QuickPaymentPanel {
	constructor({ frm, make_payment_entry_fn }) {
		this.frm = frm;
		this.make_payment_entry_fn = make_payment_entry_fn;
		this.controls = {};

		this.overlay = new frappe.views.dodock_drawer({
			animation_type: "slide",
			backdrop: true,
			open_width: frappe.is_mobile() ? "100vw" : "380px",
			parent: $(this.frm.page.wrapper).find(".page-overlay"),
		});

		this._render_header();
		this._render_body();
		this._render_footer();
	}

	// ── DOM construction ──────────────────────────────────────────────────

	_render_header() {
		const doc = this.frm.doc;

		this.overlay.titleSection.textContent = "";
		this.overlay.titleSection.classList.add("qpp-header-meta");

		const ref = document.createElement("div");
		ref.className = "qpp-invoice-ref";
		ref.textContent = doc.name;

		// Works for both Sales Invoice (customer) and Purchase Invoice (supplier)
		const party = document.createElement("div");
		party.className = "qpp-party-name";
		party.textContent = doc.customer_name || doc.customer || doc.supplier_name || doc.supplier || "";

		this.overlay.titleSection.appendChild(ref);
		this.overlay.titleSection.appendChild(party);

		this._badgeEl = document.createElement("span");
		this._badgeEl.className = "qpp-outstanding-badge";
		this._badgeEl.textContent = format_currency(doc.outstanding_amount, doc.currency);
		this.overlay.rightSection.insertBefore(this._badgeEl, this.overlay.closingButton);

		this.overlay.topSection.style.background = "var(--subtle-fg)";
	}

	_render_body() {
		this.overlay.mainSection.className =
			"list-overlay-body flex-grow-1 overflow-auto p-4 d-flex flex-column";
		this.overlay.mainSection.style.gap = "1rem";

		const titleEl = document.createElement("div");
		titleEl.className = "qpp-section-title";
		titleEl.textContent = __("Record Payment");
		this.overlay.mainSection.appendChild(titleEl);

		this._add_control({
			fieldtype: "Currency",
			fieldname: "paid_amount",
			label: __("Amount"),
			options: this.frm.doc.currency,
			default: this.frm.doc.outstanding_amount,
			reqd: 1,
		});

		this._add_control({
			fieldtype: "Date",
			fieldname: "posting_date",
			label: __("Date"),
			default: frappe.datetime.nowdate(),
			reqd: 1,
		});

		this._add_control({
			fieldtype: "Link",
			fieldname: "mode_of_payment",
			label: __("Mode of Payment"),
			options: "Mode of Payment",
			get_query: () => ({ filters: { enabled: 1 } }),
		});

		this._add_control({
			fieldtype: "Data",
			fieldname: "reference_no",
			label: __("Reference No"),
			placeholder: __("Optional"),
		});
	}

	_render_footer() {
		this.overlay.bottomSection.className = "list-overlay-footer border-top p-3 d-flex flex-column";
		this.overlay.bottomSection.style.gap = "0.5rem";

		this._submitBtn = document.createElement("button");
		this._submitBtn.className = "btn btn-primary qpp-submit-btn";
		this._submitBtn.textContent = __("Save Payment Entry");
		this._submitBtn.addEventListener("click", () => this._submit());
		this.overlay.bottomSection.appendChild(this._submitBtn);

		// Secondary button – opens the full Payment Entry form
		if (this.make_payment_entry_fn) {
			const fullFormBtn = document.createElement("button");
			fullFormBtn.className = "btn btn-secondary qpp-full-form-btn";
			fullFormBtn.textContent = __("Open Full Form");
			fullFormBtn.addEventListener("click", () => {
				this.hide();
				this.make_payment_entry_fn();
			});
			this.overlay.bottomSection.appendChild(fullFormBtn);
		}
	}

	// ── Controls ──────────────────────────────────────────────────────────

	_add_control(df) {
		const wrap = document.createElement("div");
		wrap.className = "qpp-field";
		this.overlay.mainSection.appendChild(wrap);

		const ctrl = frappe.ui.form.make_control({
			df,
			parent: wrap,
			render_input: true,
		});
		ctrl.refresh();
		if (df.default != null) {
			ctrl.set_value(df.default);
		}
		this.controls[df.fieldname] = ctrl;
		return ctrl;
	}

	_get_values() {
		const vals = {};
		Object.entries(this.controls).forEach(([k, c]) => (vals[k] = c.get_value()));
		return vals;
	}

	// ── Visibility ────────────────────────────────────────────────────────

	show() {
		const outstanding = this.frm.doc.outstanding_amount;
		this.controls.paid_amount?.set_value(outstanding);
		if (this._badgeEl) {
			this._badgeEl.textContent = format_currency(outstanding, this.frm.doc.currency);
		}

		this.overlay.open();
		this.controls.paid_amount?.$input?.focus();
	}

	hide() {
		this.overlay.close();
	}

	// ── Submit ────────────────────────────────────────────────────────────

	async _submit() {
		const vals = this._get_values();
		const errors = [];

		if (!vals.paid_amount || vals.paid_amount <= 0) errors.push(__("Amount must be greater than 0"));
		if (!vals.posting_date) errors.push(__("Date is required"));

		if (errors.length) {
			frappe.msgprint({ title: __("Validation"), indicator: "red", message: errors.join("<br>") });
			return;
		}

		this._submitBtn.disabled = true;
		this._submitBtn.textContent = __("Saving…");

		try {
			// Derive the backend method and param name from the doctype:
			//   "Sales Invoice"   → method: "…sales_invoice.make_quick_payment_entry", param: "sales_invoice"
			//   "Purchase Invoice" → method: "…purchase_invoice.make_quick_payment_entry", param: "purchase_invoice"
			const doctype_key = this.frm.doc.doctype.toLowerCase().replace(/ /g, "_");
			const method = `erpnext.accounts.doctype.${doctype_key}.${doctype_key}.make_quick_payment_entry`;

			const result = await frappe.xcall(method, {
				[doctype_key]: this.frm.doc.name,
				posting_date: vals.posting_date,
				paid_amount: vals.paid_amount,
				mode_of_payment: vals.mode_of_payment || null,
				reference_no: vals.reference_no || null,
			});

			if (result?.name) {
				frappe.show_alert(
					{
						message: __("Payment Entry {0} saved", [
							`<a href="/app/payment-entry/${result.name}">${result.name}</a>`,
						]),
						indicator: "green",
					},
					6
				);
				this.hide();
				this.frm.reload_doc();
			}
		} finally {
			this._submitBtn.disabled = false;
			this._submitBtn.textContent = __("Save Payment Entry");
		}
	}
};
