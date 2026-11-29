<script setup>
import { computed, ref } from "vue";
import { Alert } from "frappe-ui";

import FileDrop from "./components/FileDrop.vue";
import ImportBanner from "./components/ImportBanner.vue";
import ImportHeader from "./components/ImportHeader.vue";
import LogList from "./components/LogList.vue";
import ProgressPanel from "./components/ProgressPanel.vue";
import StatCards from "./components/StatCards.vue";
import StepList from "./components/StepList.vue";
import { next_step } from "./logic.js";
import { upload_file } from "./api.js";
import { build_steps } from "./steps.js";
import { useFecImport } from "./useFecImport.js";

// The Import tab of FEC Import: the file, the steps to get it into the books, live
// progress, and the log of every voucher. What changes the form itself (the file, the
// active tab, a reload) goes to fec_import.js as DOM events.

const props = defineProps({
	doctype: { type: String, default: "FEC Import" },
	name: { type: String, default: null },
	doc: { type: Object, default: () => ({}) },
	is_new: { type: Boolean, default: false },
	read_only: { type: Boolean, default: false },
});

const __ = window.__;
const element = ref(null);

function send(name, detail = {}) {
	element.value?.dispatchEvent(new CustomEvent(name, { bubbles: true, composed: true, detail }));
}

const state = useFecImport(props, { on_changed: () => send("fec-import-reload") });
const { summary, preparation, progress, status, running, busy, query } = state;

const doc = computed(() => ({ ...props.doc, status: status.value }));
const steps = computed(() =>
	build_steps({
		doc: props.doc,
		status: status.value,
		summary: summary.value,
		preparation: preparation.value,
		running: running.value,
		busy,
	})
);
const next = computed(() => next_step(steps.value));
const currency = computed(() => window.erpnext?.get_currency?.(props.doc.company));
const has_file = computed(() => Boolean(props.doc.fec_file) && !props.is_new);

// A new import is saved first: the file is attached to it.
function saved_name() {
	if (props.name && !props.is_new) return Promise.resolve(props.name);
	return new Promise((resolve, reject) => send("fec-import-save", { resolve, reject }));
}

async function upload(file) {
	const url = await upload_file(file, await saved_name());
	await new Promise((resolve) => send("fec-import-file", { url, resolve }));
}

function show_errors() {
	query.status = "Error";
	element.value?.querySelector("[data-log]")?.scrollIntoView({ behavior: "smooth" });
}
</script>

<template>
	<div ref="element" class="flex flex-col gap-4 pb-8 pt-2">
		<section
			v-if="!has_file"
			class="flex flex-col gap-4 rounded-6 border border-outline-gray-2 bg-surface-base px-6 py-5"
		>
			<div class="flex flex-col gap-1">
				<h3 class="text-lg-semibold text-ink-gray-9">{{ __("Import a FEC file") }}</h3>
				<p class="text-p-base text-ink-gray-6">
					{{
						__(
							"Bring a company's accounting history from another software: Dokos creates the missing accounts and journals, then one invoice or journal entry per voucher."
						)
					}}
				</p>
			</div>
			<FileDrop v-if="!read_only" :upload="upload" />
		</section>

		<template v-else>
			<ImportHeader
				:doc="doc"
				:busy="running"
				@open-details="send('fec-import-open-tab', { fieldname: 'details_tab' })"
				@replace="send('fec-import-file', { url: null })"
			/>
			<Alert v-if="state.error.value" theme="red" :title="state.error.value" />
			<ImportBanner v-if="summary" :doc="doc" :summary="summary" @show-errors="show_errors" />
			<ProgressPanel v-if="running" :progress="progress" :status="status" />
			<StepList
				:steps="steps"
				:next="read_only ? null : next"
				:read-only="read_only"
				@run="state.run"
			/>
			<template v-if="summary?.documents">
				<StatCards :summary="summary" :filter="query.status" @filter="query.status = $event" />
				<LogList
					v-model:filter="query.status"
					v-model:search="query.search"
					data-log
					:logs="summary.logs"
					:counts="summary.counts"
					:total="summary.documents"
					:limit="query.limit"
					:running="running || read_only"
					:currency="currency"
					@retry="(name) => state.retry([name])"
					@retry-all="state.retry()"
					@more="state.more"
					@open-list="send('fec-import-open-list')"
				/>
			</template>
		</template>
	</div>
</template>
