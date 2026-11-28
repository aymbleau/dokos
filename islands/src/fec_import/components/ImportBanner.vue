<script setup>
import { computed, ref } from "vue";
import { Alert } from "frappe-ui";

import { number } from "../format.js";

// How the import ended, in one sentence, with the next thing to do.

const props = defineProps({
	doc: { type: Object, required: true },
	summary: { type: Object, required: true },
});
const emit = defineEmits(["show-errors"]);

const __ = window.__;
const show_trace = ref(false);

const banner = computed(() => {
	const { counts, documents } = props.summary;
	switch (props.doc.status) {
		case "Failed":
			return {
				theme: "red",
				title: __("The file could not be imported"),
				description: __(
					"Nothing was created. Open the details to see why. A wrong field delimiter or date format in the Details tab is the usual cause."
				),
				action: {
					label: show_trace.value ? __("Hide details") : __("Show details"),
					onClick: () => (show_trace.value = !show_trace.value),
				},
			};
		case "Partially Completed":
			return {
				theme: "amber",
				title: __("{0} of {1} vouchers could not be created", [
					number(counts.Error),
					number(documents),
				]),
				description: __(
					"The others are in your books. Open the errors, fix their cause, then retry them."
				),
				action: { label: __("Show errors"), onClick: () => emit("show-errors") },
			};
		case "Completed":
			if (!counts.Completed) {
				return {
					theme: "gray",
					title: __("Nothing new to import"),
					description: __("Every voucher of the file was already imported."),
				};
			}
			return {
				theme: "green",
				title: __("{0} vouchers imported", [number(counts.Completed)]),
				description: __(
					"Every voucher of the file was created. You can now reconcile the open entries."
				),
			};
		default:
			return null;
	}
});
</script>

<template>
	<div v-if="banner" class="flex flex-col gap-2">
		<Alert
			:theme="banner.theme"
			:title="banner.title"
			:description="banner.description"
			:primary-action="banner.action"
		/>
		<pre
			v-if="show_trace && doc.error"
			class="max-h-60 overflow-auto whitespace-pre-wrap rounded-4 border border-outline-red-1 bg-surface-red-1 px-4 py-3 font-mono text-sm text-ink-gray-8"
			>{{ doc.error }}</pre
		>
	</div>
</template>
