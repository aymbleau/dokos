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

	// @dokos: the list overlay hosts the shared panel scaffold (header, scrolling body, sticky footer)
	build() {
		this.panel = erpnext.accounts.mount_drawer_panel(this.wrapper, {});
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

		// @dokos: `currencies` is a Set — `.length` was always undefined, so the check never ran
		if (this.currencies.size > 1) {
			this.display_error(__("Please select transactions linked to the same currency"));
			return false;
		}

		return true;
	}

	// @dokos: selection problems are an Espresso alert in the panel body
	display_error(error) {
		this.panel.$title.text(__("Selection error"));
		this.panel.$body.append(erpnext.dokos.ui.alert({ title: error, theme: "red" }));
		this.panel.$footer.hide();
	}

	// @dokos: the one currency of the checked transactions (a Set has no index)
	get currency() {
		return [...this.currencies][0];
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
		this.render_footer_actions();
	}

	clear_transactions_section() {
		while (this.transactions_list.firstChild) {
			this.transactions_list.removeChild(this.transactions_list.firstChild);
		}
	}

	// @dokos: panel sections instead of Bootstrap utility classes
	make_layout() {
		this.$messages = $(`<div class="dk-panel__section"></div>`).hide();
		this.header_actions_section = $(`<div class="dk-panel__section sidebar-header-actions"></div>`)[0];
		this.tabs_section = $(`<div class="dk-panel__section sidebar-body-transactions"></div>`)[0];

		this.panel.$body.append(this.$messages, this.header_actions_section, this.tabs_section);
		this.panel.$footer.show();
	}

	// @dokos: bank account as the panel title, unallocated amount as a header pill, then the
	// transaction dates and descriptions as meta lines in the body
	render_title() {
		this.panel.$title.text(this.bank_account);
		this.panel.$title.after(
			erpnext.dokos.ui.pill({
				label: format_currency(this.unallocated_amount, this.currency),
				theme: this.unallocated_amount >= 0 ? "green" : "red",
				css_class: "dk-num",
			})
		);

		const $meta = $(`<div class="dk-panel__section"></div>`).prependTo(this.panel.$body);
		$(`<div class="dk-muted"></div>`)
			.text(
				[...new Set(this.checked_items.map((item) => frappe.datetime.str_to_user(item.date)))].join(
					", "
				)
			)
			.appendTo($meta);
		$meta.append(this.make_description(this.checked_items.map((item) => item.description).join(" | ")));
	}

	// @dokos: collapsible description, shared by the header and the document rows
	make_description(text) {
		const $details = $(`<details class="dk-muted"><summary></summary><div></div></details>`);
		$details.find("summary").text(__("Description"));
		$details.find("div").text(text);
		return $details;
	}

	// @dokos: secondary actions are subtle buttons; the solid primary action lives in the footer
	render_header_actions() {
		const $actions = $(`<div class="dk-row"></div>`).appendTo(this.header_actions_section);

		// Auto Reconciliation
		$actions.append(
			erpnext.dokos.ui.button({
				label: __("Auto-reconcile"),
				icon: "sparkles",
				css_class: "sidebar-header-action",
				onclick: () => this.auto_reconcile_transactions(),
			})
		);

		// New Journal entry
		$actions.append(
			erpnext.dokos.ui.button({
				label: __("New journal entry from template"),
				css_class: "sidebar-header-action",
				onclick: () => this.new_journal_entry(),
			})
		);

		// New Document
		this.new_document_div = $(`<span></span>`).appendTo($actions)[0];
		this.add_new_document_button("payment entry");

		const filters = $(`<div class="dk-toolbar"></div>`).appendTo(this.header_actions_section)[0];
		const dates_section = $(`<div class="brm-filter"></div>`).appendTo(filters)[0];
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

		// @dokos: Reconcile from Payment Order
		const po_section = $(`<div class="brm-filter"></div>`).appendTo(filters)[0];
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
	}

	clear_new_document_div() {
		while (this.new_document_div.firstChild) {
			this.new_document_div.removeChild(this.new_document_div.firstChild);
		}
	}

	// @dokos: façade button (keeps .sidebar-header-action)
	add_new_document_button() {
		$(this.new_document_div).append(
			erpnext.dokos.ui.button({
				label: __("New {0}", [__(frappe.unscrub(this.current_tab))]),
				icon: "plus",
				css_class: "sidebar-header-action",
				onclick: () => this.create_new_document(),
			})
		);
	}

	// @dokos: document type switch is a segmented control (was Bootstrap nav-tabs)
	render_tabs() {
		const tabs = [
			{ label: __("Payment Entry"), value: "payment_entry" },
			{ label: __("Journal Entry"), value: "journal_entry" },
			{ label: __("Sales Invoice"), value: "sales_invoice" },
			{ label: __("Purchase Invoice"), value: "purchase_invoice" },
			{ label: __("Expense Claim"), value: "expense_claim" },
		];

		$(`<div class="brm-tabs"></div>`)
			.append(
				erpnext.dokos.ui.tab_buttons({
					label: __("Documents"),
					options: tabs,
					value: this.current_tab,
					on_change: (value) => {
						this.current_tab = value;

						// Render list for selected tab
						this.render_transaction_list();
						this.clear_new_document_div();
						this.add_new_document_button();
					},
				})
			)
			.appendTo(this.tabs_section);

		// Conteneur principal de la liste
		this.transactions_list = $(`<div class="transaction-list"></div>`).appendTo(this.tabs_section)[0];
	}

	// @dokos: candidate documents are dk-table rows (was one Bootstrap card each); the selection
	// shows as a checked box and a highlighted row
	async render_transaction_list() {
		// Sélection des transactions selon l'onglet actif
		const transactions = await this.get_transaction_list(this.current_tab);
		this.clear_transactions_section();

		// Si aucune transaction
		if (!transactions.length) {
			$(this.transactions_list).append(
				erpnext.dokos.ui.empty_state({
					icon: "search",
					title: __("No matching transaction to display"),
				})
			);
			return;
		}

		const $tbody = $(`<tbody></tbody>`);
		$(`<div class="dk-table-wrap"><table class="dk-table"></table></div>`)
			.appendTo(this.transactions_list)
			.find("table")
			.append($tbody);

		// Affichage des transactions
		transactions.forEach((item) => {
			const selected = this.selected_transactions.some((f) => f.name == item.name);
			const amount = item.unreconciled_amount;
			const $row = $(`<tr class="dk-clickable">
				<td class="dk-act"><input type="checkbox" tabindex="-1"></td>
				<td>
					<div class="brm-doc-title"></div>
					<div class="dk-muted brm-doc-meta"></div>
				</td>
				<td class="dk-r"></td>
			</tr>`).appendTo($tbody);

			// Titre (nom du tiers ou titre)
			$row.find(".brm-doc-title").text(item.title || item.party || "");
			// Sous-titre : nom du document + date
			$row.find(".brm-doc-meta").text(
				`${item.name} — ${frappe.datetime.str_to_user(item.posting_date)}`
			);
			// Montant, en rouge s'il est négatif
			$row.find(".dk-r")
				.toggleClass("dk-ink-red", amount < 0)
				.text(format_currency(amount, item.account_currency));

			// Description facultative
			if (item.remarks || item.description) {
				const $details = this.make_description(item.remarks || item.description);
				$details.on("click", (e) => e.stopPropagation());
				$row.children().eq(1).append($details);
			}

			$row.toggleClass("selected", selected).find("input").prop("checked", selected);

			$row.on("click", () => {
				if (!this.selected_transactions.some((f) => f.name == item.name)) {
					this.selected_transactions.push(item);
				} else {
					this.selected_transactions = this.selected_transactions.filter(
						(f) => f.name != item.name
					);
				}
				const is_selected = this.selected_transactions.some((f) => f.name == item.name);
				$row.toggleClass("selected", is_selected).find("input").prop("checked", is_selected);

				this.calculate_selected_amount();
				this.render_footer_actions();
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

	// @dokos: totals on the left of the sticky footer, ONE solid primary action on the right
	render_footer_actions() {
		const total = (label, value) => {
			const $line = $(
				`<div class="brm-total"><span class="dk-muted"></span><span class="dk-num"></span></div>`
			);
			$line.find(".dk-muted").text(label);
			$line.find(".dk-num").text(format_currency(value, this.currency));
			return $line;
		};

		this.panel.$footer.empty().append(
			$(`<div class="brm-totals"></div>`).append(
				total(__("Bank Transaction Total"), this.unallocated_amount),
				total(__("Selected Documents Total"), this.selected_amount)
			),
			erpnext.dokos.ui.button({
				label: __("Reconcile"),
				variant: "solid",
				disabled: !this.selected_transactions.length,
				css_class: "btn-reconcile",
				onclick: () => this.reconcile_transactions(),
			})
		);
	}

	// @dokos: inline outcome banner at the top of the panel body
	show_message(title, theme = "red") {
		this.$messages
			.empty()
			.show()
			.append(erpnext.dokos.ui.alert({ title, theme, dismissible: true }));
		this.$messages[0].scrollIntoView({ block: "nearest" });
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
			this.show_message(__("Please select exactly one Bank Transaction", null, "Bank Transaction"));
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
						indicator: "red", // @dokos: an error, not a success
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
