// Copyright (c) 2026, Dokos SAS and Contributors
// For license information, please see license.txt

import { createApp } from "vue";
import CashFlowForecast from "./CashFlowForecast.vue";

frappe.provide("erpnext.accounts");
frappe.provide("erpnext.cash_flow_forecast");

erpnext.accounts.cashFlowForecastPage = class CashFlowForecastPage {
	constructor(wrapper) {
		this.parent = wrapper;
		this.page = this.parent.page;

		this.filters = {
			company: frappe.defaults.get_user_default("Company"),
			bank_account: null,
			period_end_date: frappe.datetime.add_months(frappe.datetime.month_start(), 6),
			granularity: "Monthly",
			scenario: null,
			compare_scenario: null,
		};

		this.make();
	}

	make() {
		this.$main_section = $('<div class="cash-flow-forecast page-main-content"></div>').appendTo(
			this.page.main
		);

		this.add_filter_fields();
		this.mount();
		this.add_actions();
	}

	emit_filter_change() {
		erpnext.cash_flow_forecast.trigger("filter_change", { ...this.filters });
	}

	add_filter_fields() {
		const me = this;

		const on_change = (fieldname) =>
			function () {
				me.filters[fieldname] = this.value || null;
				me.emit_filter_change();
			};

		this.page.add_field({
			fieldtype: "Link",
			label: __("Company"),
			fieldname: "company",
			options: "Company",
			default: this.filters.company,
			reqd: 1,
			onchange: function () {
				if (this.value && this.value !== me.filters.company) {
					me.filters.company = this.value;
					me.page.fields_dict.bank_account.set_value("");
					me.emit_filter_change();
				}
			},
		});

		this.page.add_field({
			fieldtype: "Link",
			label: __("Bank Account"),
			fieldname: "bank_account",
			options: "Bank Account",
			get_query: () => ({
				filters: { company: me.filters.company, is_company_account: 1, disabled: 0 },
			}),
			onchange: on_change("bank_account"),
		});

		this.page.add_field({
			fieldtype: "Date",
			label: __("End Date"),
			fieldname: "period_end_date",
			default: this.filters.period_end_date,
			reqd: 1,
			onchange: function () {
				if (this.value) {
					me.filters.period_end_date = this.value;
					me.emit_filter_change();
				}
			},
		});

		this.page.add_field({
			fieldtype: "Select",
			label: __("Granularity"),
			fieldname: "granularity",
			options: [
				{ value: "Weekly", label: __("Weekly") },
				{ value: "Monthly", label: __("Monthly") },
			],
			default: "Monthly",
			onchange: function () {
				me.filters.granularity = this.value || "Monthly";
				me.emit_filter_change();
			},
		});

		this.page.add_field({
			fieldtype: "Link",
			label: __("Scenario"),
			fieldname: "scenario",
			options: "Cash Flow Forecast Scenario",
			onchange: on_change("scenario"),
		});

		this.page.add_field({
			fieldtype: "Link",
			label: __("Compare With"),
			fieldname: "compare_scenario",
			options: "Cash Flow Forecast Scenario",
			onchange: on_change("compare_scenario"),
		});
	}

	mount() {
		const app = createApp(CashFlowForecast, { initial_filters: { ...this.filters } });
		window.SetVueGlobals(app);
		this.$component = app.mount(this.$main_section[0]);
	}

	add_actions() {
		this.page.add_action_item(__("Export as CSV"), () => {
			erpnext.cash_flow_forecast.trigger("export_csv");
		});
		this.page.add_action_item(__("New Forecast Entry"), () => {
			erpnext.cash_flow_forecast.trigger("new_entry");
		});
		this.page.add_action_item(__("Open Report View"), () => {
			frappe.set_route("query-report", "Cash Flow Budget");
		});
	}
};
