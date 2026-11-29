import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";

import { call_method } from "./api.js";
import { is_running } from "./logic.js";

const PAGE = 50;

// Server state of one FEC Import: summary, log page, preparation checks, live progress,
// and the actions of the steps. Realtime events from the import's room keep it fresh.
export function useFecImport(props, { on_changed }) {
	const __ = window.__;
	const summary = ref(null);
	const preparation = ref(null);
	const live = ref(null);
	const error = ref("");
	const busy = reactive({});
	const query = reactive({ status: "All", search: "", limit: PAGE });

	const status = computed(() => summary.value?.status || props.doc.status || "Draft");
	const running = computed(() => is_running(status.value));
	const progress = computed(() => live.value || summary.value?.progress || null);

	async function load_summary() {
		if (!props.name) return;
		try {
			const previous = summary.value?.status;
			summary.value = await call_method(props.name, "get_import_summary", {
				status: query.status === "All" ? null : query.status,
				search: query.search || null,
				page_length: query.limit,
			});
			error.value = "";
			if (previous && previous !== summary.value.status) on_changed();
		} catch (exception) {
			error.value = exception.message;
		}
	}

	// Realtime keeps the tab live; polling covers a socket that is down.
	let poll = null;
	watch(
		running,
		(value) => {
			clearInterval(poll);
			if (value) poll = setInterval(load_summary, 4000);
		},
		{ immediate: true }
	);

	async function load_preparation() {
		if (!props.name || !props.doc.fec_file || !props.doc.company) {
			preparation.value = null;
			return;
		}
		try {
			preparation.value = await call_method(props.name, "get_preparation");
		} catch {
			// a file that cannot be read shows up when the import runs
			preparation.value = null;
		}
	}

	const STEP_METHODS = {
		accounts: "create_accounts",
		journals: "create_journals",
		import: "upload_fec",
		reconcile: "auto_reconcile_entries",
	};

	async function run(step, args = {}) {
		busy[step] = true;
		error.value = "";
		try {
			const result = await call_method(props.name, STEP_METHODS[step] || step, args);
			after_run(step, result);
			return result;
		} catch (exception) {
			error.value = exception.message;
		} finally {
			busy[step] = false;
		}
	}

	function after_run(step, result) {
		if (step === "accounts" || step === "journals") {
			toast(
				step === "accounts"
					? __("{0} accounts created. Set their account type, mainly for class 4.", [
							result.created,
					  ])
					: __("{0} journals created. Check the Bank and Cash ones.", [result.created])
			);
			load_preparation();
		} else if (step === "reconcile") {
			toast(__("Reconciliation started."));
		}
		load_summary();
		on_changed();
	}

	const retry = (names) => run("retry_documents", names ? { names } : {});

	function toast(message) {
		window.frappe?.show_alert?.({ message, indicator: "green" });
	}

	// Realtime: progress of reading and creating, then each processed voucher.
	let reload_timer = null;
	function reload_soon() {
		clearTimeout(reload_timer);
		reload_timer = setTimeout(load_summary, 800);
	}

	function on_progress(data) {
		if (data.fec_import !== props.name) return;
		live.value = data.current >= data.total ? null : data;
		if (!live.value) reload_soon();
	}

	function on_update(data) {
		if (data.fec_import !== props.name) return;
		reload_soon();
		// the import itself changed: the form shows the new status too
		if (!data.document || data.status !== status.value) on_changed();
	}

	onMounted(() => {
		window.frappe?.realtime?.on("fec_doc_update", on_progress);
		window.frappe?.realtime?.on("fec_import_update", on_update);
	});
	onBeforeUnmount(() => {
		window.frappe?.realtime?.off("fec_doc_update", on_progress);
		window.frappe?.realtime?.off("fec_import_update", on_update);
		clearTimeout(reload_timer);
		clearInterval(poll);
	});

	watch(
		() => [props.name, props.doc.status, props.doc.modified],
		() => load_summary(),
		{ immediate: true }
	);
	watch(
		() => [props.name, props.doc.fec_file, props.doc.company, props.doc.import_settings],
		() => load_preparation(),
		{ immediate: true }
	);

	let search_timer = null;
	watch(
		() => query.search,
		() => {
			clearTimeout(search_timer);
			search_timer = setTimeout(load_summary, 300);
		}
	);
	watch(
		() => query.status,
		() => {
			query.limit = PAGE;
			load_summary();
		}
	);
	const more = () => {
		query.limit += PAGE;
		load_summary();
	};

	return { summary, preparation, progress, status, running, error, busy, query, run, retry, more };
}
