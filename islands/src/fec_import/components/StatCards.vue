<script setup>
import { computed } from "vue";

import { number } from "../format.js";

// The import in figures. Error and pending cards filter the log below.

const props = defineProps({
	summary: { type: Object, required: true },
	filter: { type: String, default: "All" },
});
const emit = defineEmits(["filter"]);

const __ = window.__;
const cards = computed(() => [
	{ key: "lines", label: __("FEC lines"), value: props.summary.lines },
	{ key: "All", label: __("Vouchers"), value: props.summary.documents, filter: "All" },
	{
		key: "Completed",
		label: __("Created"),
		value: props.summary.counts.Completed,
		tone: "text-ink-green-6",
		filter: "Completed",
	},
	{
		key: "Error",
		label: __("Errors"),
		value: props.summary.counts.Error,
		tone: props.summary.counts.Error ? "text-ink-red-6" : null,
		filter: "Error",
	},
	{ key: "Pending", label: __("Pending"), value: props.summary.counts.Pending, filter: "Pending" },
	{
		key: "skipped",
		label: __("Already imported"),
		value: props.summary.skipped_duplicates,
		hint: __("Vouchers found in an earlier import and skipped"),
	},
]);
</script>

<template>
	<ul
		class="grid w-full grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6"
		:aria-label="__('Import figures')"
	>
		<li v-for="card in cards" :key="card.key" class="flex min-w-0">
			<component
				:is="card.filter ? 'button' : 'div'"
				:type="card.filter ? 'button' : undefined"
				class="flex w-full min-w-0 flex-col gap-0.5 rounded-5 border px-4 py-2.5 text-start"
				:class="[
					card.filter && filter === card.filter
						? 'border-outline-gray-4 bg-surface-gray-1'
						: 'border-outline-gray-2 bg-surface-base',
					card.filter
						? 'hover:bg-surface-gray-1 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3'
						: '',
				]"
				:title="card.hint"
				:aria-pressed="card.filter ? filter === card.filter : undefined"
				@click="card.filter && emit('filter', card.filter)"
			>
				<span class="truncate text-sm-medium text-ink-gray-5">{{ card.label }}</span>
				<span class="truncate text-xl-semibold tabular-nums" :class="card.tone || 'text-ink-gray-8'">
					{{ number(card.value) }}
				</span>
			</component>
		</li>
	</ul>
</template>
