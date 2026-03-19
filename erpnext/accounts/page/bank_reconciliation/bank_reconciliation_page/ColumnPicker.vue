<template>
	<div class="column-picker" ref="pickerRef">
		<button
			type="button"
			class="btn btn-default btn-xs"
			:title="__('Configure columns')"
			@click="toggle"
		>
			<i class="uil uil-setting"></i>
		</button>
		<div v-show="open" class="column-picker-dropdown">
			<label
				v-for="col in allColumns"
				:key="col.field"
				class="column-picker-item"
				:class="{ 'column-picker-item--disabled': col.required }"
			>
				<input
					type="checkbox"
					:checked="isVisible(col.field)"
					:disabled="col.required"
					@change="toggleColumn(col.field, $event.target.checked)"
				/>
				<span>{{ col.title }}</span>
			</label>
		</div>
	</div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount } from "vue";

const props = defineProps({
	allColumns: {
		type: Array,
		required: true,
	},
	visibleFields: {
		type: Array,
		required: true,
	},
});

const emit = defineEmits(["update:visibleFields"]);

const open = ref(false);
const pickerRef = ref(null);

function toggle() {
	open.value = !open.value;
}

function isVisible(field) {
	return props.visibleFields.includes(field);
}

function toggleColumn(field, checked) {
	let fields;
	if (checked) {
		// Insert at the position matching allColumns order
		fields = props.allColumns
			.map((col) => col.field)
			.filter((f) => f === field || props.visibleFields.includes(f));
	} else {
		fields = props.visibleFields.filter((f) => f !== field);
	}
	emit("update:visibleFields", fields);
}

function onClickOutside(event) {
	if (pickerRef.value && !pickerRef.value.contains(event.target)) {
		open.value = false;
	}
}

onMounted(() => {
	document.addEventListener("click", onClickOutside, true);
});

onBeforeUnmount(() => {
	document.removeEventListener("click", onClickOutside, true);
});
</script>

<style scoped lang="scss">
.column-picker {
	position: relative;
	display: inline-block;
}

.column-picker-dropdown {
	position: absolute;
	right: 0;
	top: 100%;
	z-index: 10;
	background: var(--fg-color);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
	box-shadow: var(--shadow-sm);
	padding: 0.5rem 0;
	min-width: 180px;
	max-height: 300px;
	overflow-y: auto;
}

.column-picker-item {
	display: flex;
	align-items: center;
	gap: 0.5rem;
	padding: 0.25rem 0.75rem;
	margin: 0;
	cursor: pointer;
	font-weight: normal;
	white-space: nowrap;

	&:hover {
		background: var(--bg-color);
	}

	&--disabled {
		opacity: 0.5;
		cursor: default;
	}

	input[type="checkbox"] {
		margin: 0;
	}
}
</style>
