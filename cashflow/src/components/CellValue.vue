<template>
	<span v-if="cell.kind === 'empty'" class="text-ink-gray-4"
		>—<span class="sr-only">{{ __("None") }}</span></span
	>
	<span v-else-if="cell.kind === 'actual'" :class="tone(cell.actual)"
		>{{ formatMoney(cell.actual, currency)
		}}<span v-if="cell.breach" class="sr-only"> {{ __("below the threshold") }}</span></span
	>
	<span
		v-else-if="cell.kind === 'forecast'"
		:class="[cell.breach ? '' : 'text-ink-gray-6', tone(cell.forecast)]"
		>{{ formatMoney(cell.forecast, currency)
		}}<template v-if="cell.count && !isBalance"
			><sup class="ml-1 text-[11px] text-ink-gray-6" aria-hidden="true">{{ cell.count }}</sup
			><span class="sr-only"> ({{ __("{0} documents", [cell.count]) }})</span></template
		><span v-if="cell.breach" class="sr-only"> {{ __("below the threshold") }}</span></span
	>
	<span v-else class="inline-flex items-baseline gap-1.5">
		<span :class="tone(cell.actual)">{{ formatMoney(cell.actual, currency) }}</span>
		<span class="text-ink-gray-5" aria-hidden="true">/</span
		><span class="sr-only">{{ __("of a forecast of") }}</span>
		<span class="text-ink-gray-6" :class="tone(cell.forecast)">{{
			formatMoney(cell.forecast, currency)
		}}</span>
		<span v-if="cell.ratio !== null" class="min-w-[2rem] text-left text-[11px] text-ink-gray-6">{{
			formatPercent(cell.ratio)
		}}</span>
		<span v-if="cell.breach" class="sr-only">{{ __("below the threshold") }}</span>
	</span>
</template>

<script setup lang="ts">
import { __ } from "../translation";
import type { DisplayCell } from "../lib/gridModel";
import { formatMoney, formatPercent } from "../lib/format";

const props = defineProps<{ cell: DisplayCell; currency: string; isBalance: boolean }>();

function tone(value: number | null) {
	if (props.cell.breach) return "cf-breach";
	if (value !== null && value < 0 && !props.isBalance) return "cf-negative";
	if (value !== null && value < 0) return "text-ink-red-7 font-bold";
	return "";
}
</script>

<style>
.cf-negative {
	color: var(--cf-out);
}
.cf-breach {
	color: var(--cf-alert-fg);
	font-weight: 700;
}
</style>
