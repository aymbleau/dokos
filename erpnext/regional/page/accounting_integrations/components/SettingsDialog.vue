<script setup>
import { computed, ref, watch } from "vue";
import { Button, Dialog, LoadingIndicator, TabButtons } from "frappe-ui";
import SettingsField from "./SettingsField.vue";
import { call } from "../utils.js";

// The connection's settings, one tab of the connection form per section. Without
// write permission everything shows read-only. Without a connection yet, saving creates it.

const props = defineProps({
	company: { type: String, required: true },
	provider: { type: Object, required: true },
});
const open = defineModel("open", { type: Boolean, default: false });
const emit = defineEmits(["saved", "open-form"]);

const frappe = window.frappe;
const __ = window.__;

const sections = ref(null);
const section = ref(null);
const values = ref({});
const saving = ref(false);
const error = ref(null);

const creating = computed(() => !props.provider.connection?.name);
const read_only = computed(() => !(creating.value ? props.provider.can_create : props.provider.can_write));
const title = computed(() =>
	creating.value ? __("Set up {0}", [props.provider.label]) : __("{0} settings", [props.provider.label])
);
const current = computed(() => sections.value?.find((s) => s.id === section.value));
const tabs = computed(() => (sections.value || []).map((s) => ({ value: s.id, label: s.label })));

// what the user changed, by fieldname; a password stays out until it is replaced
const changes = computed(() => {
	const changed = {};
	for (const field of (sections.value || []).flatMap((s) => s.fields)) {
		const value = values.value[field.fieldname];
		if (field.fieldtype === "Password" ? value : value !== field.value) {
			changed[field.fieldname] = value;
		}
	}
	return changed;
});

function fill(data) {
	sections.value = data;
	values.value = Object.fromEntries(
		data.flatMap((s) => s.fields).map((f) => [f.fieldname, f.fieldtype === "Password" ? "" : f.value])
	);
	if (!data.some((s) => s.id === section.value)) section.value = data[0]?.id || null;
}

async function load() {
	sections.value = null;
	error.value = null;
	fill(await call("get_settings", { company: props.company, provider: props.provider.name }));
}

watch(open, (is_open) => is_open && load());

async function save() {
	saving.value = true;
	error.value = null;
	try {
		fill(
			await call("save_settings", {
				company: props.company,
				provider: props.provider.name,
				values: changes.value,
			})
		);
		frappe.show_alert({
			message: creating.value ? __("{0} is set up", [props.provider.label]) : __("Settings saved"),
			indicator: "green",
		});
		emit("saved");
		open.value = false;
	} catch (e) {
		error.value = e?.messages?.[0] || __("The settings could not be saved.");
	} finally {
		saving.value = false;
	}
}

function open_form() {
	open.value = false;
	emit("open-form");
}
</script>

<template>
	<Dialog v-model:open="open" size="3xl" :title="title" :message="company">
		<div v-if="!sections" class="flex justify-center py-16">
			<LoadingIndicator class="size-6 text-ink-gray-5" />
		</div>
		<div v-else class="flex min-h-[420px] flex-wrap gap-5">
			<TabButtons
				v-model="section"
				class="flex-[0_0_170px]"
				:options="tabs"
				vertical
				:aria-label="__('Settings sections')"
			/>
			<div
				role="tabpanel"
				:aria-label="current?.label"
				class="flex min-w-0 flex-[999_1_360px] flex-col gap-4"
			>
				<SettingsField
					v-for="field in current?.fields || []"
					:key="field.fieldname"
					v-model="values[field.fieldname]"
					:field="field"
					:read_only="read_only"
				/>
			</div>
		</div>
		<p v-if="error" role="alert" class="mt-3 text-base text-ink-red-7">{{ error }}</p>

		<template #actions>
			<div class="flex flex-wrap items-center justify-between gap-2">
				<button
					v-if="!creating"
					type="button"
					class="rounded text-sm text-ink-gray-5 hover:text-ink-gray-8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
					@click="open_form"
				>
					{{ __("Open the full form") }}
				</button>
				<span v-else />
				<div class="flex gap-2">
					<Button :label="read_only ? __('Close') : __('Cancel')" @click="open = false" />
					<Button
						v-if="!read_only"
						:label="creating ? __('Set up') : __('Save')"
						variant="solid"
						:loading="saving"
						:disabled="!sections || !Object.keys(changes).length"
						@click="save"
					/>
				</div>
			</div>
		</template>
	</Dialog>
</template>
