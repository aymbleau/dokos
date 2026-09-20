<template>
	<div class="rec-table" :aria-busy="loading">
		<div v-if="searchFields.length || togglableColumns.length" class="rec-table__toolbar">
			<div v-if="searchFields.length" class="rec-search">
				<input
					v-model="searchQuery"
					type="text"
					class="rec-search__input"
					:placeholder="searchPlaceholder || __('Search')"
					:aria-label="searchPlaceholder || __('Search')"
				/>
			</div>
			<div v-if="togglableColumns.length" ref="columnsMenuRef" class="rec-columns">
				<button
					type="button"
					class="rec-columns__btn"
					:aria-label="__('Configure columns')"
					:aria-expanded="columnsMenuOpen"
					@click.stop="columnsMenuOpen = !columnsMenuOpen"
				>
					<i class="uil uil-setting"></i>
					<span>{{ __("Columns") }}</span>
				</button>
				<div v-if="columnsMenuOpen" class="rec-columns__menu" role="menu">
					<label v-for="col in togglableColumns" :key="col.field" class="rec-columns__item">
						<input
							type="checkbox"
							:checked="!hiddenFields.has(col.field)"
							@change="toggleColumn(col.field)"
						/>
						<span>{{ col.label }}</span>
					</label>
				</div>
			</div>
		</div>

		<div class="rec-table__scroll">
			<table class="rec-table__table">
				<thead>
					<tr>
						<th v-if="selectable" class="rec-table__select-cell">
							<input
								type="checkbox"
								:aria-label="serverMode ? __('Select all on this page') : __('Select all')"
								:disabled="loading || !rows.length"
								:checked="allSelected"
								:indeterminate.prop="someSelected && !allSelected"
								@change="toggleSelectAll"
							/>
						</th>
						<th
							v-for="col in visibleColumns"
							:key="col.field"
							:class="[
								'rec-table__th',
								col.align === 'right' && 'rec-table__cell--right',
								col.align === 'center' && 'rec-table__cell--center',
								col.sortable && 'rec-table__th--sortable',
							]"
							:aria-sort="col.sortable ? ariaSort(col.field) : undefined"
						>
							<button
								v-if="col.sortable"
								type="button"
								class="rec-table__sort"
								@click="toggleSort(col.field)"
							>
								<span>{{ col.label }}</span>
								<i class="uil rec-table__sort-icon" :class="sortIconClass(col.field)"></i>
							</button>
							<template v-else>{{ col.label }}</template>
						</th>
					</tr>
				</thead>
				<tbody>
					<tr
						v-for="row in sortedRows"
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
							v-for="col in visibleColumns"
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
					<tr v-if="!sortedRows.length">
						<td :colspan="visibleColumns.length + (selectable ? 1 : 0)" class="rec-table__empty">
							{{ emptyMessage }}
						</td>
					</tr>
				</tbody>
			</table>
		</div>

		<div v-if="serverMode" class="rec-table__footer rec-table__pagination">
			<span role="status" aria-live="polite">{{ pageStatus }}</span>
			<button v-if="error" type="button" class="btn btn-default btn-sm" @click="emit('retry')">
				{{ __("Retry") }}
			</button>
			<label>
				{{ __("Rows per page") }}
				<select
					:value="pageSize"
					:disabled="loading"
					@change="emit('page-size-change', Number($event.target.value))"
				>
					<option v-for="size in [50, 100, 500]" :key="size" :value="size">{{ size }}</option>
				</select>
			</label>
			<button
				type="button"
				class="btn btn-default btn-sm"
				:disabled="loading || !!error || offset === 0"
				@click="emit('page-change', Math.max(0, offset - pageSize))"
			>
				{{ __("Previous") }}
			</button>
			<button
				type="button"
				class="btn btn-default btn-sm"
				:disabled="loading || !!error || offset + pageSize >= total"
				@click="emit('page-change', offset + pageSize)"
			>
				{{ __("Next") }}
			</button>
		</div>
		<div v-else-if="rows.length" class="rec-table__footer">
			{{ __("Showing {0} of {1}", [sortedRows.length, rows.length]) }}
		</div>
	</div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from "vue";

const props = defineProps({
	serverMode: { type: Boolean, default: false },
	search: { type: String, default: "" },
	sortField: { type: String, default: "date" },
	sortOrder: { type: String, default: "desc" },
	offset: { type: Number, default: 0 },
	pageSize: { type: Number, default: 100 },
	total: { type: Number, default: 0 },
	loading: { type: Boolean, default: false },
	error: { type: String, default: "" },
	rows: {
		type: Array,
		default: () => [],
	},
	// [{ field, label, align, format(value, row), html, primary, numeric, noSelect, sortable, fixed }]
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

const emit = defineEmits([
	"update:selection",
	"update:search",
	"sort-change",
	"page-change",
	"page-size-change",
	"retry",
]);

const localSearch = ref("");
const searchQuery = computed({
	get: () => (props.serverMode ? props.search : localSearch.value),
	set: (value) => (props.serverMode ? emit("update:search", value) : (localSearch.value = value)),
});
const selectedKeys = ref(new Set());

// Column visibility (session only). A column can be hidden unless it is `fixed`
// (e.g. the trailing link column) or has no label.
const hiddenFields = ref(new Set(props.columns.filter((col) => col.hidden).map((col) => col.field)));
const columnsMenuOpen = ref(false);
const columnsMenuRef = ref(null);

const togglableColumns = computed(() => props.columns.filter((col) => col.label && !col.fixed));
const visibleColumns = computed(() => props.columns.filter((col) => !hiddenFields.value.has(col.field)));

function toggleColumn(field) {
	const next = new Set(hiddenFields.value);
	if (next.has(field)) {
		next.delete(field);
	} else {
		next.add(field);
	}
	hiddenFields.value = next;
}

// Client-side sorting on the already-loaded rows.
const localSortField = ref(null);
const localSortDir = ref("asc");
const sortField = computed(() => (props.serverMode ? props.sortField : localSortField.value));
const sortDir = computed(() => (props.serverMode ? props.sortOrder : localSortDir.value));

function toggleSort(field) {
	const direction = sortField.value === field && sortDir.value === "asc" ? "desc" : "asc";
	if (props.serverMode) {
		emit("sort-change", { field, direction });
	} else {
		localSortField.value = field;
		localSortDir.value = direction;
	}
}

function ariaSort(field) {
	if (sortField.value !== field) return "none";
	return sortDir.value === "asc" ? "ascending" : "descending";
}

function sortIconClass(field) {
	if (sortField.value !== field) return "uil-sort";
	return sortDir.value === "asc" ? "uil-angle-up" : "uil-angle-down";
}

const emptyMessage = computed(() => {
	if (props.loading) return __("Loading transactions…");
	if (props.error) return props.error;
	if (props.serverMode && searchQuery.value.trim()) return __("No match for your search");
	if (props.rows.length && searchQuery.value) return __("No match for your search");
	return props.placeholder || __("No data available");
});

const filteredRows = computed(() => {
	if (props.serverMode) return props.rows;
	const q = searchQuery.value.trim().toLowerCase();
	if (!q || !props.searchFields.length) return props.rows;
	return props.rows.filter((row) =>
		props.searchFields.some((field) => {
			const value = row[field];
			return value != null && String(value).toLowerCase().includes(q);
		})
	);
});

const sortedRows = computed(() => {
	if (props.serverMode) return props.rows;
	if (!sortField.value) return filteredRows.value;
	const field = sortField.value;
	const col = props.columns.find((c) => c.field === field);
	const numeric = col?.numeric;
	const dir = sortDir.value === "asc" ? 1 : -1;
	return [...filteredRows.value].sort((a, b) => {
		const va = a[field];
		const vb = b[field];
		if (va == null && vb == null) return 0;
		if (va == null) return 1;
		if (vb == null) return -1;
		if (numeric) return (Number(va) - Number(vb)) * dir;
		return String(va).localeCompare(String(vb)) * dir;
	});
});

const pageStatus = computed(() => {
	if (props.loading) return __("Loading transactions…");
	if (props.error) return props.error;
	return __("Showing {0}–{1} of {2}", [
		props.total ? props.offset + 1 : 0,
		props.offset + props.rows.length,
		props.total,
	]);
});

function onDocumentClick(event) {
	if (columnsMenuRef.value && !columnsMenuRef.value.contains(event.target)) {
		columnsMenuOpen.value = false;
	}
}

function onKeydown(event) {
	if (event.key === "Escape") columnsMenuOpen.value = false;
}

onMounted(() => {
	document.addEventListener("click", onDocumentClick);
	document.addEventListener("keydown", onKeydown);
});

onUnmounted(() => {
	document.removeEventListener("click", onDocumentClick);
	document.removeEventListener("keydown", onKeydown);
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

.rec-table__pagination {
	display: flex;
	align-items: center;
	flex-wrap: wrap;
	gap: 8px;

	label {
		margin: 0;
	}
	button:focus-visible,
	select:focus-visible {
		outline: 2px solid var(--primary);
		outline-offset: 2px;
	}
}

.rec-table__toolbar {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
}

.rec-columns {
	position: relative;
	margin-left: auto;
}

.rec-columns__btn {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 6px 10px;
	font-size: 12px;
	font-weight: 600;
	color: var(--text-muted);
	background: var(--fg-color);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-md);
	cursor: pointer;
	transition: color 0.15s, border-color 0.15s;

	&:hover {
		color: var(--text-color);
		border-color: var(--text-muted);
	}
}

.rec-columns__menu {
	position: absolute;
	top: calc(100% + 4px);
	right: 0;
	z-index: 10;
	min-width: 180px;
	max-height: 300px;
	overflow-y: auto;
	padding: 6px;
	background: var(--fg-color);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-md);
}

.rec-columns__item {
	display: flex;
	align-items: center;
	gap: 8px;
	padding: 6px 8px;
	margin: 0;
	font-size: 13px;
	font-weight: 400;
	color: var(--text-color);
	border-radius: var(--border-radius);
	cursor: pointer;

	&:hover {
		background: var(--bg-blue);
	}

	input {
		cursor: pointer;
	}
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

.rec-table__th--sortable {
	padding: 0;

	&.rec-table__cell--right .rec-table__sort {
		justify-content: flex-end;
	}

	&.rec-table__cell--center .rec-table__sort {
		justify-content: center;
	}
}

.rec-table__sort {
	display: inline-flex;
	align-items: center;
	gap: 2px;
	width: 100%;
	padding: 8px 12px;
	font: inherit;
	text-transform: inherit;
	letter-spacing: inherit;
	color: inherit;
	background: transparent;
	border: none;
	cursor: pointer;

	&:hover {
		color: var(--text-color);
	}
}

.rec-table__sort-icon {
	font-size: 14px;
	opacity: 0.7;

	&.uil-sort {
		opacity: 0.4;
	}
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
