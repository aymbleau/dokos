<template>
	<div class="rec-table">
		<div v-if="searchFields.length" class="rec-table__toolbar">
			<div class="rec-search">
				<input
					v-model="searchQuery"
					type="text"
					class="rec-search__input"
					:placeholder="searchPlaceholder || __('Search')"
					:aria-label="searchPlaceholder || __('Search')"
				/>
			</div>
		</div>

		<div class="rec-table__scroll">
			<table class="rec-table__table">
				<thead>
					<tr>
						<th v-if="selectable" class="rec-table__select-cell">
							<input
								type="checkbox"
								:aria-label="__('Select all')"
								:checked="allSelected"
								:indeterminate.prop="someSelected && !allSelected"
								@change="toggleSelectAll"
							/>
						</th>
						<th
							v-for="col in columns"
							:key="col.field"
							:class="[
								'rec-table__th',
								col.align === 'right' && 'rec-table__cell--right',
								col.align === 'center' && 'rec-table__cell--center',
							]"
						>
							{{ col.label }}
						</th>
					</tr>
				</thead>
				<tbody>
					<tr
						v-for="row in filteredRows"
						:key="row[rowKey]"
						:class="['rec-table__row', isSelected(row) && 'rec-table__row--selected']"
						:aria-selected="selectable ? isSelected(row) : undefined"
						@click="selectable && toggleRow(row)"
					>
						<td v-if="selectable" class="rec-table__select-cell" @click.stop>
							<input
								type="checkbox"
								:aria-label="__('Select row')"
								:checked="isSelected(row)"
								@change="toggleRow(row)"
							/>
						</td>
						<td
							v-for="col in columns"
							:key="col.field"
							:class="[
								'rec-table__td',
								col.align === 'right' && 'rec-table__cell--right',
								col.align === 'center' && 'rec-table__cell--center',
								col.primary && 'rec-table__cell--primary',
								col.numeric && 'rec-table__cell--numeric',
							]"
							@click="col.noSelect ? $event.stopPropagation() : null"
						>
							<span v-if="col.html" v-html="renderCell(col, row)"></span>
							<span v-else>{{ renderCell(col, row) }}</span>
						</td>
					</tr>
					<tr v-if="!filteredRows.length">
						<td :colspan="columns.length + (selectable ? 1 : 0)" class="rec-table__empty">
							{{ emptyMessage }}
						</td>
					</tr>
				</tbody>
			</table>
		</div>

		<div v-if="rows.length" class="rec-table__footer">
			{{ __("Showing {0} of {1}", [filteredRows.length, rows.length]) }}
		</div>
	</div>
</template>

<script setup>
import { ref, computed, watch } from "vue";

const props = defineProps({
	rows: {
		type: Array,
		default: () => [],
	},
	// [{ field, label, align, format(value, row), html, primary, numeric, noSelect }]
	columns: {
		type: Array,
		default: () => [],
	},
	rowKey: {
		type: String,
		default: "name",
	},
	selectable: {
		type: Boolean,
		default: false,
	},
	searchFields: {
		type: Array,
		default: () => [],
	},
	searchPlaceholder: {
		type: String,
		default: "",
	},
	placeholder: {
		type: String,
		default: "",
	},
});

const emit = defineEmits(["update:selection"]);

const searchQuery = ref("");
const selectedKeys = ref(new Set());

const emptyMessage = computed(() => {
	if (props.rows.length && searchQuery.value) return __("No match for your search");
	return props.placeholder || __("No data available");
});

const filteredRows = computed(() => {
	const q = searchQuery.value.trim().toLowerCase();
	if (!q || !props.searchFields.length) return props.rows;
	return props.rows.filter((row) =>
		props.searchFields.some((field) => {
			const value = row[field];
			return value != null && String(value).toLowerCase().includes(q);
		})
	);
});

function renderCell(col, row) {
	const value = row[col.field];
	if (typeof col.format === "function") return col.format(value, row);
	return value ?? "";
}

function isSelected(row) {
	return selectedKeys.value.has(row[props.rowKey]);
}

function emitSelection() {
	const selected = props.rows.filter((row) => selectedKeys.value.has(row[props.rowKey]));
	emit("update:selection", selected);
}

function toggleRow(row) {
	const key = row[props.rowKey];
	const next = new Set(selectedKeys.value);
	if (next.has(key)) {
		next.delete(key);
	} else {
		next.add(key);
	}
	selectedKeys.value = next;
	emitSelection();
}

const allSelected = computed(
	() => filteredRows.value.length > 0 && filteredRows.value.every((row) => isSelected(row))
);
const someSelected = computed(() => filteredRows.value.some((row) => isSelected(row)));

function toggleSelectAll() {
	const next = new Set(selectedKeys.value);
	if (allSelected.value) {
		filteredRows.value.forEach((row) => next.delete(row[props.rowKey]));
	} else {
		filteredRows.value.forEach((row) => next.add(row[props.rowKey]));
	}
	selectedKeys.value = next;
	emitSelection();
}

// New data set => stale selection no longer applies.
watch(
	() => props.rows,
	() => {
		if (selectedKeys.value.size) {
			selectedKeys.value = new Set();
			emitSelection();
		}
	}
);
</script>

<style lang="scss" scoped>
.rec-table {
	display: flex;
	flex-direction: column;
	gap: 8px;
}

.rec-table__toolbar {
	display: flex;
	justify-content: flex-end;
}

.rec-search {
	position: relative;
	width: 100%;
	max-width: 280px;

	&::after {
		content: "";
		position: absolute;
		top: 0;
		bottom: 0;
		right: 10px;
		width: 1em;
		background-repeat: no-repeat;
		background-position: right center;
		pointer-events: none;
		opacity: 0.6;
		background-image: url('data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 500"><g transform="translate(-4 -560)"><path d="M233 615A154 154 0 0 0 79 769a154 154 0 0 0 154 154 154 154 0 0 0 154-154 154 154 0 0 0-154-154Zm0 27a130 127 0 0 1 130 127 130 127 0 0 1-130 127 130 127 0 0 1-130-127 130 127 0 0 1 130-127Z"/><rect width="173" height="36.2" x="795" y="320" rx="33.2" ry="18.1" transform="rotate(49) skewX(12)"/></g></svg>');
	}
}

.rec-search__input {
	width: 100%;
	padding: 6px 28px 6px 10px;
	font-size: 13px;
	color: var(--text-color);
	background: var(--control-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
	transition: border-color 0.15s;

	&:focus {
		outline: none;
		border-color: var(--primary);
		box-shadow: 0 0 0 2px rgba(var(--primary-rgb), 0.12);
	}
}

.rec-table__scroll {
	max-height: 460px;
	overflow-y: auto;
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-md);
	background: var(--fg-color);
}

.rec-table__table {
	width: 100%;
	border-collapse: collapse;
	font-size: 13px;
}

.rec-table__th {
	position: sticky;
	top: 0;
	z-index: 1;
	text-align: left;
	font-size: 11px;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.03em;
	color: var(--text-muted);
	background: var(--bg-color);
	padding: 8px 12px;
	border-bottom: 1px solid var(--border-color);
	white-space: nowrap;
}

.rec-table__row {
	cursor: pointer;
	transition: background 0.12s;

	&:hover {
		background: var(--bg-blue);
	}

	&--selected {
		background: var(--bg-blue);

		.rec-table__cell--primary {
			color: var(--primary);
		}
	}
}

.rec-table__td {
	padding: 8px 12px;
	border-bottom: 1px solid var(--border-color);
	color: var(--text-color);
	vertical-align: middle;
}

.rec-table__cell--right {
	text-align: right;
}

.rec-table__cell--center {
	text-align: center;
}

.rec-table__cell--primary {
	font-weight: 600;
}

.rec-table__cell--numeric {
	font-variant-numeric: tabular-nums;
	white-space: nowrap;
}

.rec-table__select-cell {
	width: 36px;
	padding: 8px 0 8px 12px;
	text-align: center;
	vertical-align: middle;

	input {
		cursor: pointer;
	}
}

.rec-table__empty {
	padding: 40px 12px;
	text-align: center;
	color: var(--text-muted);
}

.rec-table__footer {
	font-size: 11px;
	color: var(--text-muted);
	text-align: right;
	padding-right: 2px;
}
</style>
