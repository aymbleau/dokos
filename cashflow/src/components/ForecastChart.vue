<template>
	<ChartCard>
		<ChartContainer :title="__('Inflows, outflows and balance')">
			<template #actions>
				<div class="flex flex-wrap gap-3 text-xs text-ink-gray-5">
					<span class="flex items-center gap-1"
						><i
							class="inline-block h-2.5 w-3 rounded-sm"
							:style="{ background: 'var(--cf-in)' }"
						></i
						>{{ __("Cashed in") }}</span
					>
					<span class="flex items-center gap-1"
						><i class="inline-block h-2.5 w-3 rounded-sm" :style="hatched('var(--cf-in)')"></i
						>{{ __("Expected in") }}</span
					>
					<span class="flex items-center gap-1"
						><i
							class="inline-block h-2.5 w-3 rounded-sm"
							:style="{ background: 'var(--cf-out)' }"
						></i
						>{{ __("Paid out") }}</span
					>
					<span class="flex items-center gap-1"
						><i class="inline-block h-2.5 w-3 rounded-sm" :style="hatched('var(--cf-out)')"></i
						>{{ __("Expected out") }}</span
					>
					<span class="flex items-center gap-1"
						><i
							class="inline-block w-4 border-t-2"
							:style="{ borderColor: 'var(--cf-accent)' }"
						></i
						>{{ __("Balance") }}</span
					>
					<span class="flex items-center gap-1"
						><i
							class="inline-block w-4 border-t-2 border-dotted"
							:style="{ borderColor: 'var(--cf-accent)' }"
						></i
						>{{ __("Projected balance") }}</span
					>
					<span v-if="forecast.compare" class="flex items-center gap-1"
						><i
							class="inline-block w-4 border-t-2 border-dashed"
							:style="{ borderColor: 'var(--cf-compare)' }"
						></i
						>{{ forecast.compare.scenario }}</span
					>
				</div>
			</template>
			<div ref="container" class="h-64 w-full"></div>
		</ChartContainer>
	</ChartCard>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { ChartCard, ChartContainer, registerChartModules, useChart } from "frappe-ui/charts";
import { BarChart, LineChart } from "echarts/charts";
import {
	GridComponent,
	LegendComponent,
	MarkAreaComponent,
	MarkLineComponent,
	TooltipComponent,
} from "echarts/components";
import { __ } from "../translation";
import { formatMoney } from "../lib/format";
import { resolveColor } from "../lib/color";
import { useDeskTheme } from "../lib/theme";
import type { Forecast } from "../types";

registerChartModules([
	BarChart,
	LineChart,
	GridComponent,
	TooltipComponent,
	LegendComponent,
	MarkLineComponent,
	MarkAreaComponent,
]);

const props = defineProps<{ forecast: Forecast; currency: string }>();
const container = ref<HTMLElement>();
const theme = useDeskTheme();

// echarts gets sRGB: the desk tokens are oklch, which it cannot derive hover states from
function cssVar(name: string, fallback: string) {
	const root = container.value?.closest("#cash-flow-forecast") as HTMLElement | null;
	return resolveColor(getComputedStyle(root || document.documentElement).getPropertyValue(name), fallback);
}

function hatched(color: string) {
	return { background: `repeating-linear-gradient(135deg, ${color} 0 2px, transparent 2px 5px)` };
}

// the plot is read through the axis pointer and the tooltip: nothing lifts or fades on hover
const BAR_EMPHASIS = { disabled: true };

const option = computed(() => {
	theme.value;
	const points = props.forecast.chart.points;
	const inColor = cssVar("--cf-in", "#268c5c");
	const outColor = cssVar("--cf-out", "#ce2c2c");
	const accent = cssVar("--cf-accent", "#171717");
	const ink = cssVar("--ink-gray-5", "#7c7c7c");
	const grid = cssVar("--outline-gray-1", "#ededed");
	const highlight = cssVar("--cf-highlight", "#f3f3f3");
	const alert = cssVar("--cf-alert-fg", "#6e4507");
	const compareColor = cssVar("--cf-compare", "#c27d0e");
	const surface = cssVar("--surface-modal", cssVar("--surface-white", "#ffffff"));
	const border = cssVar("--outline-gray-2", "#e2e2e2");
	const text = cssVar("--ink-gray-8", "#383838");
	const decal = {
		symbol: "rect",
		dashArrayX: [1, 0],
		dashArrayY: [2, 3],
		rotation: Math.PI / 4,
		symbolSize: 1,
	};
	const current = points.findIndex((p) => p.band === "current");
	const lastPast = points.map((p) => p.band).lastIndexOf("past");

	// realised bars are solid, the remaining expected part is hatched on top
	const inActual = points.map((p) => (p.band === "future" ? 0 : Math.max(p.inflow_actual, 0)));
	const inExpected = points.map((p) =>
		p.band === "past" ? 0 : Math.max(p.inflow_forecast - (p.band === "current" ? p.inflow_actual : 0), 0)
	);
	const outActual = points.map((p) => (p.band === "future" ? 0 : Math.abs(Math.min(p.outflow_actual, 0))));
	const outExpected = points.map((p) =>
		p.band === "past"
			? 0
			: Math.abs(Math.min(p.outflow_forecast - (p.band === "current" ? p.outflow_actual : 0), 0))
	);
	const balancePast = points.map((p, i) => (i <= Math.max(current, lastPast) ? p.balance : null));
	const balanceFuture = points.map((p, i) => (i >= (current >= 0 ? current : lastPast) ? p.balance : null));
	const compare = props.forecast.compare?.chart.points.map((p) => p.balance);

	const series: any[] = [
		{
			name: __("Cashed in"),
			type: "bar",
			stack: "in",
			data: inActual,
			itemStyle: { color: inColor, borderRadius: [2, 2, 0, 0] },
			barMaxWidth: 28,
			emphasis: BAR_EMPHASIS,
		},
		{
			name: __("Expected in"),
			type: "bar",
			stack: "in",
			data: inExpected,
			itemStyle: { color: inColor, decal, opacity: 0.85, borderRadius: [2, 2, 0, 0] },
			barMaxWidth: 28,
			emphasis: BAR_EMPHASIS,
		},
		{
			name: __("Paid out"),
			type: "bar",
			stack: "out",
			data: outActual,
			itemStyle: { color: outColor, borderRadius: [2, 2, 0, 0] },
			barMaxWidth: 28,
			emphasis: BAR_EMPHASIS,
		},
		{
			name: __("Expected out"),
			type: "bar",
			stack: "out",
			data: outExpected,
			itemStyle: { color: outColor, decal, opacity: 0.85, borderRadius: [2, 2, 0, 0] },
			barMaxWidth: 28,
			emphasis: BAR_EMPHASIS,
		},
		{
			name: __("Balance"),
			type: "line",
			yAxisIndex: 1,
			data: balancePast,
			symbol: "circle",
			symbolSize: 6,
			lineStyle: { color: accent, width: 2 },
			itemStyle: { color: accent },
			emphasis: { focus: "none", scale: false, lineStyle: { width: 2 } },
			z: 5,
		},
		{
			name: __("Projected balance"),
			type: "line",
			yAxisIndex: 1,
			data: balanceFuture,
			symbol: "circle",
			symbolSize: 5,
			lineStyle: { color: accent, width: 2, type: "dotted" },
			itemStyle: { color: accent },
			emphasis: { focus: "none", scale: false, lineStyle: { width: 2 } },
			z: 5,
			markLine: props.forecast.threshold
				? {
						silent: true,
						symbol: "none",
						lineStyle: { color: alert, type: "dashed" },
						label: { formatter: __("threshold"), color: alert, position: "insideEndTop" },
						data: [{ yAxis: props.forecast.threshold }],
				  }
				: undefined,
			markArea:
				current >= 0
					? {
							silent: true,
							itemStyle: { color: highlight, opacity: 0.6 },
							data: [[{ xAxis: current }, { xAxis: current }]],
					  }
					: undefined,
		},
	];
	if (compare) {
		series.push({
			name: props.forecast.compare!.scenario,
			type: "line",
			yAxisIndex: 1,
			data: compare,
			symbol: "none",
			lineStyle: { color: compareColor, width: 2, type: "dashed" },
			emphasis: { focus: "none", lineStyle: { width: 2 } },
			z: 4,
		});
	}

	return {
		animation: false,
		grid: { left: 56, right: 64, top: 16, bottom: 28 },
		tooltip: {
			trigger: "axis",
			backgroundColor: surface,
			borderColor: border,
			textStyle: { color: text, fontSize: 12 },
			axisPointer: { type: "line", lineStyle: { color: ink, type: "dashed" } },
			valueFormatter: (value: number) => formatMoney(value, props.currency),
		},
		xAxis: {
			type: "category",
			data: points.map((p) => p.label),
			axisLine: { lineStyle: { color: grid } },
			axisTick: { show: false },
			axisLabel: { color: ink, fontSize: 11 },
		},
		yAxis: [
			{
				type: "value",
				splitLine: { lineStyle: { color: grid } },
				axisLabel: {
					color: ink,
					fontSize: 11,
					formatter: (v: number) => formatMoney(v, props.currency, true),
				},
			},
			{
				type: "value",
				splitLine: { show: false },
				axisLabel: {
					color: ink,
					fontSize: 11,
					formatter: (v: number) => formatMoney(v, props.currency, true),
				},
			},
		],
		series,
	};
});

useChart({ container, option: () => option.value });
</script>
