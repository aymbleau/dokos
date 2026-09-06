<template>
	<div class="forecast-chart-card">
		<div ref="chart"></div>
	</div>
</template>

<script>
export default {
	name: "ForecastChart",
	props: {
		chart: { type: Object, required: true },
		compare: { type: Object, default: null },
		threshold: { type: Number, default: 0 },
		currency: { type: String, default: null },
	},
	watch: {
		chart: "render",
		compare: "render",
	},
	mounted() {
		this.render();
	},
	methods: {
		render() {
			const datasets = [
				{
					name: this.chart.data.datasets[0].name || __("Projected Balance"),
					values: this.chart.data.datasets[0].values,
				},
			];
			if (this.compare) {
				datasets.push({
					name: this.compare.scenario || __("Comparison"),
					values: this.compare.chart.data.datasets[0].values,
				});
			}

			const options = {
				data: { labels: this.chart.data.labels, datasets },
				type: "line",
				height: 260,
				colors: ["#28a745", "#7c3aed"],
				lineOptions: { regionFill: this.compare ? 0 : 1 },
				axisOptions: { xIsSeries: 1, shortenYAxisNumbers: 1 },
				tooltipOptions: {
					formatTooltipY: (value) => format_currency(value, this.currency),
				},
			};

			if (this.threshold) {
				options.data.yMarkers = [
					{
						label: __("Threshold"),
						value: this.threshold,
						options: { labelPos: "left" },
					},
				];
			}

			this.$refs.chart.replaceChildren();
			this.frappe_chart = new frappe.Chart(this.$refs.chart, options);
		},
	},
};
</script>

<style scoped>
.forecast-chart-card {
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-md);
	background-color: var(--card-bg);
	padding: var(--padding-sm) var(--padding-md);
	margin-bottom: var(--margin-lg);
}
</style>
