<template>
	<div v-if="error" role="alert" class="py-6 text-center text-sm text-ink-red-7">{{ error }}</div>
	<div v-else-if="!meta || !record" class="py-8 text-center text-sm text-ink-gray-6" role="status">
		{{ __("Loading...") }}
	</div>
	<div v-else class="flex max-h-[60vh] flex-col gap-4 overflow-auto">
		<div v-if="status">
			<Badge :theme="status.theme">{{ status.label }}</Badge>
		</div>
		<p v-if="!sections.length" class="text-sm text-ink-gray-6">
			{{ __("This document has no details to show.") }}
		</p>
		<section v-for="(section, index) in sections" :key="index" class="flex flex-col gap-2">
			<h3 v-if="section.label" class="text-sm font-semibold text-ink-gray-8">{{ section.label }}</h3>
			<dl v-if="section.fields.length" class="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
				<div v-for="field in section.fields" :key="field.fieldname" class="min-w-0">
					<dt class="text-xs text-ink-gray-6">{{ field.label }}</dt>
					<dd class="whitespace-pre-line break-words text-ink-gray-8">{{ field.value }}</dd>
				</div>
			</dl>
			<div v-for="table in section.tables" :key="table.fieldname" class="overflow-x-auto">
				<table class="w-full text-sm">
					<caption class="pb-1 text-left text-xs text-ink-gray-6">
						{{
							table.label
						}}
					</caption>
					<thead>
						<tr class="border-b border-outline-gray-2 text-left text-xs text-ink-gray-6">
							<th
								v-for="column in table.columns"
								:key="column.fieldname"
								scope="col"
								class="py-1 pr-3 font-medium"
							>
								{{ column.label }}
							</th>
						</tr>
					</thead>
					<tbody>
						<tr
							v-for="(row, rowIndex) in table.rows"
							:key="rowIndex"
							class="border-b border-outline-gray-1"
						>
							<td
								v-for="(value, columnIndex) in row"
								:key="columnIndex"
								class="py-1 pr-3 text-ink-gray-8"
							>
								{{ value }}
							</td>
						</tr>
					</tbody>
				</table>
			</div>
		</section>
	</div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Badge, frappeRequest } from "frappe-ui";
import { useDoctypeMeta } from "@framework/ui/composables/useDoctypeMeta.ts";
import { __ } from "../translation";
import { previewSections, type MetaField } from "../lib/preview";

/**
 * A read-only look at one document: the fields its meta lays out, blanks left out.
 * Nothing is saved from here, so the desk's form scripts and validations are never
 * bypassed: changing anything goes through "Open full form".
 */
const props = defineProps<{ doctype: string; name: string }>();
const emit = defineEmits<{ (e: "loaded", title: string): void }>();

const { meta, metas, error: metaError } = useDoctypeMeta(() => props.doctype);
const record = ref<Record<string, any> | null>(null);
const loadError = ref<string | null>(null);

watch(
	() => [props.doctype, props.name],
	async () => {
		record.value = null;
		loadError.value = null;
		try {
			record.value = (await frappeRequest({
				url: "/api/method/frappe.client.get",
				params: { doctype: props.doctype, name: props.name },
			})) as Record<string, any>;
		} catch (e: any) {
			loadError.value =
				e?.messages?.join(" ") || e?.message || __("This document could not be opened.");
		}
	},
	{ immediate: true }
);

const error = computed(
	() => loadError.value || (metaError.value ? __("This document could not be opened.") : null)
);

const sections = computed(() => {
	if (!meta.value || !record.value) return [];
	const childFields: Record<string, MetaField[]> = {};
	for (const [name, child] of Object.entries(metas.value)) {
		childFields[name] = (child as any).fields || [];
	}
	return previewSections((meta.value as any).fields || [], record.value, childFields, (text) => __(text));
});

watch(
	() => [meta.value, record.value] as const,
	([docMeta, doc]) => {
		if (!docMeta || !doc) return;
		const titleField = (docMeta as any).title_field;
		emit("loaded", (titleField && doc[titleField]) || doc.name);
	}
);

const status = computed(() => {
	const doc = record.value;
	if (!doc || !meta.value) return null;
	if (doc.docstatus === 2) return { label: __("Cancelled"), theme: "red" as const };
	if (doc.status) return { label: __(doc.status), theme: "gray" as const };
	if (doc.docstatus === 1) return { label: __("Submitted"), theme: "blue" as const };
	if ((meta.value as any).is_submittable) return { label: __("Draft"), theme: "orange" as const };
	return null;
});
</script>
