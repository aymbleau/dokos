<script setup>
import { computed, ref } from "vue";
import { Badge, Button, TabButtons, TextInput } from "frappe-ui";

import { date, form_link, money, number } from "../format.js";
import { status_theme } from "../logic.js";

// One row per FEC Import Document: what was created from each voucher, or why not.
// An error row opens on its full traceback and can be retried on its own.

const props = defineProps({
	logs: { type: Array, required: true },
	counts: { type: Object, required: true },
	total: { type: Number, default: 0 },
	filter: { type: String, default: "All" },
	running: { type: Boolean, default: false },
	currency: { type: String, default: null },
	search: { type: String, default: "" },
	limit: { type: Number, default: 50 },
});
const emit = defineEmits(["update:filter", "update:search", "retry", "retry-all", "more", "open-list"]);

const __ = window.__;
const open = ref(new Set());

const tabs = computed(() => [
	{ value: "All", label: `${__("All")} ${number(props.total)}` },
	{ value: "Error", label: `${__("Errors")} ${number(props.counts.Error)}` },
	{ value: "Pending", label: `${__("Pending")} ${number(props.counts.Pending)}` },
	{ value: "Completed", label: `${__("Created")} ${number(props.counts.Completed)}` },
]);
// the server filters and pages: a full page means there may be more
const has_more = computed(() => props.logs.length >= props.limit);

function toggle(name) {
	const next = new Set(open.value);
	next.has(name) ? next.delete(name) : next.add(name);
	open.value = next;
}

const copy = (text) => navigator.clipboard?.writeText(text);
const TYPE_LABELS = {
	Transaction: __("Invoice"),
	Payment: __("Payment"),
	Miscellaneous: __("Miscellaneous"),
};
</script>

<template>
	<section
		class="flex flex-col rounded-6 border border-outline-gray-2 bg-surface-base"
		:aria-label="__('Import log')"
	>
		<header class="flex flex-col gap-3 border-b border-outline-gray-2 px-6 py-4">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="flex flex-col gap-0.5">
					<h3 class="text-lg-semibold text-ink-gray-9">{{ __("Import log") }}</h3>
					<p class="text-p-sm text-ink-gray-6">
						{{ __("One line per voucher read from the file, with the document it created.") }}
					</p>
				</div>
				<div class="flex gap-2">
					<Button
						v-if="counts.Error"
						icon-left="lucide-rotate-ccw"
						:label="__('Retry {0} errors', [number(counts.Error)])"
						:disabled="running"
						@click="emit('retry-all')"
					/>
					<Button icon-left="lucide-list" :label="__('Open as list')" @click="emit('open-list')" />
				</div>
			</div>
			<div class="flex flex-wrap items-center justify-between gap-3">
				<TabButtons
					:options="tabs"
					:model-value="filter"
					@update:model-value="emit('update:filter', $event)"
				/>
				<TextInput
					:model-value="search"
					class="w-full sm:w-64"
					type="search"
					:placeholder="__('Search reference, document, error…')"
					:aria-label="__('Search the log')"
					@update:model-value="emit('update:search', $event)"
				>
					<template #prefix
						><span class="lucide-search size-4 text-ink-gray-5" aria-hidden="true"
					/></template>
				</TextInput>
			</div>
		</header>

		<div v-if="!logs.length" class="flex flex-col items-center gap-1 px-6 py-12 text-center">
			<span class="lucide-inbox size-6 text-ink-gray-4" aria-hidden="true" />
			<span class="text-base-medium text-ink-gray-8">
				{{ search || filter !== "All" ? __("Nothing matches") : __("No voucher yet") }}
			</span>
			<span class="text-p-sm text-ink-gray-6">
				{{
					search || filter !== "All"
						? __("Change the filter or the search.")
						: __("Vouchers appear here as soon as the import starts.")
				}}
			</span>
		</div>

		<table v-else class="w-full table-fixed text-base">
			<thead class="text-start text-sm text-ink-gray-5">
				<tr class="border-b border-outline-gray-1">
					<th scope="col" class="w-32 px-6 py-2 text-start font-normal">{{ __("Date") }}</th>
					<th scope="col" class="w-48 px-2 py-2 text-start font-normal">{{ __("Voucher") }}</th>
					<th scope="col" class="hidden w-28 px-2 py-2 text-start font-normal md:table-cell">
						{{ __("Type") }}
					</th>
					<th scope="col" class="hidden w-28 px-2 py-2 text-end font-normal md:table-cell">
						{{ __("Amount") }}
					</th>
					<th scope="col" class="px-2 py-2 text-start font-normal">{{ __("Result") }}</th>
					<th scope="col" class="w-36 px-6 py-2 text-end font-normal">
						<span class="sr-only">{{ __("Status and actions") }}</span>
					</th>
				</tr>
			</thead>
			<tbody>
				<template v-for="log in logs" :key="log.name">
					<tr
						class="border-b border-outline-gray-1 align-top"
						:class="log.status === 'Error' ? 'bg-surface-red-1' : ''"
					>
						<td class="whitespace-nowrap px-6 py-2.5 tabular-nums text-ink-gray-7">
							{{ date(log.date) }}
						</td>
						<td class="truncate px-2 py-2.5 font-medium text-ink-gray-9" :title="log.reference">
							{{ log.reference }}
							<span class="block text-sm font-normal text-ink-gray-5">
								{{ __("{0} lines", [log.lines]) }}
							</span>
						</td>
						<td class="hidden px-2 py-2.5 text-ink-gray-7 md:table-cell">
							{{ TYPE_LABELS[log.import_type] }}
						</td>
						<td class="hidden px-2 py-2.5 text-end tabular-nums text-ink-gray-7 md:table-cell">
							{{ money(log.amount, currency) }}
						</td>
						<td class="min-w-0 px-2 py-2.5">
							<a
								v-if="log.linked_name"
								:href="form_link(log.linked_doctype, log.linked_name)"
								class="flex min-w-0 flex-col rounded hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
							>
								<span class="truncate text-ink-gray-9">{{ log.linked_name }}</span>
								<span class="truncate text-sm text-ink-gray-5">{{
									__(log.linked_doctype)
								}}</span>
							</a>
							<button
								v-else-if="log.status === 'Error'"
								type="button"
								class="flex w-full min-w-0 items-start gap-1.5 rounded text-start text-ink-red-7 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-red-2"
								:aria-expanded="open.has(log.name)"
								:aria-controls="`trace-${log.name}`"
								@click="toggle(log.name)"
							>
								<span
									class="mt-0.5 size-4 shrink-0"
									:class="
										open.has(log.name) ? 'lucide-chevron-down' : 'lucide-chevron-right'
									"
									aria-hidden="true"
								/>
								<span class="line-clamp-2">{{ log.error_summary }}</span>
							</button>
							<span v-else class="text-ink-gray-5">{{ __("Waiting to be processed") }}</span>
						</td>
						<td class="px-6 py-2.5">
							<div class="flex items-center justify-end gap-1.5">
								<Badge
									:theme="status_theme(log.status)"
									:label="log.status === 'Completed' ? __('Created') : __(log.status)"
								/>
								<Button
									v-if="log.status === 'Error'"
									variant="ghost"
									size="sm"
									icon="lucide-rotate-ccw"
									:label="__('Retry')"
									:aria-label="__('Retry voucher {0}', [log.reference])"
									:disabled="running"
									@click="emit('retry', log.name)"
								/>
							</div>
						</td>
					</tr>
					<tr
						v-if="open.has(log.name)"
						:id="`trace-${log.name}`"
						class="border-b border-outline-gray-1 bg-surface-red-1"
					>
						<td colspan="6" class="px-6 pb-4">
							<div class="relative rounded-4 border border-outline-red-1 bg-surface-base">
								<Button
									class="absolute end-2 top-2"
									variant="ghost"
									size="sm"
									icon="lucide-copy"
									:label="__('Copy')"
									:aria-label="__('Copy the error')"
									@click="copy(log.error)"
								/>
								<pre
									class="max-h-60 overflow-auto whitespace-pre-wrap px-4 py-3 pe-12 font-mono text-sm text-ink-gray-8"
									>{{ log.error }}</pre
								>
							</div>
							<p class="mt-2 text-p-sm text-ink-gray-6">
								{{
									__(
										"Fix the cause (account, journal mapping, fiscal year…), then retry this voucher."
									)
								}}
								<a :href="form_link('FEC Import Document', log.name)" class="underline">{{
									__("Open the voucher")
								}}</a>
							</p>
						</td>
					</tr>
				</template>
			</tbody>
		</table>

		<footer
			v-if="has_more"
			class="flex items-center justify-between gap-3 px-6 py-3 text-sm text-ink-gray-6"
		>
			<span>{{ __("{0} shown", [number(logs.length)]) }}</span>
			<Button :label="__('Show more')" @click="emit('more')" />
		</footer>
	</section>
</template>
