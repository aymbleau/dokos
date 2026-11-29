<script setup>
import { computed } from "vue";
import { Badge, Button } from "frappe-ui";

import { date, file_name } from "../format.js";
import { status_theme } from "../logic.js";

// The file being imported and what was read from it: company, period, settings.

const props = defineProps({
	doc: { type: Object, required: true },
	busy: { type: Boolean, default: false },
});
const emit = defineEmits(["open-details", "replace"]);

const __ = window.__;
const facts = computed(() => [
	{ label: __("Company"), value: props.doc.company },
	{
		label: __("Period"),
		value: props.doc.from_date ? `${date(props.doc.from_date)} – ${date(props.doc.to_date)}` : null,
	},
	{ label: __("Import Settings"), value: props.doc.import_settings },
	{ label: __("Journal"), value: props.doc.import_journal || __("All journals") },
]);
</script>

<template>
	<section
		class="flex flex-col gap-4 rounded-6 border border-outline-gray-2 bg-surface-base px-6 py-5"
		:aria-label="__('FEC file')"
	>
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="flex min-w-0 items-center gap-3">
				<span
					class="flex size-9 shrink-0 items-center justify-center rounded-5 bg-surface-gray-2 text-ink-gray-7"
					aria-hidden="true"
				>
					<span class="lucide-file-spreadsheet size-5" />
				</span>
				<div class="flex min-w-0 flex-col gap-0.5">
					<div class="flex min-w-0 items-center gap-2">
						<span class="truncate text-lg-semibold text-ink-gray-9">
							{{ file_name(doc.fec_file) }}
						</span>
						<Badge :theme="status_theme(doc.status)" :label="__(doc.status)" />
					</div>
					<span class="text-sm text-ink-gray-6">{{ __("Private file") }}</span>
				</div>
			</div>
			<div class="flex gap-2">
				<Button
					icon-left="lucide-settings-2"
					:label="__('Edit settings')"
					@click="emit('open-details')"
				/>
				<Button
					icon-left="lucide-refresh-cw"
					:label="__('Replace file')"
					:disabled="busy"
					@click="emit('replace')"
				/>
			</div>
		</div>
		<dl class="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
			<div v-for="fact in facts" :key="fact.label" class="flex min-w-0 flex-col gap-0.5">
				<dt class="text-sm text-ink-gray-5">{{ fact.label }}</dt>
				<dd
					class="truncate text-base-medium"
					:class="fact.value ? 'text-ink-gray-8' : 'text-ink-amber-7'"
				>
					{{ fact.value || __("Not set") }}
				</dd>
			</div>
		</dl>
	</section>
</template>
