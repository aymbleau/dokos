<template>
	<div class="cash-flow-forecast-app">
		<div v-if="error" class="alert alert-danger mt-4">{{ error }}</div>

		<div v-if="alerts.length" class="alert alert-warning mt-4 mb-0">
			<strong>{{ __("Cash threshold alert") }}</strong>
			{{
				__("The projected balance falls below {0} in {1} period(s), first in {2}.", [
					format_currency(threshold, currency),
					String(alerts.length),
					alerts[0].period,
				])
			}}
		</div>

		<ForecastKpis v-if="data" :kpis="data.kpis" :currency="currency" :threshold="threshold" />

		<ForecastChart
			v-if="data"
			:chart="data.chart"
			:compare="data.compare || null"
			:threshold="threshold"
			:currency="currency"
		/>

		<ForecastGrid
			v-if="data"
			:columns="data.columns"
			:rows="data.rows"
			:currency="currency"
			:loading="loading"
			@add-entry="add_entry"
			@delete-entry="delete_entry"
		/>

		<div v-if="loading" class="text-muted text-center my-5">{{ __("Loading...") }}</div>
	</div>
</template>

<script>
import ForecastKpis from "./ForecastKpis.vue";
import ForecastChart from "./ForecastChart.vue";
import ForecastGrid from "./ForecastGrid.vue";

export default {
	name: "CashFlowForecast",
	components: { ForecastKpis, ForecastChart, ForecastGrid },
	props: {
		initial_filters: { type: Object, required: true },
	},
	data() {
		return {
			filters: { ...this.initial_filters },
			data: null,
			loading: false,
			error: null,
		};
	},
	computed: {
		currency() {
			return this.data?.currency;
		},
		threshold() {
			return this.data?.threshold || 0;
		},
		alerts() {
			return this.data?.alerts || [];
		},
	},
	created() {
		erpnext.cash_flow_forecast.on("filter_change", (filters) => {
			this.filters = { ...filters };
			this.fetch();
		});
		erpnext.cash_flow_forecast.on("export_csv", () => this.export_csv());
		erpnext.cash_flow_forecast.on("new_entry", () => this.add_entry());
		this.fetch();
	},
	methods: {
		async fetch() {
			if (!this.filters.company) return;

			this.loading = true;
			this.error = null;
			try {
				const { message } = await frappe.call({
					method: "erpnext.accounts.cash_flow_forecast.api.get_forecast",
					args: { filters: this.filters },
				});
				this.data = message;
			} catch (e) {
				this.error = __("Could not load the forecast");
			} finally {
				this.loading = false;
			}
		},
		add_entry(category = null) {
			const new_doc = frappe.model.get_new_doc("Cash Flow Forecast Entry");
			new_doc.company = this.filters.company;
			new_doc.scenario = this.filters.scenario;
			new_doc.category = category;

			frappe.ui.form.make_quick_entry(
				"Cash Flow Forecast Entry",
				() => this.fetch(),
				null,
				new_doc,
				null
			);
		},
		async delete_entry(docname) {
			await frappe.db.delete_doc("Cash Flow Forecast Entry", docname);
			this.fetch();
		},
		export_csv() {
			if (!this.data) return;

			const strip = (html) => frappe.utils.strip_html(html || "").trim();

			const header = this.data.columns.map((col) => col.label || "");
			const lines = [header];
			for (const row of this.data.rows) {
				lines.push(
					this.data.columns.map((col) => {
						const value = row[col.fieldname];
						if (col.fieldname === "label") return strip(value);
						return value == null ? "" : String(value);
					})
				);
			}

			const csv = lines
				.map((line) => line.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(","))
				.join("\n");
			const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
			const link = document.createElement("a");
			link.href = URL.createObjectURL(blob);
			link.download = `cash-flow-forecast-${this.filters.company}.csv`;
			link.click();
			URL.revokeObjectURL(link.href);
		},
	},
};
</script>
