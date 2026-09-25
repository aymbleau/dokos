<template>
	<div
		class="overflow-hidden rounded-lg border border-outline-gray-1 bg-surface-base"
		:class="{ 'opacity-60': loading }"
		:aria-busy="loading"
	>
		<div ref="scroller" class="cf-grid-scroll">
			<table class="w-full min-w-[960px] border-separate border-spacing-0 text-sm">
				<caption class="sr-only">
					{{
						__("Cash flow forecast by category and period")
					}}
				</caption>
				<thead>
					<tr>
						<th
							scope="col"
							class="sticky left-0 top-0 z-30 min-w-[260px] border-b border-outline-gray-2 bg-surface-base px-3 py-2 text-left font-medium text-ink-gray-6"
						>
							{{ __("Category") }}
						</th>
						<th
							v-for="period in periods"
							:key="period.key"
							:data-period="period.key"
							scope="col"
							class="sticky top-0 z-20 min-w-[140px] border-b border-outline-gray-2 px-3 py-2 text-right font-medium"
							:class="period.band === 'current' ? 'text-ink-gray-8' : 'text-ink-gray-6'"
							:style="
								period.band === 'current'
									? { background: 'var(--cf-highlight)' }
									: { background: 'var(--surface-base)' }
							"
						>
							<span
								class="block text-[11px] font-semibold uppercase tracking-wide text-ink-gray-6"
								>{{ bandLabel(period.band) }}</span
							>
							{{ period.label }}
						</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="row in rows" :key="row.id" :class="rowClass(row)">
						<th
							scope="row"
							class="sticky left-0 z-10 border-b border-outline-gray-1 px-3 py-0 text-left [font-weight:inherit]"
							:class="labelClass(row)"
							:style="{
								background: 'var(--surface-base)',
								paddingLeft: `${12 + row.indent * 16}px`,
							}"
						>
							<div class="flex h-[34px] items-center gap-2">
								<button
									v-if="row.type === 'category' && row.is_group"
									type="button"
									class="w-4 rounded text-ink-gray-6 hover:text-ink-gray-8 focus-visible:focus-ring"
									:aria-label="__('Categories under {0}', [row.label])"
									:aria-expanded="!collapsed.has(row.id)"
									@click="toggle(row.id)"
								>
									<span aria-hidden="true">{{ collapsed.has(row.id) ? "▸" : "▾" }}</span>
								</button>
								<i
									v-else-if="row.type === 'category' && row.color"
									aria-hidden="true"
									class="inline-block h-1.5 w-1.5 rounded-full"
									:style="{ background: row.color }"
								></i>
								<span class="truncate" :class="{ italic: row.type === 'uncategorised' }">{{
									row.label
								}}</span>
								<Badge
									v-if="row.type === 'uncategorised' && uncategorisedCount(row)"
									theme="amber"
									size="sm"
									>{{ __("{0} to sort", [uncategorisedCount(row)]) }}</Badge
								>
							</div>
						</th>
						<td
							v-for="period in periods"
							:key="period.key"
							class="group relative cf-num border-b border-outline-gray-1 px-3 py-0 text-right"
							:class="cellClass(row, period)"
							:style="
								period.band === 'current' && row.type !== 'section'
									? { background: 'var(--cf-highlight)' }
									: undefined
							"
						>
							<template v-if="row.type !== 'section'">
								<!-- a real button: the drill-down is reached with Tab and Enter, the editor
								     with F2, and the toolbar below shows on focus as well as on hover -->
								<button
									v-if="isOpenable(row)"
									type="button"
									class="-mx-3 flex h-[34px] w-[calc(100%+1.5rem)] items-center justify-end px-3 focus-visible:focus-ring"
									@click="onClick(row, period, $event)"
									@dblclick="onDoubleClick(row, period)"
									@keydown="onKeydown($event, row, period)"
								>
									<span class="sr-only">{{ row.label }}, {{ period.label }}: </span>
									<CellValue
										:cell="displayCell(row, period)"
										:currency="currency"
										:is-balance="false"
									/>
								</button>
								<CellValue
									v-else
									:cell="displayCell(row, period)"
									:currency="currency"
									:is-balance="row.type === 'opening' || row.type === 'closing'"
								/>
								<div
									v-if="isEditable(row, period)"
									class="absolute -top-6 right-1 z-20 hidden gap-0.5 rounded-md border border-outline-gray-2 bg-surface-base p-0.5 shadow-md group-focus-within:flex group-hover:flex"
									@click.stop
									@dblclick.stop
								>
									<button
										type="button"
										class="rounded px-1.5 py-1 text-ink-gray-6 hover:bg-surface-gray-2 hover:text-ink-gray-8 focus-visible:focus-ring"
										:title="__('Edit')"
										:aria-label="__('Edit')"
										@click="emit('edit-cell', row, period)"
									>
										<svg
											class="h-3.5 w-3.5"
											aria-hidden="true"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<path d="M12 20h9M16.5 3.5a2.1 2.1 0 1 1 3 3L7 19l-4 1 1-4Z" />
										</svg>
									</button>
									<button
										type="button"
										class="rounded px-1.5 py-1 text-ink-gray-6 hover:bg-surface-gray-2 hover:text-ink-gray-8 focus-visible:focus-ring"
										:title="__('Average of past periods')"
										:aria-label="__('Average of past periods')"
										@click="emit('generator', row, 'Average of past periods')"
									>
										<svg
											class="h-3.5 w-3.5"
											aria-hidden="true"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<path d="M3 3v18h18M7 16V9M12 16V5M17 16v-4" />
										</svg>
									</button>
									<button
										type="button"
										class="rounded px-1.5 py-1 text-ink-gray-6 hover:bg-surface-gray-2 hover:text-ink-gray-8 focus-visible:focus-ring"
										:title="__('Average + growth')"
										:aria-label="__('Average + growth')"
										@click="emit('generator', row, 'Custom')"
									>
										<svg
											class="h-3.5 w-3.5"
											aria-hidden="true"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<path d="m3 17 6-6 4 4 8-8M14 7h7v7" />
										</svg>
									</button>
									<button
										type="button"
										class="rounded px-1.5 py-1 text-ink-gray-6 hover:bg-surface-gray-2 hover:text-ink-gray-8 focus-visible:focus-ring"
										:title="__('Fixed value on the horizon')"
										:aria-label="__('Fixed value on the horizon')"
										@click="emit('edit-cell', row, period, { propagate: true })"
									>
										<svg
											class="h-3.5 w-3.5"
											aria-hidden="true"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<path d="M5 9h14M5 15h14" />
										</svg>
									</button>
									<Dropdown :options="moreOptions(row)">
										<button
											type="button"
											class="rounded px-1.5 py-1 text-ink-gray-6 hover:bg-surface-gray-2 hover:text-ink-gray-8 focus-visible:focus-ring"
											:title="__('More options')"
											:aria-label="__('More options')"
										>
											<svg
												class="h-3.5 w-3.5"
												aria-hidden="true"
												viewBox="0 0 24 24"
												fill="none"
												stroke="currentColor"
												stroke-width="2"
											>
												<circle cx="5" cy="12" r="1" />
												<circle cx="12" cy="12" r="1" />
												<circle cx="19" cy="12" r="1" />
											</svg>
										</button>
									</Dropdown>
								</div>
							</template>
						</td>
					</tr>
				</tbody>
			</table>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { Badge, Dropdown } from "frappe-ui";
import CellValue from "./CellValue.vue";
import { __ } from "../translation";
import { displayCell, isEditable, visibleRows } from "../lib/gridModel";
import type { Band, Forecast, Period, Row } from "../types";

const props = defineProps<{ forecast: Forecast; currency: string; loading: boolean }>();
const emit = defineEmits<{
	(e: "open-cell", row: Row, period: Period): void;
	(e: "edit-cell", row: Row, period: Period, options?: { propagate?: boolean }): void;
	(e: "generator", row: Row, entryType: string): void;
	(e: "clear-category", row: Row): void;
}>();

const collapsed = ref(new Set<string>());
const scroller = ref<HTMLElement>();
const periods = computed(() => props.forecast.periods);
const rows = computed(() => visibleRows(props.forecast.rows, collapsed.value));

function toggle(id: string) {
	const next = new Set(collapsed.value);
	if (next.has(id)) next.delete(id);
	else next.add(id);
	collapsed.value = next;
}

function bandLabel(band: Band) {
	return band === "past" ? __("Realised") : band === "current" ? __("Realised / expected") : __("Forecast");
}

function rowClass(row: Row) {
	return {
		"font-semibold": row.type === "section" || row.type === "total",
		"font-bold": row.type === "opening" || row.type === "closing",
		"text-ink-gray-5": row.type === "uncategorised",
	};
}

function labelClass(row: Row) {
	return {
		"font-medium": row.type === "category" && row.is_group,
		"border-t border-outline-gray-2": row.type === "total" || row.type === "net",
	};
}

function cellClass(row: Row, period: Period) {
	return {
		"bg-surface-gray-1": row.type === "section" || row.type === "opening" || row.type === "closing",
		"border-t border-outline-gray-2": row.type === "total" || row.type === "net",
		"cursor-pointer hover:bg-surface-gray-2": isOpenable(row),
	};
}

function uncategorisedCount(row: Row) {
	return Object.values(row.cells).reduce((sum, cell) => sum + (cell.actual_count || 0), 0);
}

/** Rows whose cells drill down into their documents and bank movements. */
function isOpenable(row: Row) {
	return !["section", "opening", "closing", "net", "total"].includes(row.type);
}

// a double-click fires two clicks first: hold the drill-down long enough to tell them apart
let pendingClick: ReturnType<typeof setTimeout> | null = null;

function onClick(row: Row, period: Period, event: MouseEvent) {
	if (pendingClick) clearTimeout(pendingClick);
	// Enter and Space click with detail 0: no double-click follows, open at once
	if (event.detail === 0) {
		emit("open-cell", row, period);
		return;
	}
	pendingClick = setTimeout(() => {
		pendingClick = null;
		emit("open-cell", row, period);
	}, 260);
}

function onDoubleClick(row: Row, period: Period) {
	if (pendingClick) {
		clearTimeout(pendingClick);
		pendingClick = null;
	}
	if (isEditable(row, period)) emit("edit-cell", row, period);
}

function onKeydown(event: KeyboardEvent, row: Row, period: Period) {
	if (event.key !== "F2" || !isEditable(row, period)) return;
	event.preventDefault();
	emit("edit-cell", row, period);
}

function moreOptions(row: Row) {
	return [
		{
			group: __("Fill from realised movements"),
			options: [
				{
					label: __("Average of past periods"),
					onClick: () => emit("generator", row, "Average of past periods"),
				},
				{ label: __("Average + growth"), onClick: () => emit("generator", row, "Custom") },
				{
					label: __("Same period last year"),
					onClick: () => emit("generator", row, "Same period last year"),
				},
			],
		},
		{
			group: __("Advanced"),
			options: [{ label: __("Remove manual forecasts"), onClick: () => emit("clear-category", row) }],
		},
	];
}

function scrollToPeriod(key: string, behavior: ScrollBehavior = "smooth") {
	const header = scroller.value?.querySelector<HTMLElement>(`th[data-period="${key}"]`);
	header?.scrollIntoView({ behavior, block: "nearest", inline: "center" });
}

/** Bring today's column into view when the history pushes it off screen (daily and weekly grids). */
function scrollToCurrent() {
	const current = periods.value.find((p) => p.band === "current");
	const el = scroller.value;
	if (!current || !el) return;
	const header = el.querySelector<HTMLElement>(`th[data-period="${current.key}"]`);
	if (!header) return;
	const labelWidth = el.querySelector<HTMLElement>("thead th")?.offsetWidth || 0;
	const target = header.offsetLeft - labelWidth - (el.clientWidth - labelWidth) * 0.35;
	if (target > 0) el.scrollTo({ left: target, behavior: "auto" });
}

watch(
	() => props.forecast.periods.map((p) => p.key).join(),
	() => nextTick(scrollToCurrent),
	{ immediate: true }
);

defineExpose({ scrollToPeriod, scrollToCurrent });
</script>
