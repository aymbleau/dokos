<template>
	<!-- frappe-ui's axis chart: its legend toggles series, its tooltip follows the desk
	     theme, and the plot is walked with the arrow keys and read out to screen readers -->
	<ChartCard>
		<!-- the height sits on a wrapper: the chart's own root is h-full, and both carry !important -->
		<div class="h-72">
			<BarChart
				:title="__('Inflows, outflows and balance')"
				:data="rows"
				x="label"
				:y="series"
				:series-config="seriesConfig"
				stacked
				:y-axis="yAxis"
				:y2-axis="yAxis"
				:reference-lines="referenceLines"
			/>
		</div>
	</ChartCard>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { BarChart, ChartCard, registerChartModules, type SeriesStyle } from "frappe-ui/charts";
import { MarkAreaComponent } from "echarts/components";
import { __ } from "../translation";
import { formatMoney } from "../lib/format";
import { resolveColor } from "../lib/color";
import { useDeskTheme } from "../lib/theme";
import { chartRows, currentIndex, SERIES } from "../lib/chartModel";
import type { Forecast } from "../types";

// the current period's column: BarChart itself only registers what its own marks need
registerChartModules([MarkAreaComponent]);

const props = defineProps<{ forecast: Forecast; currency: string }>();
const theme = useDeskTheme();

// echarts gets sRGB: the desk tokens are oklch, which it cannot derive hover states from
function cssVar(name: string, fallback: string) {
	const root = document.getElementById("cash-flow-forecast") || document.documentElement;
	return resolveColor(getComputedStyle(root).getPropertyValue(name), fallback);
}

// expected amounts are hatched, so they don't differ from realised ones by shade alone
const DECAL = {
	symbol: "rect",
	dashArrayX: [1, 0],
	dashArrayY: [2, 3],
	rotation: Math.PI / 4,
	symbolSize: 1,
};

const rows = computed(() => chartRows(props.forecast.chart.points, props.forecast.compare?.chart.points));
const series = computed(() => (props.forecast.compare ? [...SERIES, "compare_balance"] : [...SERIES]));

const seriesConfig = computed<Record<string, SeriesStyle>>(() => {
	theme.value;
	const inColor = cssVar("--cf-in", "#268c5c");
	const outColor = cssVar("--cf-out", "#ce2c2c");
	const accent = cssVar("--cf-accent", "#171717");
	const current = currentIndex(props.forecast.chart.points);
	const currentLabel = current >= 0 ? props.forecast.chart.points[current].label : null;
	const hatched = { itemStyle: { decal: DECAL, opacity: 0.85 } };

	return {
		cashed_in: { label: __("Cashed in"), color: inColor, stackName: "in" },
		expected_in: { label: __("Expected in"), color: inColor, stackName: "in", echartOptions: hatched },
		paid_out: { label: __("Paid out"), color: outColor, stackName: "out" },
		expected_out: {
			label: __("Expected out"),
			color: outColor,
			stackName: "out",
			echartOptions: hatched,
		},
		balance: {
			label: __("Balance"),
			type: "line",
			axis: "y2",
			color: accent,
			showDataPoints: true,
		},
		projected_balance: {
			label: __("Projected balance"),
			type: "line",
			axis: "y2",
			color: accent,
			lineType: "dotted",
			showDataPoints: true,
			echartOptions: currentLabel
				? {
						markArea: {
							silent: true,
							itemStyle: { color: cssVar("--cf-highlight", "#f3f3f3"), opacity: 0.6 },
							data: [[{ xAxis: currentLabel }, { xAxis: currentLabel }]],
						},
				  }
				: {},
		},
		compare_balance: {
			label: props.forecast.compare?.scenario || __("Compared scenario"),
			type: "line",
			axis: "y2",
			color: cssVar("--cf-compare", "#c27d0e"),
			lineType: "dashed",
		},
	};
});

// full amounts in the tooltip, compact ones on the ticks
const yAxis = computed(() => ({
	format: (value: number) => formatMoney(value, props.currency),
	echartOptions: {
		axisLabel: { formatter: (value: number) => formatMoney(value, props.currency, true) },
	},
}));

const referenceLines = computed(() => {
	theme.value;
	if (!props.forecast.threshold) return [];
	return [
		{
			value: props.forecast.threshold,
			axis: "y2" as const,
			label: __("threshold"),
			color: cssVar("--cf-alert-fg", "#6e4507"),
			dashed: true,
		},
	];
});
</script>
