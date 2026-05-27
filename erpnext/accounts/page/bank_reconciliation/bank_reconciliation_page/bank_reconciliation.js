import { createApp } from "vue";
import BankReconciliation from "./BankReconciliation.vue";
frappe.provide("erpnext.bank_reconciliation");

const last_bank_account_storage_key = () =>
	`bank_reconciliation_page:last_bank_account:${frappe.session.user}`;

function get_remembered_bank_account(company) {
	try {
		const raw = localStorage.getItem(last_bank_account_storage_key());
		if (!raw) return null;
		const stored = JSON.parse(raw);
		return stored[company] ?? null;
	} catch (e) {
		return null;
	}
}

function remember_bank_account(company, bank_account) {
	if (!company || !bank_account) return;
	try {
		const key = last_bank_account_storage_key();
		const raw = localStorage.getItem(key);
		const stored = raw ? JSON.parse(raw) : {};
		stored[company] = bank_account;
		localStorage.setItem(key, JSON.stringify(stored));
	} catch (e) {
		// localStorage unavailable or quota exceeded — non-critical, ignore
	}
}

async function is_usable_bank_account(name, company) {
	if (!name || !company) return false;
	const r = await frappe.db.get_value("Bank Account", name, [
		"company",
		"is_company_account",
		"disabled",
	]);
	const ba = r?.message;
	return !!(ba && ba.company === company && cint(ba.is_company_account) && !cint(ba.disabled));
}

async function resolve_default_bank_account(company) {
	if (!company) return null;

	const remembered = get_remembered_bank_account(company);
	if (remembered && (await is_usable_bank_account(remembered, company))) {
		return remembered;
	}

	const r = await frappe.db.get_value(
		"Bank Account",
		{ company, is_default: 1, is_company_account: 1, disabled: 0 },
		"name"
	);
	if (r?.message?.name) return r.message.name;

	const user_default = frappe.defaults.get_user_default("Bank Account");
	if (user_default && (await is_usable_bank_account(user_default, company))) {
		return user_default;
	}

	return null;
}

erpnext.accounts.bankReconciliationPage = class BankReconciliationPage {
	constructor(wrapper) {
		this.parent = wrapper;
		this.page = this.parent.page;

		this.company = frappe.defaults.get_user_default("Company");
		// Fast synchronous guess; init_bank_account() validates and may override.
		this.bank_account = get_remembered_bank_account(this.company);
		this.date_range = [
			frappe.datetime.add_months(frappe.datetime.get_today(), -1),
			frappe.datetime.get_today(),
		];

		this.make();
		this.init_bank_account().catch(() => {});
	}

	async init_bank_account() {
		const resolved = await resolve_default_bank_account(this.company);
		if (resolved !== this.bank_account) {
			// set_value triggers the field's onchange handler, which mutates
			// this.bank_account, remembers it, and emits filter_change.
			this.page.fields_dict.bank_account.set_value(resolved || "");
		}
	}

	make() {
		const me = this;

		me.$main_section = $(`<div class="reconciliation page-main-content"></div>`).appendTo(me.page.main);

		me.page.add_field({
			fieldtype: "Link",
			label: __("Company"),
			fieldname: "company",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
			onchange: async function () {
				if (this.value) {
					me.company = this.value;
					const resolved = await resolve_default_bank_account(this.value);
					// set_value triggers the bank_account onchange handler.
					me.page.fields_dict.bank_account.set_value(resolved || "");
				} else {
					me.company = null;
					me.page.fields_dict.bank_account.set_value("");
				}
			},
		});

		me.page.add_field({
			fieldtype: "Link",
			label: __("Bank Account"),
			fieldname: "bank_account",
			options: "Bank Account",
			default: this.bank_account,
			reqd: 1,
			get_query: function () {
				if (!me.company) {
					frappe.throw(__("Please select company first"));
					return;
				}

				return {
					filters: {
						company: me.company,
					},
				};
			},
			onchange: function () {
				if (this.value) {
					me.bank_account = this.value;
					remember_bank_account(me.company, this.value);
					erpnext.bank_reconciliation.trigger("filter_change", {
						name: "BANK_ACCOUNT",
						value: me.bank_account,
					});
				} else {
					me.bank_account = null;
				}
			},
		});

		me.page.add_field({
			fieldtype: "DateRange",
			label: __("Date Range"),
			fieldname: "date_range",
			default: [
				frappe.datetime.add_months(frappe.datetime.get_today(), -1),
				frappe.datetime.get_today(),
			],
			reqd: 1,
			onchange: function () {
				if (this.value) {
					me.date_range = this.value;
					erpnext.bank_reconciliation.trigger("filter_change", {
						name: "DATE_RANGE",
						value: me.date_range,
					});
				} else {
					me.date_range = null;
				}
			},
		});

		this.make_reconciliation_tool();

		me.add_actions();
	}

	make_reconciliation_tool() {
		const app = createApp(BankReconciliation, {
			bank_account: this.bank_account,
			date_range: this.date_range,
		});
		window.SetVueGlobals(app);
		app.mount(this.$main_section[0]);
	}

	add_actions() {
		const me = this;
		frappe.require("bank-transaction-importer.bundle.js", function () {
			me.page.add_action_item(__("Go to Bank Reconciliation Statement"), function () {
				frappe.set_route("query-report", "Bank Reconciliation Statement", {
					bank_account: me.bank_account,
					report_date: me.date_range ? me.date_range[1] : frappe.datetime.now_date(),
				});
			});

			frappe.db.get_value("Plaid Settings", "Plaid Settings", "enabled", (r) => {
				if (r && r.enabled === "1") {
					me.page.add_action_item(__("Synchronize this account"), function () {
						new erpnext.accounts.bankTransactionUpload("plaid");
					});
				}
			});
			me.page.add_action_item(__("Upload an ofx statement"), function () {
				new erpnext.accounts.bankTransactionUpload("ofx");
			});
			me.page.add_action_item(__("Upload a csv/xlsx statement"), function () {
				new erpnext.accounts.bankTransactionUpload("csv");
			});
		});
	}
};
