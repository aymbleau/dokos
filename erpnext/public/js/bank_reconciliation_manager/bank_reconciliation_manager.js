import { show_auto_reconciliation_proposals } from "../../../accounts/page/bank_reconciliation/auto_reconciliation_proposals.js"; // @dokos

frappe.provide("erpnext.accounts");

erpnext.accounts.bankReconciliationManager = class BankReconciliationManager {
	/**
	 * @param opts - Frappe List View context
	 **/
	constructor(opts) {
		Object.assign(this, opts);
		this.wrapper = this.list_view.list_sidebar_overlay;
		this.checked_items = [];
		this.unallocated_amount = 0.0;
		this.selected_amount = 0.0;
		this.date_range = [
			frappe.datetime.add_months(frappe.datetime.nowdate(), -3),
			frappe.datetime.nowdate(),
		];
		this.current_tab = "payment_entry";
	}

	refresh() {
		this.bank_account = null;
		this.selected_transactions = [];
		this.checked_items = this.list_view.get_checked_items();
		this.currencies = new Set(this.checked_items.map((item) => item.currency));
		this.unallocated_amount = this.checked_items.reduce(
			(amount, item) => amount + item.unallocated_amount,
			0.0
		);

		if (this.checked_items.length) {
			this.list_view.list_sidebar_overlay.open_width = frappe.is_mobile() ? "80%" : "40%";
			this.list_view.list_sidebar_overlay.open();
			this.build();
		} else {
			this.list_view.list_sidebar_overlay.close();
		}
	}

	build() {
		this.clear_sidebar();
		const no_errors = this.validate_checked_transactions();

		if (no_errors) {
			this.render_layout();
		}
	}

	validate_checked_transactions() {
		// Check if same bank account
		for (const item of this.checked_items) {
			if (!this.bank_account) {
				this.bank_account = item.bank_account;
			} else if (this.bank_account != item.bank_account) {
				this.display_error(__("Please select transactions linked to the same bank account"));
				return false;
			}

			if (item.status != "Unreconciled") {
				this.display_error(__("Please select only unreconciled transactions"));
				return false;
			}
		}

		if (this.currencies.length > 1) {
			this.display_error(__("Please select transactions linked to the same currency"));
			return false;
		}

		return true;
	}

	display_error(error) {
		const error_div = document.createElement("div");
		error_div.className = "flex h-100";
		const emptyMsg = document.createElement("div");
		emptyMsg.className = "text-muted small m-auto";
		emptyMsg.textContent = error;
		error_div.appendChild(emptyMsg);
		this.wrapper.mainSection.appendChild(error_div);

		const title = document.createElement("div");
		title.classList.add("sidebar-title", "font-weight-bold", "flex", "justify-content-between");
		title.innerText = __("Selection error");
		this.wrapper.titleSection.appendChild(title);
	}

	calculate_selected_amount() {
		this.selected_amount = this.selected_transactions.reduce(
			(amount, transaction) => amount + transaction.unreconciled_amount,
			0.0
		);
	}

	render_layout() {
		this.make_layout();
		this.render_title();
		this.render_header_actions();
		this.render_tabs();
		this.render_transaction_list();
	}

	clear_sidebar() {
		while (this.wrapper.titleSection.firstChild) {
			this.wrapper.titleSection.removeChild(this.wrapper.titleSection.firstChild);
		}

		while (this.wrapper.mainSection.firstChild) {
			this.wrapper.mainSection.removeChild(this.wrapper.mainSection.firstChild);
		}

		while (this.wrapper.bottomSection.firstChild) {
			this.wrapper.bottomSection.removeChild(this.wrapper.bottomSection.firstChild);
		}
	}

	clear_transactions_section() {
		while (this.transactions_list.firstChild) {
			this.transactions_list.removeChild(this.transactions_list.firstChild);
		}
	}

	make_layout() {
		// Important : mainSection doit grandir dans wrapper (qui est déjà flex-column)
		this.wrapper.mainSection.className =
			"list-overlay-body d-flex flex-column flex-grow-1 overflow-hidden p-2";

		// bottomSection reste normal
		this.wrapper.bottomSection.className = "list-overlay-footer border-top bg-white p-0";

		// Header actions
		this.header_actions_section = document.createElement("div");
		this.header_actions_section.className = "sidebar-header-actions py-2";

		// Section centrale scrollable
		this.tabs_section = document.createElement("div");
		this.tabs_section.className = "sidebar-body-transactions overflow-auto flex-grow-1";

		// Section d'action en bas
		this.actions_section = document.createElement("div");
		this.actions_section.className = "sidebar-body-actions p-3";

		this.footer_actions_section = document.createElement("div");
		this.primary_action_section = document.createElement("div");
		this.actions_section.appendChild(this.footer_actions_section);
		this.actions_section.appendChild(this.primary_action_section);

		this.wrapper.mainSection.appendChild(this.header_actions_section);
		this.wrapper.mainSection.appendChild(this.tabs_section);
		this.wrapper.bottomSection.appendChild(this.actions_section);

		this.wrapper.bottomSection.style.display = "block";
	}

	render_title() {
		const section = document.createElement("div");

		// Titre principal (compte bancaire)
		const title = document.createElement("div");
		title.classList.add("sidebar-title", "font-weight-bold", "flex", "justify-content-between");
		const left_title = document.createElement("div");
		left_title.innerText = this.bank_account;

		const amount_section = document.createElement("div");
		amount_section.classList.add(this.unallocated_amount >= 0 ? "green" : "red", "amount-pill");
		amount_section.innerText = format_currency(this.unallocated_amount, this.currencies[0]);

		title.appendChild(left_title);
		title.appendChild(amount_section);

		// Dates
		const subtitle = document.createElement("div");
		subtitle.innerText = [
			...new Set(this.checked_items.map((item) => frappe.datetime.str_to_user(item.date))),
		].join(", ");

		// Élément rétractable : <details>/<summary>
		const collapsible = document.createElement("details");
		const summary = document.createElement("summary");
		summary.innerText = __("Description");
		summary.classList.add("text-muted", "small");

		const description = document.createElement("div");
		description.classList.add("text-muted", "small", "mt-1");
		description.innerText = this.checked_items.map((item) => item.description).join(" | ");

		collapsible.appendChild(summary);
		collapsible.appendChild(description);

		// Ajout des éléments à la section
		section.appendChild(title);
		section.appendChild(subtitle);
		section.appendChild(collapsible);

		// Ajout au wrapper
		this.wrapper.titleSection.innerHTML = ""; // Efface l'ancien contenu si nécessaire
		this.wrapper.titleSection.appendChild(section);
	}

	render_header_actions() {
		// Auto Reconciliation
		const section = document.createElement("div");
		section.className = "flex justify-content-start";
		const auto_reconcile_button = document.createElement("button");
		auto_reconcile_button.className = "btn-primary btn mr-2";
		auto_reconcile_button.classList.add("sidebar-header-action");
		auto_reconcile_button.innerText = __("Auto-reconcile");

		auto_reconcile_button.addEventListener("click", (e) => {
			this.auto_reconcile_transactions();
		});

		section.appendChild(auto_reconcile_button);

		// New Journal entry
		const journal_entry_button = document.createElement("button");
		journal_entry_button.className = "btn-secondary btn mr-2";
		journal_entry_button.classList.add("sidebar-header-action");
		journal_entry_button.innerText = __("New journal entry from template");

		journal_entry_button.addEventListener("click", (e) => {
			this.new_journal_entry();
		});

		section.appendChild(journal_entry_button);

		// New Document
		this.new_document_div = document.createElement("div");
		section.appendChild(this.new_document_div);
		this.add_new_document_button("payment entry");

		const dates_section = document.createElement("div");
		dates_section.classList.add("text-center", "my-2", "pt-2");
		const input = frappe.ui.form.make_control({
			df: {
				fieldtype: "DateRange",
				fieldname: "date_filter",
				label: __("Filter by dates"),
				default: this.date_range,
				change: () => {
					this.date_range = input.get_value();
					this.render_transaction_list();
				},
			},
			parent: dates_section,
		});
		input.set_value(this.date_range);
		input.refresh();

		this.header_actions_section.appendChild(section);
		this.header_actions_section.appendChild(dates_section);

		// @dokos: Reconcile from Payment Order
		const po_section = document.createElement("div");
		po_section.classList.add("text-center", "my-2", "pt-2");
		const po_input = frappe.ui.form.make_control({
			df: {
				fieldtype: "Link",
				fieldname: "payment_order",
				options: "Payment Order",
				label: __("Reconcile from Payment Order", null, "Bank Transaction"),
				get_query: () => ({
					filters: {
						docstatus: 1,
						payment_order_type: ["in", ["Purchase Invoice", "Payment Entry"]],
						status: ["!=", "Executed"],
					},
				}),
				change: () => {
					const po_name = po_input.get_value();
					if (po_name) {
						this.reconcile_from_payment_order(po_name);
					}
				},
			},
			parent: po_section,
		});
		po_input.refresh();
		this.header_actions_section.appendChild(po_section);
	}

	clear_new_document_div() {
		while (this.new_document_div.firstChild) {
			this.new_document_div.removeChild(this.new_document_div.firstChild);
		}
	}

	add_new_document_button() {
		const new_doc_button = document.createElement("button");
		new_doc_button.className = "btn-secondary btn";
		new_doc_button.classList.add("sidebar-header-action");
		new_doc_button.innerText = __("New {0}", [__(frappe.unscrub(this.current_tab))]);

		new_doc_button.addEventListener("click", () => {
			this.create_new_document();
		});
		this.new_document_div.appendChild(new_doc_button);
	}

	render_tabs() {
		const navTabs = document.createElement("ul");
		navTabs.className = "nav nav-tabs mb-2 pt-2";
		navTabs.setAttribute("role", "tablist");

		const tabs = [
			{
				label: __("Payment Entry"),
				value: "payment_entry",
				active: this.current_tab == "payment_entry",
			},
			{
				label: __("Journal Entry"),
				value: "journal_entry",
				active: this.current_tab == "journal_entry",
			},
			{
				label: __("Sales Invoice"),
				value: "sales_invoice",
				active: this.current_tab == "sales_invoice",
			},
			{
				label: __("Purchase Invoice"),
				value: "purchase_invoice",
				active: this.current_tab == "purchase_invoice",
			},
			{
				label: __("Expense Claim"),
				value: "expense_claim",
				active: this.current_tab == "expense_claim",
			},
		];

		tabs.forEach((tab) => {
			const li = document.createElement("li");
			li.className = "nav-item";

			const a = document.createElement("a");
			a.className = "nav-link" + (tab.active ? " active" : "");
			a.dataset.tab = tab.value;
			a.textContent = tab.label;
			a.href = "#";

			a.addEventListener("click", (e) => {
				e.preventDefault();

				// Remove 'active' class from all tabs
				const allLinks = navTabs.querySelectorAll(".nav-link");
				allLinks.forEach((link) => link.classList.remove("active"));

				// Add 'active' to the clicked tab
				a.classList.add("active");
				this.current_tab = tab.value;

				// Render list for selected tab
				this.render_transaction_list();
				this.clear_new_document_div();
				this.add_new_document_button();
			});

			li.appendChild(a);
			navTabs.appendChild(li);
		});

		this.tabs_section.appendChild(navTabs);

		// Conteneur principal de la liste
		this.transactions_list = document.createElement("div");
		this.transactions_list.className = "transaction-list my-3 h-100";
		this.tabs_section.appendChild(this.transactions_list);
	}

	async render_transaction_list() {
		this.clear_transactions_section();

		// Sélection des transactions selon l'onglet actif
		const transactions = await this.get_transaction_list(this.current_tab);

		// Si aucune transaction
		if (!transactions.length) {
			const emptySection = document.createElement("div");
			emptySection.className = "flex h-100";
			const emptyMsg = document.createElement("div");
			emptyMsg.className = "text-muted small m-auto";
			emptyMsg.textContent = __("No matching transaction to display");
			emptySection.appendChild(emptyMsg);
			this.transactions_list.appendChild(emptySection);
			return;
		}

		// Affichage des transactions
		transactions.forEach((item) => {
			const card = document.createElement("div");
			card.className = "card mx-3 p-3 border d-flex flex-column gap-2 shadow-sm";

			const topRow = document.createElement("div");
			topRow.className = "d-flex justify-content-between align-items-center";

			// Titre (nom du tiers ou titre)
			const nameDiv = document.createElement("div");
			const nameStrong = document.createElement("strong");
			nameStrong.textContent = item.title || item.party || "";
			nameDiv.appendChild(nameStrong);

			// Montant avec couleur dynamique
			const detailDiv = document.createElement("div");
			const amount = item.unreconciled_amount;
			detailDiv.classList.add("amount-pill", amount >= 0 ? "green" : "red");
			detailDiv.textContent = format_currency(amount, item.account_currency);

			topRow.appendChild(nameDiv);
			topRow.appendChild(detailDiv);

			// Sous-titre : nom du document + date
			const subtitleDiv = document.createElement("div");
			subtitleDiv.classList.add("text-muted", "small", "text-break");
			subtitleDiv.textContent = `${item.name} — ${frappe.datetime.str_to_user(item.posting_date)}`;

			card.appendChild(topRow);
			card.appendChild(subtitleDiv);

			// Description facultative
			if (item.remarks || item.description) {
				// Élément rétractable : <details>/<summary>
				const collapsible = document.createElement("details");
				const summary = document.createElement("summary");
				summary.innerText = __("Description");
				summary.classList.add("text-muted", "small");

				const description = document.createElement("div");
				description.classList.add("text-muted", "small", "mt-1");
				description.textContent = item.remarks || item.description;

				collapsible.appendChild(summary);
				collapsible.appendChild(description);

				card.appendChild(collapsible);
			}

			this.transactions_list.appendChild(card);

			card.addEventListener("click", (e) => {
				//e.preventDefault();

				if (!this.selected_transactions.includes(item)) {
					this.selected_transactions.push(item);
					card.classList.add("selected");
				} else {
					this.selected_transactions = this.selected_transactions.filter(
						(f) => f.name != item.name
					);
					card.classList.remove("selected");
				}

				this.calculate_selected_amount();
				this.render_footer_actions();
				this.render_primary_action_button();
			});
		});
	}

	get_transaction_list(tab = "Payment Entry", match = true) {
		return frappe.xcall("erpnext.accounts.doctype.bank_transaction.match.get_payments", {
			bank_transactions: this.checked_items,
			document_type: tab,
			from_date: this.date_range[0],
			to_date: this.date_range[1],
		});
	}

	render_footer_actions() {
		// Comparison
		this.comparison_section = document.createElement("div");
		this.comparison_section.className = "sidebar-section mt-3";

		const bank_transaction_section = document.createElement("div");
		bank_transaction_section.className = "flex justify-content-between";
		const bank_transaction_label = document.createElement("strong");
		bank_transaction_label.innerText = __("Bank Transaction Total");
		const bank_transaction_total = document.createElement("span");
		bank_transaction_total.innerText = format_currency(this.unallocated_amount, this.currencies[0]);

		bank_transaction_section.appendChild(bank_transaction_label);
		bank_transaction_section.appendChild(bank_transaction_total);

		const documents_section = document.createElement("div");
		documents_section.className = "flex justify-content-between";
		const documents_label = document.createElement("strong");
		documents_label.innerText = __("Selected Documents Total");
		const documents_total = document.createElement("span");
		documents_total.innerText = format_currency(this.selected_amount, this.currencies[0]);

		documents_section.appendChild(documents_label);
		documents_section.appendChild(documents_total);

		this.comparison_section.innerHTML = "";
		this.footer_actions_section.innerHTML = "";
		this.comparison_section.appendChild(bank_transaction_section);
		this.comparison_section.appendChild(documents_section);
		this.footer_actions_section.appendChild(this.comparison_section);
	}

	render_primary_action_button() {
		if (!this.selected_transactions.length) {
			this.clear_primary_action_button();
			return;
		}

		if (!this.primary_action_section.firstChild) {
			this.primary_btn_section = document.createElement("div");
			this.primary_btn_section.className = "sidebar-section mt-3";

			const button = document.createElement("button");
			button.className = "btn btn-primary btn-block btn-reconcile";
			button.textContent = __("Reconcile");

			button.addEventListener("click", () => {
				this.reconcile_transactions();
			});

			this.primary_action_section.appendChild(button);
			this.primary_action_section.appendChild(this.primary_btn_section);
		}
	}

	clear_primary_action_button() {
		while (this.primary_action_section.firstChild) {
			this.primary_action_section.removeChild(this.primary_action_section.firstChild);
		}
	}

	reconcile_transactions() {
		frappe.call({
			method: "erpnext.accounts.doctype.bank_transaction.bank_reconciliation.reconcile",
			args: {
				bank_transactions: this.checked_items,
				documents: this.selected_transactions,
			},
			callback: (r) => {
				if (!r.exc) {
					frappe.show_alert({
						message: __(`Transaction successfully reconciled`),
						indicator: "green",
					});
					this.render_transaction_list();
					this.list_view.refresh();
				}
			},
		});
	}

	auto_reconcile_transactions() {
		frappe.show_alert({ message: __(`Automatic reconciliation in progress`), indicator: "green" });
		frappe.call({
			method: "erpnext.accounts.doctype.bank_transaction.auto_reconciliation.auto_reconcile",
			args: {
				bank_transactions: this.checked_items,
			},
			callback: (r) => {
				if (!r.exc) {
					// @dokos
					const summary = r.message || {};
					let message = __("Automatic reconciliation completed");
					if (summary.skipped) {
						message +=
							"<br>" +
							__("{0} transaction(s) left for manual reconciliation (ambiguous match)", [
								summary.skipped,
							]);
					}
					if (summary.proposals?.length) {
						message += "<br>" + __("{0} proposal(s) to review", [summary.proposals.length]);
					}
					const needs_attention = summary.skipped || summary.proposals?.length;
					frappe.show_alert({ message, indicator: needs_attention ? "orange" : "green" });
					this.render_transaction_list();
					this.list_view.refresh();
					show_auto_reconciliation_proposals(summary.proposals, () => {
						this.render_transaction_list();
						this.list_view.refresh();
					});
				}
			},
		});
	}

	reconcile_from_payment_order(payment_order_name) {
		// @dokos
		if (this.checked_items.length !== 1) {
			frappe.msgprint(__("Please select exactly one Bank Transaction", null, "Bank Transaction"));
			return;
		}

		frappe.call({
			method: "erpnext.accounts.doctype.bank_transaction.bank_reconciliation.reconcile_from_payment_order",
			args: {
				bank_transaction_name: this.checked_items[0].name,
				payment_order_name: payment_order_name,
			},
			callback: (r) => {
				if (!r.exc) {
					frappe.show_alert({
						message: __("Reconciliation successful", null, "Bank Transaction"),
						indicator: "green",
					});
					this.list_view.refresh();
				}
			},
		});
	}

	async new_journal_entry() {
		let data = [];
		const bank_account_gl = await frappe.db.get_value("Bank Account", this.bank_account, "account");
		const dialog = new frappe.ui.Dialog({
			size: "large",
			fields: [
				{
					fieldname: "journal_entry_template",
					fieldtype: "Link",
					options: "Journal Entry Template",
					label: __("Journal Entry Template"),
					reqd: 1,
					onchange: () => {
						const values = dialog.get_values();
						update_preview_table(values);
					},
					get_query: () => ({
						query: "erpnext.accounts.doctype.journal_entry_template.journal_entry_template.get_bank_journal_entry_template",
						filters: {
							bank_account: bank_account_gl.message.account,
						},
					}),
				},
				{
					fieldname: "journal_entry_preview",
					fieldtype: "Table",
					label: __("Journal Entry"),
					get_data: () => {
						return data;
					},
					in_place_edit: true,
					cannot_add_rows: true,
					fields: [
						{
							fieldname: "account",
							fieldtype: "Link",
							options: "Account",
							label: __("Account"),
							in_list_view: 1,
						},
						{
							fieldname: "party_type",
							fieldtype: "Link",
							options: "Doctype",
							label: __("Party Type"),
							hidden: 1,
						},
						{
							fieldname: "party",
							fieldtype: "Dynamic Link",
							options: "party_type",
							label: __("Party"),
							hidden: 1,
						},
						{
							fieldname: "project",
							fieldtype: "Link",
							options: "Project",
							label: __("Project"),
							hidden: 1,
						},
						{
							fieldname: "cost_center",
							fieldtype: "Link",
							options: "Cost Center",
							label: __("Cost Center"),
							hidden: 1,
						},
						{
							fieldname: "debit",
							fieldtype: "Currency",
							label: __("Debit"),
							in_list_view: 1,
							onchange: function () {
								set_totals();
							},
						},
						{
							fieldname: "credit",
							fieldtype: "Currency",
							label: __("Credit"),
							in_list_view: 1,
							onchange: () => {
								set_totals();
							},
						},
					],
				},
				{
					fieldname: "section_break",
					fieldtype: "Section Break",
				},
				{
					fieldname: "debit",
					fieldtype: "Currency",
					label: __("Total Debit"),
					read_only: 1,
				},
				{
					fieldname: "column_break",
					fieldtype: "Column Break",
				},
				{
					fieldname: "credit",
					fieldtype: "Currency",
					label: __("Total Credit"),
					read_only: 1,
				},
			],
			title: __("Make a new entry and reconcile it"),
			primary_action_label: __("Create and reconcile"),
			primary_action: () => {
				set_totals();
				const values = dialog.get_values();
				const precision =
					cint(frappe.boot.sysdefaults && frappe.boot.sysdefaults.float_precision) || 2;
				if (flt(values.debit, precision) != flt(values.credit, precision)) {
					frappe.show_alert({
						message: __(`Total debit should be equal to total credit`),
						indicator: "green",
					});
					return;
				}

				frappe
					.call({
						method: "erpnext.accounts.doctype.bank_transaction.bank_reconciliation.make_journal_entry_and_reconcile",
						args: {
							template: dialog.get_values(),
							bank_account: this.bank_account,
							transactions: this.checked_items,
						},
					})
					.then(() => {
						frappe.show_alert({
							message: __(`Voucher created and automatically reconciled`),
							indicator: "green",
						});
						this.render_transaction_list();
						this.list_view.refresh();
					});
				dialog.hide();
			},
		});
		dialog.show();

		const update_preview_table = async (values) => {
			data = [];
			if (!values.journal_entry_template) {
				dialog.fields_dict.journal_entry_preview.grid.refresh();
				return;
			}

			await frappe.model.with_doctype("Journal Entry Template");
			await frappe.model.with_doc("Journal Entry Template", values.journal_entry_template);
			const doc = frappe.get_doc("Journal Entry Template", values.journal_entry_template);

			let total_allocated = false;
			const total_amount = this.checked_items.reduce(
				(prev, curr) => prev + curr.unallocated_amount,
				0.0
			);

			doc.accounts.forEach((row) => {
				console.log(row);
				if (bank_account_gl.message.account == row.account) {
					data.push({
						account: row.account,
						party_type: row.party_type,
						party: row.party,
						cost_center: row.cost_center,
						project: row.project,
						debit: total_amount > 0 ? Math.abs(total_amount) : 0.0,
						credit: total_amount < 0 ? Math.abs(total_amount) : 0.0,
					});
				} else {
					data.push({
						account: row.account,
						party_type: row.party_type,
						party: row.party,
						cost_center: row.cost_center,
						project: row.project,
						debit: total_amount < 0 && !total_allocated ? Math.abs(total_amount) : 0.0,
						credit: total_amount > 0 && !total_allocated ? Math.abs(total_amount) : 0.0,
					});
					if (!total_allocated) {
						total_allocated = true;
					}
				}
			});
			set_totals();
			dialog.fields_dict.journal_entry_preview.grid.refresh();
		};

		const set_totals = () => {
			const values = dialog.get_values();
			dialog.set_value(
				"debit",
				values.journal_entry_preview.reduce((prev, curr) => prev + curr.debit, 0.0)
			);
			dialog.set_value(
				"credit",
				values.journal_entry_preview.reduce((prev, curr) => prev + curr.credit, 0.0)
			);
		};
	}

	create_new_document() {
		if (this.current_tab == "payment_entry") {
			frappe
				.xcall("erpnext.accounts.doctype.bank_transaction.bank_transaction.make_new_document", {
					document_type: frappe.unscrub(this.current_tab),
					transactions: this.checked_items,
				})
				.then((r) => {
					const doclist = frappe.model.sync(r);
					frappe.set_route("Form", doclist[0].doctype, doclist[0].name);
				});
		} else {
			frappe.new_doc(frappe.unscrub(this.current_tab));
		}
	}
};
