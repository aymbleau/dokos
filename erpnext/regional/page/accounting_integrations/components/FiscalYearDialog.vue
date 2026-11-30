<script setup>
import { computed, ref, watch } from "vue";
import { Button, Dialog, Select } from "frappe-ui";

// An action about one fiscal year, such as sending its opening entry.

const props = defineProps({
	action: { type: Object, default: null },
	company: { type: String, required: true },
	run: { type: Function, required: true },
});
const open = defineModel("open", { type: Boolean, default: false });

const frappe = window.frappe;

const years = ref([]);
const fiscal_year = ref(null);
const running = ref(false);

watch(open, async (is_open) => {
	if (!is_open) return;
	years.value = await frappe.xcall("frappe.client.get_list", {
		doctype: "Fiscal Year",
		fields: ["name"],
		filters: { disabled: 0 },
		order_by: "year_start_date desc",
		limit_page_length: 10,
	});
	fiscal_year.value = frappe.boot.current_fiscal_year?.[0] || years.value[0]?.name || null;
});

const options = computed(() => years.value.map((y) => ({ label: y.name, value: y.name })));

async function confirm() {
	running.value = true;
	try {
		await props.run(props.action.id, { fiscal_year: fiscal_year.value });
		open.value = false;
	} finally {
		running.value = false;
	}
}
</script>

<template>
	<Dialog v-model:open="open" size="md" :title="action?.label">
		<div class="flex flex-col gap-1.5">
			<span id="fiscal-year-label" class="text-sm font-medium text-ink-gray-7">
				{{ __("Fiscal Year") }}
			</span>
			<Select v-model="fiscal_year" :options="options" aria-labelledby="fiscal-year-label" />
		</div>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button :label="__('Cancel')" @click="open = false" />
				<Button
					:label="action?.label"
					variant="solid"
					:disabled="!fiscal_year"
					:loading="running"
					@click="confirm"
				/>
			</div>
		</template>
	</Dialog>
</template>
