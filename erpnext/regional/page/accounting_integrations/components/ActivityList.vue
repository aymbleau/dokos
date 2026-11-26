<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { Badge, TabButtons } from "frappe-ui";
import { RUN_TONES, call, doc_url, when } from "../utils.js";

// The provider's latest runs, from the Accounting Integration Log.

const props = defineProps({
	company: { type: String, required: true },
	provider: { type: Object, required: true },
});

const frappe = window.frappe;
const __ = window.__;

const LOG = "Accounting Integration Log";
const ISSUES = "__issues";

const filter = ref("");
const rows = ref(null);

// one filter per exchange the provider shows, plus what needs a person
const filters = computed(() => [
	{ value: "", label: __("All") },
	...props.provider.exchanges.map((card) => ({ value: card.exchange, label: card.label })),
	{ value: ISSUES, label: __("Needs action") },
]);

async function load() {
	rows.value = await call("get_activity", {
		company: props.company,
		provider: props.provider.name,
		exchange: filter.value === ISSUES ? null : filter.value || null,
		issues_only: filter.value === ISSUES,
	});
}

// the overview reloads after every run, and the list with it
watch(() => props.provider, load);
watch(filter, load);
onMounted(load);

function link(row) {
	return row.reference_name ? doc_url(row.reference_doctype, row.reference_name) : doc_url(LOG, row.name);
}

function open_full_log() {
	frappe.set_route("List", LOG, { company: props.company, provider: props.provider.label });
}
</script>

<template>
	<section aria-labelledby="activity-title" class="flex flex-col gap-2.5">
		<div class="flex flex-wrap items-center justify-between gap-2">
			<h2 id="activity-title" class="text-lg font-semibold text-ink-gray-9">
				{{ __("Recent activity") }}
			</h2>
			<button
				type="button"
				class="inline-flex items-center gap-1 rounded text-base font-medium text-ink-gray-8 hover:text-ink-gray-6 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				@click="open_full_log"
			>
				{{ __("View full log") }}
				<span class="lucide-arrow-right size-3.5" aria-hidden="true" />
			</button>
		</div>
		<TabButtons v-model="filter" :options="filters" :aria-label="__('Filter activity')" />

		<div class="overflow-x-auto rounded-xl border border-outline-gray-1">
			<table class="w-full min-w-[560px] border-collapse text-base">
				<thead>
					<tr class="text-left text-sm text-ink-gray-5">
						<th scope="col" class="w-32 border-b border-outline-gray-1 px-3.5 py-2.5 font-medium">
							{{ __("When") }}
						</th>
						<th scope="col" class="w-28 border-b border-outline-gray-1 px-3.5 py-2.5 font-medium">
							{{ __("Exchange") }}
						</th>
						<th scope="col" class="border-b border-outline-gray-1 px-3.5 py-2.5 font-medium">
							{{ __("What happened") }}
						</th>
						<th scope="col" class="w-28 border-b border-outline-gray-1 px-3.5 py-2.5 font-medium">
							{{ __("Result") }}
						</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="row in rows || []" :key="row.name" class="hover:bg-surface-gray-1">
						<td
							class="whitespace-nowrap border-b border-outline-gray-1 px-3.5 py-2.5 text-ink-gray-6"
						>
							{{ when(row.started_at) }}
						</td>
						<td class="border-b border-outline-gray-1 px-3.5 py-2.5 text-ink-gray-7">
							{{ __(row.exchange) }}
						</td>
						<td class="border-b border-outline-gray-1 px-3.5 py-2.5">
							<a :href="link(row)" class="text-ink-gray-9 hover:underline">{{ row.summary }}</a>
						</td>
						<td class="border-b border-outline-gray-1 px-3.5 py-2.5">
							<Badge :label="__(row.status)" :theme="RUN_TONES[row.status] || 'gray'" />
						</td>
					</tr>
				</tbody>
			</table>
			<p v-if="rows && !rows.length" class="px-3.5 py-5 text-base text-ink-gray-5">
				{{ __("Nothing of this kind recently.") }}
			</p>
		</div>
	</section>
</template>
