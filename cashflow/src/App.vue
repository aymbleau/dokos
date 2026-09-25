<template>
	<div class="cf-app flex flex-col gap-3 text-base text-ink-gray-8">
		<Toolbar
			v-model:filters="filters"
			:accounts="forecast?.accounts || []"
			:scenarios="scenarios"
			:proposals="proposals"
			:currency="currency"
			:loading="loading"
			@refresh="load"
			@export="exportCsv"
			@navigate="openLink"
			@new-entry="openNewEntry()"
		/>

		<div
			v-if="error"
			role="alert"
			class="rounded-md border border-outline-red-2 bg-surface-red-1 px-3 py-2 text-sm text-ink-red-7"
		>
			{{ error }}
		</div>

		<KpiCards
			v-if="forecast"
			:kpis="forecast.kpis"
			:currency="currency"
			:threshold="forecast.threshold"
			:periods="forecast.periods"
			:chart="forecast.chart"
			:opening="forecast.opening"
		/>

		<DiagnosticsBanner
			v-if="forecast && forecast.diagnostics?.length"
			:diagnostics="forecast.diagnostics"
			:currency="currency"
			:company="filters.company"
			:desk-base="deskBase"
			@navigate="openLink"
			@changed="load"
		/>

		<div
			v-if="forecast && forecast.alerts.length"
			class="flex items-center gap-3 rounded-md border px-3 py-2 text-sm"
			:style="{
				background: 'var(--cf-alert-bg)',
				color: 'var(--cf-alert-fg)',
				borderColor: 'var(--cf-alert-line)',
			}"
		>
			<svg
				aria-hidden="true"
				class="h-4 w-4 shrink-0"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<path
					d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3M12 9v4M12 17h.01"
				/>
			</svg>
			<span class="flex-1">
				{{
					__("The projected balance falls below {0} in {1} ({2}).", [
						formatMoney(forecast.threshold, currency),
						forecast.alerts[0].period,
						formatMoney(forecast.alerts[0].balance, currency),
					])
				}}
				<template v-if="compareFirstBreach && compareFirstBreach !== forecast.alerts[0].period">
					{{
						__("With the {0} scenario, from {1}.", [
							forecast.compare!.scenario,
							compareFirstBreach,
						])
					}}
				</template>
			</span>
			<Button variant="outline" size="sm" @click="scrollToPeriod(forecast.alerts[0].key)">{{
				__("Show {0}", [forecast.alerts[0].period])
			}}</Button>
		</div>

		<ForecastChart v-if="forecast" :forecast="forecast" :currency="currency" />

		<ForecastGrid
			v-if="forecast"
			ref="grid"
			:forecast="forecast"
			:currency="currency"
			:loading="loading"
			@open-cell="openDetails"
			@edit-cell="openEditor"
			@generator="openGenerator"
			@clear-category="clearCategory"
		/>

		<div v-else-if="loading" class="py-12 text-center text-sm text-ink-gray-5">
			{{ __("Loading the forecast...") }}
		</div>

		<CellDetails
			v-model:open="details.open"
			:filters="filters"
			:forecast="forecast"
			:flow="details.flow"
			:category="details.category"
			:period-key="details.periodKey"
			:label="details.label"
			:currency="currency"
			:desk-base="deskBase"
			@changed="load"
			@navigate="openLink"
			@new-entry="openNewEntry"
		/>
		<CellEditor
			v-model:open="editor.open"
			:filters="filters"
			:category="editor.category"
			:period="editor.period"
			:currency="currency"
			:initial="editor.initial"
			:propagate="editor.propagate"
			@saved="load"
		/>
		<GeneratorDialog
			v-model:open="generator.open"
			:filters="filters"
			:category="generator.category"
			:entry-type="generator.entryType"
			@saved="load"
		/>
		<ForecastEntryDialog
			v-model:open="entry.open"
			:filters="filters"
			:forecast="forecast"
			:category="entry.category"
			:period="entry.period"
			@saved="load"
			@navigate="openLink"
		/>
		<LinkDialog
			:open="link.open"
			:target="link.target"
			:desk-base="deskBase"
			@update:open="onLinkDialogOpen"
			@navigate="navigate"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from "vue";
import { Button } from "frappe-ui";
import Toolbar from "./components/Toolbar.vue";
import KpiCards from "./components/KpiCards.vue";
import DiagnosticsBanner from "./components/DiagnosticsBanner.vue";
import ForecastChart from "./components/ForecastChart.vue";
import ForecastGrid from "./components/ForecastGrid.vue";
import CellDetails from "./components/CellDetails.vue";
import CellEditor from "./components/CellEditor.vue";
import GeneratorDialog from "./components/GeneratorDialog.vue";
import ForecastEntryDialog from "./components/ForecastEntryDialog.vue";
import LinkDialog from "./components/LinkDialog.vue";
import { api } from "./api";
import { __ } from "./translation";
import { formatMoney } from "./lib/format";
import { toCsv } from "./lib/gridModel";
import { opensInDialog, targetRoute, type LinkTarget } from "./lib/links";
import type { Filters, Forecast, Period, Row } from "./types";
import type { MountProps } from "./main";

const props = defineProps<MountProps>();

const STORAGE_KEY = "erpnext:cashflow:filters";

function storedFilters(): Partial<Filters> {
	try {
		return JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
	} catch {
		return {};
	}
}

const filters = reactive<Filters>({
	company: props.company || "",
	bank_accounts: null,
	granularity: "Monthly",
	history_months: 3,
	horizon_months: 6,
	mode: "committed",
	scenario: null,
	compare_scenario: null,
	...storedFilters(),
	...(props.filters || {}),
});
if (props.company) filters.company = props.company;

const forecast = ref<Forecast | null>(null);
const proposals = ref(0);
const scenarios = ref<{ name: string; company: string | null }[]>([]);
const loading = ref(false);
const error = ref<string | null>(null);
const grid = ref<InstanceType<typeof ForecastGrid> | null>(null);

const currency = computed(() => forecast.value?.currency || "EUR");
const compareFirstBreach = computed(() => forecast.value?.compare?.alerts?.[0]?.period || null);
const deskBase = computed(() => props.deskBase || "app");

let settingsApplied = false;

async function load() {
	if (!filters.company) return;
	loading.value = true;
	error.value = null;
	try {
		forecast.value = await api.getForecast({ ...filters });
		if (!settingsApplied) {
			settingsApplied = true;
			const stored = storedFilters();
			const settings = forecast.value.settings;
			// first visit: take the site defaults, later visits keep the user's choices
			if (!Object.keys(stored).length && !props.filters) {
				filters.granularity = settings.default_granularity;
				filters.history_months = settings.default_history_months;
				filters.horizon_months = settings.default_horizon_months;
				filters.mode = settings.default_mode === "Order Book" ? "order_book" : "committed";
				if (
					filters.granularity !== forecast.value.granularity ||
					filters.mode !== forecast.value.mode
				) {
					forecast.value = await api.getForecast({ ...filters });
				}
			}
		}
	} catch (e: any) {
		error.value = e?.messages?.join(" ") || e?.message || __("Could not load the forecast");
	} finally {
		loading.value = false;
	}
}

async function loadScenarios() {
	if (!filters.company) return;
	try {
		scenarios.value = await api.getScenarios(filters.company);
	} catch {
		scenarios.value = [];
	}
	try {
		proposals.value = (await api.getRecurringProposals(filters.company)).count;
	} catch {
		proposals.value = 0;
	}
}

watch(
	() => ({ ...filters, bank_accounts: filters.bank_accounts ? [...filters.bank_accounts] : null }),
	(value, old) => {
		localStorage.setItem(STORAGE_KEY, JSON.stringify(value));
		if (old && value.company !== old.company) {
			filters.bank_accounts = null;
			filters.scenario = null;
			filters.compare_scenario = null;
			loadScenarios();
		}
		load();
	},
	{ deep: true }
);

onMounted(() => {
	loadScenarios();
	load();
});

// ---- overlays -----------------------------------------------------------

/**
 * reka's modal layers (dialogs, dropdown menus) set `pointer-events: none` on <body> and
 * restore it when they unmount, after their leave animation. Opening a dialog while a menu
 * is still closing, or leaving the page while a dialog is, leaves the body locked: wait
 * for the release first.
 */
async function bodyReleased(timeout = 300) {
	await nextTick();
	const deadline = Date.now() + timeout;
	while (document.body.style.pointerEvents === "none" && Date.now() < deadline) {
		await new Promise((resolve) => setTimeout(resolve, 20));
	}
}

function closeOverlays() {
	details.open = false;
	editor.open = false;
	generator.open = false;
	entry.open = false;
	link.open = false;
	link.reopenDetails = false;
}

defineExpose({ closeOverlays });

// ---- cell interactions --------------------------------------------------

const details = reactive({
	open: false,
	flow: "Inflow",
	category: null as string | null,
	periodKey: "",
	label: "",
});
const editor = reactive({
	open: false,
	category: "",
	period: null as Period | null,
	initial: 0,
	propagate: false,
});
const generator = reactive({ open: false, category: "", entryType: "Average of past periods" });
const entry = reactive({ open: false, category: "", period: null as Period | null });

function openDetails(row: Row, period: Period) {
	if (!row.flow) return;
	details.flow = row.flow;
	details.category = row.category;
	details.periodKey = period.key;
	details.label = `${row.label} · ${period.label}`;
	details.open = true;
}

function openEditor(row: Row, period: Period, options: { propagate?: boolean } = {}) {
	if (!row.category) return;
	editor.category = row.category;
	editor.period = period;
	editor.initial = Math.abs(row.cells[period.key]?.forecast || 0);
	editor.propagate = Boolean(options.propagate);
	editor.open = true;
}

async function openNewEntry(category: string | null = null, periodKey: string | null = null) {
	closeOverlays();
	await bodyReleased();
	entry.category = category || "";
	entry.period = forecast.value?.periods.find((p) => p.key === periodKey) || null;
	entry.open = true;
}

async function openGenerator(row: Row, entryType: string) {
	if (!row.category) return;
	if (entryType === "Custom") {
		// may come from the ⋯ menu, which is still closing
		await bodyReleased();
		generator.category = row.category;
		generator.entryType = "Average + growth";
		generator.open = true;
		return;
	}
	loading.value = true;
	try {
		await api.applyGenerator({ ...filters }, row.category, entryType, 3, 0, "Add to documents");
		await load();
	} catch (e: any) {
		error.value = e?.messages?.join(" ") || e?.message || __("Could not apply the forecast method");
		loading.value = false;
	}
}

async function clearCategory(row: Row) {
	if (!row.category) return;
	loading.value = true;
	try {
		await api.removeGeneratedEntries({ ...filters }, row.category);
		await load();
	} catch (e: any) {
		error.value = e?.messages?.join(" ") || e?.message || __("Could not remove the entries");
		loading.value = false;
	}
}

function scrollToPeriod(key: string) {
	grid.value?.scrollToPeriod(key);
}

function exportCsv() {
	if (!forecast.value) return;
	const csv = toCsv(forecast.value.rows, forecast.value.periods, {
		category: __("Category"),
		realised: __("Realised"),
		forecast: __("Forecast"),
	});
	const blob = new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8;" });
	const link = document.createElement("a");
	link.href = URL.createObjectURL(blob);
	link.download = `cash-flow-forecast-${filters.company}.csv`;
	link.click();
	URL.revokeObjectURL(link.href);
}

// ---- links --------------------------------------------------------------

const link = reactive({ open: false, target: null as LinkTarget | null, reopenDetails: false });

/** Documents and lists open in the page's own dialog; full desk pages are navigated to. */
async function openLink(target: LinkTarget) {
	if (!opensInDialog(target)) return navigate(targetRoute(target));
	// one modal at a time: the drill-down comes back when the preview is closed
	const reopenDetails = details.open;
	closeOverlays();
	await bodyReleased();
	link.target = target;
	link.reopenDetails = reopenDetails;
	link.open = true;
}

async function onLinkDialogOpen(value: boolean) {
	link.open = value;
	if (value || !link.reopenDetails) return;
	link.reopenDetails = false;
	await bodyReleased();
	details.open = true;
}

async function navigate(route: string) {
	closeOverlays();
	await bodyReleased();
	if (props.onNavigate) props.onNavigate(route);
	else window.open(route, "_blank");
}
</script>
