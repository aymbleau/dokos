<template>
	<div class="grid grid-cols-2 gap-2 lg:grid-cols-5">
		<div class="overflow-hidden rounded-lg">
			<NumberCard
				:title="__('Cash today')"
				:value="money(kpis.opening_balance)"
				:sparkline="{ data: pastBalances, color: 'var(--cf-accent)' }"
			>
				<template #caption>
					<span class="truncate text-ink-gray-5"
						>{{
							__("{0} since the start of the period", [
								formatSigned(realisedThisPeriod, currency),
							])
						}}<template v-if="opening">
							·
							<!-- the amber ink is a class, not an inline style: tailwind utilities carry !important here -->
							<span v-if="ledgerDrift" class="cf-kpi-drift">{{
								__("Ledger differs by {0}", [money(Math.abs(opening.ledger_delta))])
							}}</span>
							<span v-else>{{ __("Matches the ledger") }}</span>
						</template></span
					>
				</template>
			</NumberCard>
		</div>
		<!-- tailwind utilities carry !important here, so the amber ink is a scoped class, not an inline style -->
		<div :class="{ 'cf-kpi-alert': kpis.lowest_balance < threshold }">
			<NumberCard :title="__('Lowest projected balance')" :value="money(kpis.lowest_balance)">
				<template #caption>
					<span
						class="cf-kpi-caption truncate"
						:class="kpis.lowest_balance < threshold ? 'font-medium' : 'text-ink-gray-5'"
						>{{ kpis.lowest_balance_period }} ·
						{{ __("threshold {0}", [formatMoney(threshold, currency)]) }}</span
					>
				</template>
			</NumberCard>
		</div>
		<NumberCard :title="__('End of horizon')" :value="money(kpis.closing_balance)">
			<template #caption>
				<span class="truncate text-ink-gray-5">{{ periods[periods.length - 1]?.label }}</span>
			</template>
		</NumberCard>
		<div class="overflow-hidden rounded-lg">
			<NumberCard
				:title="__('Average net flow')"
				:value="money(kpis.average_net_flow)"
				:sparkline="{
					data: pastNet,
					type: 'bar',
					color: kpis.average_net_flow < 0 ? 'var(--cf-out)' : 'var(--cf-in)',
				}"
			>
				<template #caption>
					<span class="truncate text-ink-gray-5"
						>{{ __("per month, last 3 months")
						}}<template v-if="kpis.runway_months !== null">
							· {{ __("runway {0} months", [formatMonths(kpis.runway_months)]) }}</template
						></span
					>
				</template>
			</NumberCard>
		</div>
		<NumberCard
			:title="__('Learned customer delay')"
			:value="__('{0} d', [Math.round(kpis.customer_delay_days)])"
		>
			<template #caption>
				<span class="truncate text-ink-gray-5">{{
					__("median · suppliers {0} d", [Math.round(kpis.supplier_delay_days)])
				}}</span>
			</template>
		</NumberCard>
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { NumberCard } from "frappe-ui/charts";
import { __ } from "../translation";
import { formatMoney, formatMonths, formatSigned } from "../lib/format";
import type { Forecast, Kpis, Opening, Period } from "../types";

const props = defineProps<{
	kpis: Kpis;
	currency: string;
	threshold: number;
	periods: Period[];
	chart: Forecast["chart"];
	opening?: Opening;
}>();

const money = (value: number) => formatMoney(value, props.currency);
// the bank feed and the ledger disagreeing is a reconciliation backlog, not a rounding artefact;
// the server owns the tolerance, and it knows when one GL account is shared by several bank accounts
const ledgerDrift = computed(() => (props.opening ? !props.opening.ledger_matches : false));
const realisedThisPeriod = computed(() => {
	const current = props.chart.points.find((point) => point.band === "current");
	return current ? current.inflow_actual + current.outflow_actual : 0;
});
const pastBalances = computed(() =>
	props.chart.points.filter((p) => p.band !== "future").map((p) => p.balance)
);
const pastNet = computed(() =>
	props.chart.points.filter((p) => p.band === "past").map((p) => p.inflow_actual + p.outflow_actual)
);
</script>
