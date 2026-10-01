import { createApp } from "vue";
import BankReconciliation from "./BankReconciliation.vue";
frappe.provide("erpnext.bank_reconciliation");

const storage_key = (setting) => `bank_reconciliation_page:${setting}:${frappe.session.user}`;

function read_remembered(setting) {
	try {
		return JSON.parse(localStorage.getItem(storage_key(setting)));
	} catch (e) {
		return null;
	}
}

function write_remembered(setting, value) {
	try {
		localStorage.setItem(storage_key(setting), JSON.stringify(value));
	} catch (e) {
		// localStorage unavailable or quota exceeded — non-critical, ignore
	}
}

function get_remembered_bank_account(company) {
	return read_remembered("last_bank_account")?.[company] ?? null;
}

function remember_bank_account(company, bank_account) {
	if (!company || !bank_account) return;
	write_remembered("last_bank_account", {
		...read_remembered("last_bank_account"),
		[company]: bank_account,
	});
}

async function is_usable_bank_account(name, company) {
	if (!name || !company) return false;
	const r = await frappe.db.get_value("Bank Account", name, ["company", "is_company_account", "disabled"]);
	const ba = r?.message;
	return !!(ba && ba.company === company && cint(ba.is_company_account) && !cint(ba.disabled));
}

const DATE_FORMAT = "YYYY-MM-DD";
const DEFAULT_PERIOD = "this month";
const CALENDAR_UNITS = ["week", "month", "quarter", "year"];

const PERIOD_SECTIONS = [
	["Today", "Yesterday"],
	["This Week", "This Month", "This Quarter"],
	["Last Month", "Last Quarter", "Last 90 Days"],
];

// Anchored on the site's date, not the browser's timezone.
function today_moment() {
	return moment(frappe.datetime.get_today(), DATE_FORMAT);
}

function to_date_strings(range) {
	return range.map((date) => date.format(DATE_FORMAT));
}

// Mirrors frappe.utils.get_timespan_date_range. Returns null for anything unresolved.
function get_period_date_range(period) {
	if (period === "today" || period === "yesterday") {
		const day = today_moment().subtract(period === "yesterday" ? 1 : 0, "days");
		return to_date_strings([day, day]);
	}

	const trailing_days = period.match(/^last (\d+) days$/);
	if (trailing_days) {
		const today = today_moment();
		return to_date_strings([today.clone().subtract(cint(trailing_days[1]), "days"), today]);
	}

	const [scope, unit] = period.split(" ");
	if (!CALENDAR_UNITS.includes(unit) || !["this", "last"].includes(scope)) return null;
	const anchor = today_moment().add(scope === "last" ? -1 : 0, unit);
	return to_date_strings([anchor.clone().startOf(unit), anchor.clone().endOf(unit)]);
}

function get_period_sections() {
	return PERIOD_SECTIONS.map((periods) => ({
		group: "",
		hide_label: true,
		options: frappe.ui.filter_utils
			.get_timespan_options(periods)
			.map((option) => ({ ...option, date_range: get_period_date_range(option.value) }))
			.filter((option) => option.date_range),
	}));
}

function find_period(date_range, sections = get_period_sections()) {
	const [from_date, to_date] = date_range || [];
	return sections
		.flatMap((section) => section.options)
		.find((option) => option.date_range[0] === from_date && option.date_range[1] === to_date);
}

// The timespan is remembered rather than the dates, so "This Month" stays
// this month on the next visit instead of pinning the month it was picked in.
function get_initial_date_range() {
	const remembered = read_remembered("last_period");
	return (remembered && get_period_date_range(remembered)) || get_period_date_range(DEFAULT_PERIOD);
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
		this.date_range = get_initial_date_range();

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

		me.add_period_dropdown();

		me.page.add_field({
			fieldtype: "DateRange",
			label: __("Date Range"),
			fieldname: "date_range",
			default: this.date_range,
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
				me.update_period_label();
			},
		});

		this.make_reconciliation_tool();

		me.add_actions();
	}

	add_period_dropdown() {
		const me = this;
		const $wrapper = $('<div class="form-group col-md-2 period-filter"></div>').appendTo(
			me.page.page_form
		);

		me.$period_button = frappe.ui
			.dropdown({
				button: {
					label: __("Period"),
					size: "sm",
					icon_right: "chevron-down",
				},
				options: () => {
					const sections = get_period_sections();
					const selected = find_period(me.date_range, sections);
					return sections.map((section) => ({
						...section,
						options: section.options.map((option) => ({
							label: option.label,
							selected: option === selected,
							onclick: () => me.page.fields_dict.date_range.set_value(option.date_range),
						})),
					}));
				},
			})
			.css({
				width: "100%",
				"justify-content": "space-between",
				"--bt-fill-bg": "var(--surface-gray-2)", // @dokos: the input-xs fill, as an Espresso token
			})
			.appendTo($wrapper);

		// icons.scss centers .icon with margin: 0 auto, which fights this flex row
		me.$period_button.find(".icon").css({ margin: 0, "flex-shrink": 0 });

		me.update_period_label();
	}

	update_period_label() {
		const period = find_period(this.date_range);
		this.$period_button.find(".es-button__label").text(period ? period.label : __("Custom"));
		// A custom range is stored as null so the next visit falls back to the default period.
		write_remembered("last_period", period ? period.value : null);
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
				const today = frappe.datetime.get_today();
				// "This Month" can end after today; the statement never wants a future date
				const end_date = me.date_range && me.date_range[1] < today ? me.date_range[1] : today;
				frappe.set_route("query-report", "Bank Reconciliation Statement", {
					bank_account: me.bank_account,
					report_date: end_date,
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
