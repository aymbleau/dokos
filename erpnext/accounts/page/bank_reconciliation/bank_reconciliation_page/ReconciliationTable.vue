<template>
	<div class="rec-table" :aria-busy="loading">
		<div v-if="searchFields.length || togglableColumns.length || $slots.toolbar" class="rec-table__toolbar">
			<div v-if="searchFields.length" class="rec-search">
				<span class="rec-search__icon" aria-hidden="true" v-html="icons.search"></span>
				<input
					v-model="searchQuery"
					type="text"
					class="rec-search__input"
					:placeholder="searchPlaceholder || __('Search')"
					:aria-label="searchPlaceholder || __('Search')"
				/>
			</div>
			<!-- @dokos: extra filters next to the search (the money in / money out tabs) -->
			<slot name="toolbar"></slot>
			<div v-if="togglableColumns.length" ref="columnsMenuRef" class="rec-columns">
				<button
					type="button"
					class="es-button rec-columns__btn"
					data-variant="ghost"
					:aria-label="__('Configure columns')"
					:aria-expanded="columnsMenuOpen"
					@click.stop="columnsMenuOpen = !columnsMenuOpen"
					v-html="icons.columns + columnsLabelHtml"
				></button>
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

		<div class="dk-table-wrap rec-table__scroll">
			<table class="dk-table rec-table__table">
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
								col.align === 'right' && 'dk-r rec-table__cell--right',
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
								<span
									class="rec-table__sort-icon"
									:class="{ 'rec-table__sort-icon--idle': sortField !== col.field }"
									aria-hidden="true"
									v-html="sortIcon(col.field)"
								></span>
							</button>
							<template v-else>{{ col.label }}</template>
						</th>
					</tr>
				</thead>
				<tbody>
					<tr
						v-for="row in sortedRows"
						:key="row[rowKey]"
						:class="[
							'rec-table__row',
							selectable && 'dk-clickable',
							isSelected(row) && 'dk-selected rec-table__row--selected',
						]"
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
								col.align === 'right' && 'dk-r rec-table__cell--right',
								col.align === 'center' && 'rec-table__cell--center',
								col.primary && 'rec-table__cell--primary',
								col.numeric && 'dk-num rec-table__cell--numeric',
							]"
							@click="col.noSelect ? $event.stopPropagation() : null"
						>
							<span v-if="col.html" v-html="renderCell(col, row)"></span>
							<span v-else>{{ renderCell(col, row) }}</span>
						</td>
					</tr>
					<template v-if="!sortedRows.length && loading">
						<tr v-for="n in 3" :key="`skeleton-${n}`" class="rec-table__skeleton-row">
							<td
								:colspan="visibleColumns.length + (selectable ? 1 : 0)"
								v-html="skeletonHtml"
							></td>
						</tr>
					</template>
					<tr v-else-if="!sortedRows.length" class="rec-table__empty-row">
						<td
							:colspan="visibleColumns.length + (selectable ? 1 : 0)"
							class="rec-table__empty"
							v-html="emptyStateHtml"
						></td>
					</tr>
				</tbody>
			</table>
		</div>

		<div v-if="serverMode" class="rec-table__footer rec-table__pagination">
			<span role="status" aria-live="polite">{{ pageStatus }}</span>
			<button v-if="error" type="button" class="es-button" @click="emit('retry')">
				<span class="es-button__label">{{ __("Retry") }}</span>
			</button>
			<label class="rec-table__page-size">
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
				class="es-button"
				:disabled="loading || !!error || offset === 0"
				@click="emit('page-change', Math.max(0, offset - pageSize))"
			>
				<span class="es-button__label">{{ __("Previous") }}</span>
			</button>
			<button
				type="button"
				class="es-button"
				:disabled="loading || !!error || offset + pageSize >= total"
				@click="emit('page-change', offset + pageSize)"
			>
				<span class="es-button__label">{{ __("Next") }}</span>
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

// @dokos: Espresso (lucide) icons instead of Unicons
const icon = (name) => frappe.utils.icon(name, "sm", "", "", "", true);
const icons = {
	search: icon("search"),
	columns: icon("settings-2"),
};
const columnsLabelHtml = `<span class="es-button__label">${frappe.utils.escape_html(__("Columns"))}</span>`;

function sortIcon(field) {
	if (sortField.value !== field) return icon("chevrons-up-down");
	return icon(sortDir.value === "asc" ? "chevron-up" : "chevron-down");
}

// @dokos: skeleton rows while loading, the framework empty state otherwise
const skeletonHtml = erpnext.dokos.ui.skeleton.html({ height: "16px", width: "100%" });
const emptyStateHtml = computed(
	() =>
		erpnext.dokos.ui.empty_state({
			icon: props.error ? "triangle-alert" : "inbox",
			title: emptyMessage.value,
		})[0].outerHTML
);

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
/* @dokos: dk-table / es-button primitives; only the toolbar, sorting and sticky header are local */
.rec-table {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 2);
}

.rec-table__pagination {
	display: flex;
	align-items: center;
	justify-content: flex-end;
	flex-wrap: wrap;
	gap: calc(var(--dk-space) * 2);

	select:focus-visible {
		outline: 2px solid var(--primary);
		outline-offset: 2px;
	}
}

.rec-table__page-size {
	display: inline-flex;
	align-items: center;
	gap: calc(var(--dk-space) * 1.5);
	margin: 0;
	font-weight: var(--dk-weight-regular);

	select {
		padding: calc(var(--dk-space) * 0.5) calc(var(--dk-space) * 1.5);
		font-size: var(--text-sm);
		color: var(--dk-ink);
		background: var(--surface-gray-2);
		border: 1px solid transparent;
		border-radius: var(--dk-radius-sm);
	}
}

.rec-table__toolbar {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: calc(var(--dk-space) * 2);
}

.rec-columns {
	position: relative;
	margin-left: auto;
}

// floating layer: the one place in this page that takes a shadow
.rec-columns__menu {
	position: absolute;
	top: calc(100% + var(--dk-space));
	right: 0;
	z-index: 10;
	min-width: 180px;
	max-height: 300px;
	overflow-y: auto;
	padding: calc(var(--dk-space) * 1.5);
	background: var(--dk-surface);
	border: 1px solid var(--dk-line);
	border-radius: var(--dk-radius-md);
	box-shadow: var(--dk-shadow-lg);
}

.rec-columns__item {
	display: flex;
	align-items: center;
	gap: calc(var(--dk-space) * 2);
	padding: calc(var(--dk-space) * 1.5) calc(var(--dk-space) * 2);
	margin: 0;
	font-size: var(--text-sm);
	font-weight: var(--dk-weight-regular);
	color: var(--dk-ink);
	border-radius: var(--dk-radius-sm);
	cursor: pointer;

	&:hover {
		background: var(--dk-surface-muted);
	}

	input {
		cursor: pointer;
	}
}

.rec-search {
	position: relative;
	width: 100%;
	max-width: 280px;
}

.rec-search__icon {
	position: absolute;
	top: 50%;
	right: calc(var(--dk-space) * 2.5);
	display: inline-flex;
	color: var(--dk-ink-meta);
	transform: translateY(-50%);
	pointer-events: none;
}

.rec-search__input {
	width: 100%;
	padding: calc(var(--dk-space) * 1.5) calc(var(--dk-space) * 8) calc(var(--dk-space) * 1.5)
		calc(var(--dk-space) * 2.5);
	font-size: var(--text-sm);
	color: var(--dk-ink);
	background: var(--surface-gray-2);
	border: 1px solid transparent;
	border-radius: var(--dk-radius-sm);

	&::placeholder {
		color: var(--dk-ink-meta);
	}

	&:focus {
		outline: none;
		background: var(--dk-surface);
		border-color: var(--dk-line-strong);
	}
}

.rec-table__scroll {
	max-height: 460px;
	overflow-y: auto;
}

// sticky header band inside the scrolling wrapper
.rec-table__th,
.rec-table__select-cell {
	position: sticky;
	top: 0;
	z-index: 1;
}

tbody .rec-table__select-cell {
	position: static;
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
	gap: calc(var(--dk-space) * 0.5);
	width: 100%;
	padding: calc(var(--dk-space) * 1.5) calc(var(--dk-space) * 2.5);
	font: inherit;
	color: inherit;
	background: transparent;
	border: none;
	cursor: pointer;

	&:hover {
		color: var(--dk-ink-title);
	}
}

.rec-table__sort-icon {
	display: inline-flex;

	&--idle {
		opacity: 0.5;
	}
}

.rec-table__row--selected .rec-table__cell--primary {
	color: var(--primary);
}

.rec-table__cell--center {
	text-align: center;
}

.rec-table__cell--primary {
	font-weight: var(--dk-weight-medium);
}

.rec-table__cell--numeric {
	white-space: nowrap;
}

.rec-table__select-cell {
	width: 36px;
	text-align: center;

	input {
		cursor: pointer;
	}
}

.rec-table__empty {
	padding: calc(var(--dk-space) * 4);
}

.rec-table__footer {
	font-size: var(--text-xs);
	color: var(--dk-ink-meta);
	text-align: right;
}
</style>
