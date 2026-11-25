<template>
	<figure class="m-0">
		<AsyncState
			:loading="false"
			:error="null"
			:has-data="points.length > 1"
			:empty="points.length < 2"
			:empty-title="__('No projection yet')"
			:empty-text="__('It appears once the bank account has a synced or ledger balance.')"
		>
			<svg
				:viewBox="`0 0 ${W} ${H}`"
				class="block h-auto w-full"
				role="img"
				:aria-label="summary"
				preserveAspectRatio="xMidYMid meet"
			>
				<g class="text-ink-gray-5" font-size="11" fill="currentColor">
					<g v-for="tick in ticks" :key="tick">
						<line
							:x1="PL"
							:x2="W - PR"
							:y1="y(tick)"
							:y2="y(tick)"
							:stroke="tick === 0 ? 'var(--outline-gray-4)' : 'var(--outline-gray-2)'"
							stroke-width="1"
						/>
						<text :x="PL - 6" :y="y(tick) + 4" text-anchor="end">
							{{ formatMoney(tick, currency, { compact: true }) }}
						</text>
					</g>
					<text
						v-for="index in labels"
						:key="`x-${index}`"
						:x="x(index)"
						:y="H - 6"
						:text-anchor="index === 0 ? 'start' : index === points.length - 1 ? 'end' : 'middle'"
					>
						{{ index === 0 ? __("Today") : formatDate(points[index].date) }}
					</text>
				</g>
				<path :d="area" fill="var(--ph-accent)" fill-opacity="0.1" />
				<path
					:d="line"
					fill="none"
					stroke="var(--ph-accent)"
					stroke-width="2"
					stroke-linejoin="round"
				/>
				<circle
					v-for="(point, index) in points"
					:key="`p-${index}`"
					:cx="x(index)"
					:cy="y(point.balance)"
					:r="index === points.length - 1 ? 4 : points.length > 20 ? 0 : 2.5"
					fill="var(--ph-accent)"
				/>
				<text
					:x="x(points.length - 1) - 6"
					:y="y(last) - 9"
					text-anchor="end"
					font-size="12"
					font-weight="600"
					fill="var(--ink-gray-9)"
				>
					{{ formatMoney(last, currency, { compact: true }) }}
				</text>
			</svg>
			<!-- the same numbers for screen readers and anyone who prefers a table -->
			<table class="sr-only">
				<caption>
					{{
						__("Projected balance by date")
					}}
				</caption>
				<thead>
					<tr>
						<th scope="col">{{ __("Date") }}</th>
						<th scope="col">{{ __("Balance") }}</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="point in points" :key="point.date">
						<td>{{ formatDate(point.date, true) }}</td>
						<td>{{ formatMoney(point.balance, currency) }}</td>
					</tr>
				</tbody>
			</table>
		</AsyncState>
		<figcaption v-if="caption" class="mt-2 text-xs text-ink-gray-5">{{ caption }}</figcaption>
	</figure>
</template>

<script setup lang="ts">
import { computed } from "vue";
import AsyncState from "./AsyncState.vue";
import { __ } from "../translation";
import { formatDate, formatMoney } from "../lib/format";
import { labelIndexes, niceTicks } from "../lib/chart";

const props = defineProps<{
	points: { date: string; balance: number }[];
	currency: string;
	caption?: string;
}>();

const W = 560;
const H = 210;
const PL = 64;
const PR = 14;
const PT = 16;
const PB = 26;

const values = computed(() => props.points.map((point) => Number(point.balance) || 0));
const ticks = computed(() => niceTicks(Math.min(...values.value), Math.max(...values.value)));
const low = computed(() => ticks.value[0]);
const high = computed(() => ticks.value[ticks.value.length - 1]);
const last = computed(() => values.value[values.value.length - 1] ?? 0);
const labels = computed(() => labelIndexes(props.points.length));

const x = (index: number) => PL + (index * (W - PL - PR)) / Math.max(1, props.points.length - 1);
const y = (value: number) => PT + (1 - (value - low.value) / (high.value - low.value || 1)) * (H - PT - PB);

const line = computed(() =>
	values.value
		.map((value, index) => `${index ? "L" : "M"}${x(index).toFixed(1)},${y(value).toFixed(1)}`)
		.join("")
);
const area = computed(() => {
	if (!values.value.length) return "";
	const base = y(Math.max(low.value, Math.min(0, high.value)));
	return `${line.value}L${x(values.value.length - 1).toFixed(1)},${base.toFixed(1)}L${x(0).toFixed(
		1
	)},${base.toFixed(1)}Z`;
});

const summary = computed(() => {
	if (props.points.length < 2) return "";
	const first = props.points[0];
	const end = props.points[props.points.length - 1];
	const lowest = Math.min(...values.value);
	return __("Projected bank balance from {0} ({1}) to {2} ({3}); lowest {4}", [
		formatDate(first.date),
		formatMoney(first.balance, props.currency),
		formatDate(end.date),
		formatMoney(end.balance, props.currency),
		formatMoney(lowest, props.currency),
	]);
});
</script>
