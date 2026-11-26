<script setup>
import { computed, ref } from "vue";
import { Button, FormControl, Switch, TextInput } from "frappe-ui";

// One connection field, drawn from its doctype field: a switch for a check, a select
// for a select, and a password that is only ever replaced, never shown.

const props = defineProps({
	field: { type: Object, required: true },
	read_only: { type: Boolean, default: false },
});
const value = defineModel({ default: null });

const __ = window.__;

const disabled = computed(() => props.read_only || props.field.read_only);
const replacing = ref(false);
const id = computed(() => `setting-${props.field.fieldname}`);

const TYPES = {
	Date: "date",
	Int: "number",
	Float: "number",
	Currency: "number",
	"Small Text": "textarea",
	Select: "select",
	Password: "password",
};

const options = computed(() =>
	(props.field.options || "")
		.split("\n")
		.filter(Boolean)
		.map((option) => ({ label: __(option), value: option }))
);

const checked = computed({
	get: () => Boolean(value.value),
	set: (on) => (value.value = on ? 1 : 0),
});

function cancel_replace() {
	replacing.value = false;
	value.value = "";
}
</script>

<template>
	<Switch
		v-if="field.fieldtype === 'Check'"
		v-model="checked"
		:label="field.label"
		:description="field.description"
		:disabled="disabled"
	/>

	<div
		v-else-if="field.fieldtype === 'Password' && field.is_set && !replacing"
		class="flex flex-col gap-1.5"
	>
		<label :for="id" class="text-sm font-medium text-ink-gray-7">{{ field.label }}</label>
		<div class="flex gap-1.5">
			<TextInput :id="id" class="flex-1" type="password" model-value="••••••••••••" disabled />
			<Button v-if="!disabled" :label="__('Replace')" @click="replacing = true" />
		</div>
		<p v-if="field.description" class="text-sm text-ink-gray-5">{{ field.description }}</p>
	</div>

	<div v-else class="flex flex-col gap-1.5">
		<FormControl
			v-model="value"
			:type="TYPES[field.fieldtype] || 'text'"
			:label="field.label"
			:description="field.description"
			:required="Boolean(field.reqd)"
			:options="field.fieldtype === 'Select' ? options : undefined"
			:disabled="disabled"
		/>
		<Button
			v-if="replacing"
			class="self-start"
			variant="ghost"
			:label="__('Keep the current one')"
			@click="cancel_replace"
		/>
	</div>
</template>
