// Copyright (c) 2019, Dokos SAS and Contributors
// License: See license.txt
frappe.provide("erpnext.accounts");

frappe.listview_settings["Bank Transaction"] = {
	add_fields: ["unallocated_amount"],
	hide_name_column: 1,
	get_indicator: function (doc) {
		if (doc.status === "Unreconciled") {
			return [__("Unreconciled", null, "Bank Transaction"), "orange", "status,=,Unreconciled"];
		} else if (doc.status === "Reconciled") {
			return [__("Reconciled", null, "Bank Transaction"), "green", "status,=,Reconciled"];
		} else if (doc.status === "Closed") {
			return [__("Closed"), "darkgrey", "status,=,Closed"];
		} else if (doc.status === "Pending") {
			return [__("Closed"), "blue", "status,=,Pending"];
		} else if (doc.status === "Settled") {
			return [__("Closed"), "green", "status,=,Settled"];
		}
	},
	onload: function (list_view) {
		frappe.require("bank-transaction-importer.bundle.js", function () {
			frappe.db.get_value("Plaid Settings", "Plaid Settings", "enabled", (r) => {
				if (r && r.enabled == "1") {
					list_view.page.add_menu_item(__("Synchronize this account"), function () {
						new erpnext.accounts.bankTransactionUpload("plaid");
					});
				}
			});
			list_view.page.add_menu_item(__("Upload an ofx statement"), function () {
				new erpnext.accounts.bankTransactionUpload("ofx");
			});
			list_view.page.add_menu_item(__("Upload a csv/xlsx statement"), function () {
				new erpnext.accounts.bankTransactionUpload("csv");
			});
		});

		list_view.bank_transaction_dashboard = new BankTransactionDashboard(list_view);
	},
	refresh: function (list_view) {
		list_view.bank_transaction_dashboard.refresh();
	},
	button: {
		show: () => {
			return frappe.perm.has_perm("Bank Transaction", 0, "write");
		},
		get_description: () => {
			return __("Categorize transaction", null, "Bank Transaction");
		},
		get_label: () => {
			return frappe.utils.icon("tag", "md");
		},
		action: (doc) => {
			const d = new frappe.ui.Dialog({
				title: __("Categorize transaction", null, "Bank Transaction"),
				fields: [
					{
						label: __("Category"),
						fieldname: "category",
						fieldtype: "Link",
						reqd: 1,
						options: "Bank Transaction Category",
						default: doc.category,
					},
				],
				primary_action: () => {
					frappe.db.set_value("Bank Transaction", doc.name, "category", d.get_value("category"));
					d.hide();
				},
			});
			d.show();
		},
	},
	on_row_checked: (list_view) => {
		if (list_view.bank_reconciliation_manager) {
			list_view.bank_reconciliation_manager.refresh();
		} else {
			frappe.require("bank_reconciliation_manager.bundle.js", () => {
				list_view.bank_reconciliation_manager = new erpnext.accounts.bankReconciliationManager({
					list_view: list_view,
				});
				list_view.bank_reconciliation_manager.refresh();
			});
		}
	},
};

class BankTransactionDashboard {
	constructor(list_view) {
		this.list_view = list_view;
		const page_toolbars = list_view.parent.getElementsByClassName("page-toolbar");
		if (!page_toolbars.length) {
			return;
		}
		this.cards = [];
		this.page_toolbar = page_toolbars[0];
		this.data = {};
	}

	refresh() {
		this.build();
	}

	async build() {
		await this.get_data();
		this.page_toolbar.innerHTML = "";

		const report_summary = document.createElement("div");
		report_summary.classList.add("report-summary", "list-summary");

		const reportTitle = document.createElement("div");
		reportTitle.classList.add("text-center", "small", "text-muted", "bold", "pt-2");
		reportTitle.innerText = this.data.bank_account
			? __(
					"{0} on {1}",
					[this.data.bank_account, frappe.datetime.str_to_user(this.data.date)],
					"Bank Transaction List"
			  )
			: __("Filter on a bank account");
		this.page_toolbar.appendChild(reportTitle);

		this.page_toolbar.appendChild(report_summary);

		const difference = this.data.bank_balance.balance - this.data.dokos_balance;
		var chart_data = [
			{
				value: this.data.bank_balance.balance,
				label: __("Closing Balance as per Bank Statement"),
				datatype: "Currency",
				currency: this.data.currency,
			},
			{ type: "separator", value: "-" },
			{
				value: this.data.dokos_balance,
				label: __("Closing Balance as per ERP"),
				datatype: "Currency",
				currency: this.data.currency,
			},
			{ type: "separator", value: "=" },
			{
				value: difference,
				label: __("Difference"),
				datatype: "Currency",
				currency: this.data.currency,
			},
		];

		chart_data.forEach((summary) => {
			let number_card = new NumberCard(summary);
			this.cards.push(number_card);

			report_summary.appendChild(number_card.$card[0]);
		});

		this.cards[4].set_value_color(difference == 0 ? "text-success" : "text-danger");

		this.page_toolbar.classList.remove("hide");
	}

	async get_data() {
		return frappe.call({
			method: "erpnext.accounts.doctype.bank_transaction.bank_transaction.get_balances",
			args: {
				filters: this.list_view.get_filters_for_args(),
			},
			callback: (response) => {
				this.data = response.message;
			},
		});
	}
}

class NumberCard {
	constructor(options) {
		this.$card = frappe.utils.build_summary_item(options);
	}

	set_value(value) {
		this.$card.find("div").text(value);
	}

	set_value_color(color) {
		this.$card.find("div").removeClass("text-danger text-success").addClass(`${color}`);
	}

	set_indicator(color) {
		this.$card.find("span").removeClass("indicator red green").addClass(`indicator ${color}`);
	}
}
