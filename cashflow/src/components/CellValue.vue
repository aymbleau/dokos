<template>
	<span v-if="cell.kind === 'empty'" class="text-ink-gray-3">—</span>
	<span v-else-if="cell.kind === 'actual'" :class="tone(cell.actual)">{{
		formatMoney(cell.actual, currency)
	}}</span>
	<span
		v-else-if="cell.kind === 'forecast'"
		:class="[cell.breach ? '' : 'text-ink-gray-6', tone(cell.forecast)]"
		>{{ formatMoney(cell.forecast, currency)
		}}<sup v-if="cell.count && !isBalance" class="ml-1 text-[10px] text-ink-gray-4">{{
			cell.count
		}}</sup></span
	>
	<span v-else class="inline-flex items-baseline gap-1.5">
		<span :class="tone(cell.actual)">{{ formatMoney(cell.actual, currency) }}</span>
		<span class="text-ink-gray-4">/</span>
		<span class="text-ink-gray-6" :class="tone(cell.forecast)">{{
			formatMoney(cell.forecast, currency)
		}}</span>
		<span v-if="cell.ratio !== null" class="min-w-[2rem] text-left text-[11px] text-ink-gray-4">{{
			formatPercent(cell.ratio)
		}}</span>
	</span>
</template>

<script setup lang="ts">
import type { DisplayCell } from "../lib/gridModel";
import { formatMoney, formatPercent } from "../lib/format";

const props = defineProps<{ cell: DisplayCell; currency: string; isBalance: boolean }>();

function tone(value: number | null) {
	if (props.cell.breach) return "cf-breach";
	if (value !== null && value < 0 && !props.isBalance) return "cf-negative";
	if (value !== null && value < 0) return "text-ink-red-4 font-bold";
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
