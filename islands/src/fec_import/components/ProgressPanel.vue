<script setup>
import { computed } from "vue";

import { number } from "../format.js";
import { percent } from "../logic.js";

// Live progress of the running import, fed by the fec_doc_update realtime event.

const props = defineProps({
	progress: { type: Object, default: null },
	status: { type: String, default: "In Progress" },
});

const __ = window.__;
const value = computed(() => (props.progress ? percent(props.progress.current, props.progress.total) : null));
const label = computed(() =>
	props.progress
		? __(props.progress.phase)
		: props.status === "Queued"
		? __("Waiting for a background worker")
		: __("Starting the import")
);
</script>

<template>
	<section
		class="flex flex-col gap-3 rounded-6 border border-outline-blue-1 bg-surface-blue-1 px-6 py-4"
		role="status"
		aria-live="polite"
	>
		<div class="flex flex-wrap items-baseline justify-between gap-2">
			<span class="flex items-center gap-2 text-base-medium text-ink-gray-9">
				<span
					class="lucide-loader-circle size-4 animate-spin text-ink-blue-6 motion-reduce:animate-none"
					aria-hidden="true"
				/>
				{{ label }}
			</span>
			<span v-if="progress" class="text-sm tabular-nums text-ink-gray-7">
				{{ __("{0} of {1}", [number(progress.current), number(progress.total)]) }} · {{ value }}%
			</span>
		</div>
		<div
			class="h-1.5 w-full overflow-hidden rounded-full bg-surface-base"
			role="progressbar"
			:aria-valuenow="value ?? undefined"
			aria-valuemin="0"
			aria-valuemax="100"
			:aria-label="label"
		>
			<div
				class="h-full rounded-full bg-surface-blue-5 transition-[width] duration-500 motion-reduce:transition-none"
				:class="value === null ? 'w-1/3 animate-pulse' : ''"
				:style="value === null ? null : { width: `${value}%` }"
			/>
		</div>
		<span class="text-p-sm text-ink-gray-6">
			{{
				__(
					"You can leave this page: the import goes on in the background and this tab updates when you come back."
				)
			}}
		</span>
	</section>
</template>
