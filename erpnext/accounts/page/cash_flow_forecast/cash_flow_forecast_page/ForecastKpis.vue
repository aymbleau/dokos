<template>
	<div class="forecast-kpis row mt-4">
		<div v-for="kpi in cards" :key="kpi.label" class="col-sm-6 col-lg-3 mb-3">
			<div class="forecast-kpi-card" :class="{ 'forecast-kpi-danger': kpi.danger }">
				<div class="forecast-kpi-label text-muted">{{ kpi.label }}</div>
				<div class="forecast-kpi-value">{{ kpi.value }}</div>
				<div v-if="kpi.hint" class="forecast-kpi-hint text-muted">{{ kpi.hint }}</div>
			</div>
		</div>
	</div>
</template>

<script>
export default {
	name: "ForecastKpis",
	props: {
		kpis: { type: Object, required: true },
		currency: { type: String, default: null },
		threshold: { type: Number, default: 0 },
	},
	computed: {
		cards() {
			return [
				{
					label: __("Current Balance"),
					value: format_currency(this.kpis.opening_balance, this.currency),
				},
				{
					label: __("Projected Closing Balance"),
					value: format_currency(this.kpis.closing_balance, this.currency),
					danger: this.kpis.closing_balance < this.threshold,
				},
				{
					label: __("Lowest Projected Balance"),
					value: format_currency(this.kpis.lowest_balance, this.currency),
					hint: this.kpis.lowest_balance_period,
					danger: this.kpis.lowest_balance < this.threshold,
				},
				{
					label: __("Minimum Cash Threshold"),
					value: format_currency(this.threshold, this.currency),
				},
			];
		},
	},
};
</script>

<style scoped>
.forecast-kpi-card {
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-md);
	background-color: var(--card-bg);
	padding: var(--padding-md);
	height: 100%;
}

.forecast-kpi-danger {
	border-color: var(--red-300);
	background-color: var(--bg-red);
}

.forecast-kpi-label {
	font-size: var(--text-sm);
}

.forecast-kpi-value {
	font-size: var(--text-xl);
	font-weight: 600;
	margin-top: 4px;
}

.forecast-kpi-hint {
	font-size: var(--text-xs);
}
</style>
