<template>
	<div v-if="error" role="alert" class="py-6 text-center text-sm text-ink-red-7">{{ error }}</div>
	<div v-else-if="rows === null" class="py-8 text-center text-sm text-ink-gray-6" role="status">
		{{ __("Loading...") }}
	</div>
	<div v-else-if="!rows.length" class="py-8 text-center text-sm text-ink-gray-6">
		{{ __("Nothing to show") }}
	</div>
	<div v-else class="max-h-[60vh] overflow-auto">
		<table class="w-full text-sm">
			<caption class="sr-only">
				{{
					__(doctype)
				}}
			</caption>
			<thead class="text-xs uppercase tracking-wide text-ink-gray-6">
				<tr class="border-b border-outline-gray-2 text-left">
					<th scope="col" class="py-1.5 pr-3 font-medium">{{ __("Name") }}</th>
					<th
						v-for="column in columns"
						:key="column.fieldname"
						scope="col"
						class="py-1.5 pr-3 font-medium"
					>
						{{ __(column.label || column.fieldname) }}
					</th>
				</tr>
			</thead>
			<tbody>
				<tr v-for="row in rows" :key="row.name" class="border-b border-outline-gray-1">
					<th scope="row" class="py-1.5 pr-3 text-left font-normal">
						<a
							:href="targetHref(doc(doctype, row.name), deskBase)"
							class="rounded text-ink-blue-link hover:underline focus-visible:focus-ring"
							@click="open($event, row.name)"
							>{{ rowTitle(row) }}</a
						>
					</th>
					<td v-for="column in columns" :key="column.fieldname" class="py-1.5 pr-3 text-ink-gray-7">
						{{ display(row[column.fieldname], column.fieldtype) }}
					</td>
				</tr>
			</tbody>
		</table>
		<p v-if="rows.length === LIMIT" class="pt-2 text-xs text-ink-gray-6">
			{{ __("Showing the first {0}: open the full list to see the rest.", [LIMIT]) }}
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { frappeRequest } from "frappe-ui";
import { useDoctypeMeta } from "@framework/ui/composables/useDoctypeMeta.ts";
import { __ } from "../translation";
import { doc, isNewTabClick, targetHref } from "../lib/links";

/** The first rows of a list, each opening its document in the same dialog. */
const props = defineProps<{
	doctype: string;
	filters?: Record<string, unknown>;
	deskBase: string;
}>();
const emit = defineEmits<{ (e: "open", name: string): void }>();

const LIMIT = 50;
const { meta, error: metaError } = useDoctypeMeta(() => props.doctype);
const rows = ref<Record<string, any>[] | null>(null);
const loadError = ref<string | null>(null);

const titleField = computed<string | null>(() => (meta.value as any)?.title_field || null);
const columns = computed(() => {
	const fields = (meta.value?.fields || []) as any[];
	return fields.filter((field) => field.in_list_view && field.fieldname !== titleField.value).slice(0, 3);
});
const error = computed(
	() => loadError.value || (metaError.value ? __("This list could not be loaded.") : null)
);

watch(
	() => [meta.value, props.filters] as const,
	async ([docMeta]) => {
		if (!docMeta) return;
		rows.value = null;
		loadError.value = null;
		// a filter on a field this doctype does not have would fail the whole request
		const known = new Set(((docMeta.fields || []) as any[]).map((field) => field.fieldname));
		const filters = Object.fromEntries(
			Object.entries(props.filters || {}).filter(([key]) => known.has(key))
		);
		const fields = ["name", ...(titleField.value ? [titleField.value] : [])].concat(
			columns.value.map((column) => column.fieldname)
		);
		try {
			rows.value = (await frappeRequest({
				url: "/api/method/frappe.client.get_list",
				params: {
					doctype: props.doctype,
					fields,
					filters,
					limit_page_length: LIMIT,
					order_by: "modified desc",
				},
			})) as Record<string, any>[];
		} catch (e: any) {
			loadError.value = e?.messages?.join(" ") || e?.message || __("This list could not be loaded.");
		}
	},
	{ immediate: true, deep: true }
);

function rowTitle(row: Record<string, any>) {
	return (titleField.value && row[titleField.value]) || row.name;
}

function display(value: unknown, fieldtype: string) {
	if (value === null || value === undefined || value === "") return "—";
	if (fieldtype === "Check") return value ? __("Yes") : __("No");
	return String(value);
}

// a real href lets ctrl, cmd, shift and middle clicks open the form in a new tab natively
function open(event: MouseEvent, name: string) {
	if (isNewTabClick(event)) return;
	event.preventDefault();
	emit("open", name);
}
</script>
