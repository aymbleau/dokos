<template>
	<div class="transactions-table" @click.capture="on_table_click">
		<div class="rec-panel-head">
			<div class="rec-panel-head__titles">
				<h4 class="dk-sh__title rec-panel-head__title">{{ __("Bank Transactions") }}</h4>
				<p class="dk-sh__meta rec-panel-head__subtitle">
					{{ __("Select one or more lines to reconcile") }}
				</p>
			</div>
			<div ref="filter_tabs_ref" class="rec-panel-head__filter"></div>
		</div>

		<ReconciliationTable
			:rows="tableData"
			:columns="columns"
			selectable
			server-mode
			:search="search"
			:sort-field="sort_field"
			:sort-order="sort_order"
			:offset="offset"
			:page-size="page_size"
			:total="total"
			:loading="loading"
			:error="error"
			@update:search="change_search"
			@sort-change="change_sort"
			@page-change="change_page"
			@page-size-change="change_page_size"
			@retry="get_transaction_list"
			:search-fields="['description', 'reference_number', 'bank_party_name']"
			:search-placeholder="__('Search description, reference or party')"
			:placeholder="__('No data available for this period')"
			@update:selection="onSelectionChange"
		>
			<!-- @dokos: money in / money out and receipt filters -->
			<template #toolbar>
				<div class="rec-toolbar-filters">
					<div ref="direction_tabs_ref"></div>
					<div ref="receipt_tabs_ref"></div>
				</div>
			</template>
		</ReconciliationTable>

		<div class="rec-panel-actions">
			<button
				type="button"
				class="es-button"
				:title="__('Automatically reconcile this page')"
				:disabled="loading || auto_reconciling || !tableData.length"
				:aria-busy="auto_reconciling ? 'true' : undefined"
				@click="auto_reconciliation"
			>
				<span class="es-spinner" aria-hidden="true"></span>
				<span class="es-button__label">{{ __("Auto Reconcile") }}</span>
			</button>
			<!-- @dokos: treasury category of the selected lines (see cash_flow_forecast.allocation) -->
			<button
				v-if="selected_transactions.length"
				type="button"
				class="es-button"
				@click="set_cash_flow_category(selected_transactions.map((t) => t.name))"
			>
				<span class="es-button__label">{{ __("Set cash flow category") }}</span>
			</button>
			<!-- @dokos: receipt requests for the selected lines -->
			<button
				v-if="selected_transactions.length"
				type="button"
				class="es-button"
				@click="request_receipts(selected_names())"
			>
				<span class="es-button__label">{{ __("Request receipts") }}</span>
			</button>
			<button
				v-if="selected_transactions.length"
				type="button"
				class="es-button"
				@click="mark_receipts_not_needed(selected_names())"
			>
				<span class="es-button__label">{{ __("Receipt not needed") }}</span>
			</button>
			<button
				v-if="selected_transactions.length"
				type="button"
				class="es-button"
				data-variant="solid"
				@click="make_journal_entry"
			>
				<span class="es-button__label">{{ __("Match with a new journal entry") }}</span>
			</button>
		</div>
	</div>
</template>

<script setup>
import { ref, watch, onMounted, onUnmounted } from "vue";
import ReconciliationTable from "./ReconciliationTable.vue";
import { show_auto_reconciliation_proposals } from "../auto_reconciliation_proposals.js"; // @dokos

const props = defineProps({
	bank_account: {
		type: String,
		default: null,
	},
	start_date: {
		type: String,
		default: null,
	},
	end_date: {
		type: String,
		default: null,
	},
	selected_transactions: {
		type: Array,
		default: () => [],
	},
	// @dokos: the bank account's currency, the fallback when a row carries none
	currency: {
		type: String,
		default: null,
	},
});

const tableData = ref([]);
const list_filter = ref("Unreconciled");
const search = ref("");
const sort_field = ref("date");
const sort_order = ref("desc");
const offset = ref(0);
const page_size = ref(100);
const total = ref(0);
const loading = ref(false);
const error = ref("");
const auto_reconciling = ref(false);
let request_id = 0;
let search_timer;
let disposed = false;

// @dokos: "Bank Transaction" context = the bank verb ("Rapproché"), not "Réconcilié"
const filters = [
	{ value: "All", label: __("All") },
	{ value: "Unreconciled", label: __("Unreconciled", null, "Bank Transaction") },
	{ value: "Reconciled", label: __("Reconciled", null, "Bank Transaction") },
];
const filter_tabs_ref = ref(null);

// @dokos: money in / money out filter, applied by the server query like the status
const money_direction = ref("All");
const direction_tabs_ref = ref(null);
const directions = [
	{ value: "All", label: __("All") },
	{
		value: "In",
		label: __("Money in"),
		icon_left: "arrow-down-left",
		css_class: "rec-direction-in",
	},
	{
		value: "Out",
		label: __("Money out"),
		icon_left: "arrow-up-right",
		css_class: "rec-direction-out",
	},
];

// @dokos: receipt filter; "Missing" also covers the requested receipts
const receipt_filter = ref("All");
const receipt_tabs_ref = ref(null);
const receipt_filters = [
	{ value: "All", label: __("All") },
	{ value: "Missing", label: __("Missing", null, "Receipt"), icon_left: "paperclip" },
	{ value: "Requested", label: __("Requested", null, "Receipt") },
];

const formatDate = (value) => (value ? frappe.datetime.str_to_user(value) : "");
// @dokos: one money format for the whole page (the currency's own precision)
const formatAmount = (value, row) =>
	value ? erpnext.dokos.ui.format_money(value, row.currency || props.currency) : "";
const formatLink = (value) =>
	value
		? `<a href="${value}" target="_blank" rel="noopener noreferrer" title="${frappe.utils.escape_html(
				__("Open")
		  )}">${frappe.utils.icon("external-link", "sm", "", "", "", true)}</a>`
		: "";

const PROVENANCE_LABELS = {
	Voucher: __("Accounting"),
	Rule: __("Rule"),
	"Bank Category": __("Bank category"),
	Party: __("Party default"),
	Manual: __("Manual"),
};

// @dokos: category chip; the provenance says where it comes from (accounting documents once reconciled)
const formatCashFlowCategory = (value, row) => {
	const escape = frappe.utils.escape_html;
	const label = value ? escape(value) : __("Uncategorised");
	const provenance = row.cash_flow_provenance ? PROVENANCE_LABELS[row.cash_flow_provenance] : "";
	const title = provenance ? `${__("Source")}: ${provenance}` : __("Click to categorise");
	const suffix = provenance
		? `<span class="cf-category-chip__provenance">${escape(provenance)}</span>`
		: "";
	return `<a href="#" class="cf-category-chip ${
		value ? "" : "cf-category-chip--empty"
	}" data-name="${escape(row.name)}" title="${escape(title)}">${label}${suffix}</a>`;
};

// @dokos: receipt chip; the label carries the state, the click opens the receipts
const formatReceipt = (value, row) => {
	const escape = frappe.utils.escape_html;
	const state =
		value === "Requested" && row.receipt_holder
			? __("Requested from {0}", [frappe.user.full_name(row.receipt_holder)])
			: erpnext.accounts.receipt_status_label(value);
	const name = __("Receipt: {0} — open", [state]);
	return `<button type="button" class="rec-receipt-chip" data-name="${escape(
		row.name
	)}" aria-label="${escape(name)}" title="${escape(state)}">${erpnext.accounts.receipt_pill_html(
		value
	)}</button>`;
};

const columns = [
	{ field: "date", label: __("Date"), format: formatDate, sortable: true },
	{ field: "bank_party_name", label: __("Party"), primary: true },
	{ field: "description", label: __("Description"), html: true },
	{
		field: "amount",
		label: __("Amount"),
		align: "right",
		numeric: true,
		format: formatAmount,
		sortable: true,
	},
	{
		field: "debit",
		label: __("Debit"),
		align: "right",
		numeric: true,
		format: formatAmount,
		hidden: true,
	},
	{
		field: "credit",
		label: __("Credit"),
		align: "right",
		numeric: true,
		format: formatAmount,
		hidden: true,
	},
	{
		field: "allocated_amount",
		label: __("Allocated Amount"),
		align: "right",
		numeric: true,
		format: formatAmount,
		hidden: true,
	},
	{ field: "reference_number", label: __("Reference Number"), hidden: true },
	// @dokos: cash flow category with its provenance; click the chip to change it
	{
		field: "cash_flow_category",
		label: __("Cash Flow Category"),
		html: true,
		noSelect: true,
		format: formatCashFlowCategory,
	},
	// @dokos: receipt status; click the chip to see, upload or request the receipt
	{
		field: "receipt_status",
		label: __("Receipt", null, "Bank Transaction"),
		html: true,
		noSelect: true,
		format: formatReceipt,
	},
	{
		field: "link",
		label: "",
		align: "center",
		html: true,
		noSelect: true,
		fixed: true,
		format: formatLink,
	},
];

// @dokos: query changes invalidate both pending responses and actionable selections.
function invalidate_list() {
	clearTimeout(search_timer);
	request_id += 1;
	tableData.value = [];
	total.value = 0;
	error.value = "";
	loading.value = true;
	emit("transactionsChange", []);
	return request_id;
}

function query_parameters() {
	return {
		bank_account: props.bank_account,
		start_date: props.start_date,
		end_date: props.end_date,
		status: list_filter.value,
		direction: money_direction.value, // @dokos
		receipt: receipt_filter.value, // @dokos
		search: search.value,
		offset: offset.value,
		page_size: page_size.value,
		sort_field: sort_field.value,
		sort_order: sort_order.value,
	};
}

async function get_transaction_list() {
	if (disposed) return;
	const current_request = invalidate_list();
	if (!props.bank_account || !props.start_date || !props.end_date) {
		loading.value = false;
		return;
	}
	try {
		const result = await frappe.xcall(
			"erpnext.accounts.page.bank_reconciliation.bank_reconciliation.get_bank_transactions",
			query_parameters()
		);
		if (disposed || current_request !== request_id) return;
		total.value = result.total;
		if (offset.value && offset.value >= result.total) {
			offset.value = Math.max(0, Math.ceil(result.total / page_size.value) - 1) * page_size.value;
			return get_transaction_list();
		}
		tableData.value = result.rows.map((transaction) => ({
			...transaction,
			amount: flt(transaction.amount, 2),
			link: frappe.utils.get_form_link("Bank Transaction", transaction.name),
		}));
	} catch (err) {
		if (!disposed && current_request === request_id) {
			error.value = __("Unable to load transactions. Please retry.");
		}
	} finally {
		if (!disposed && current_request === request_id) loading.value = false;
	}
}

function change_search(value) {
	search.value = value;
	offset.value = 0;
	invalidate_list();
	search_timer = setTimeout(get_transaction_list, 300);
}

function change_sort({ field, direction }) {
	sort_field.value = field;
	sort_order.value = direction;
	offset.value = 0;
	get_transaction_list();
}

function change_page(value) {
	offset.value = value;
	get_transaction_list();
}

function change_page_size(value) {
	page_size.value = value;
	offset.value = 0;
	get_transaction_list();
}

// @dokos: categorisation of bank transactions for the cash flow forecast
function on_table_click(event) {
	const receipt_chip = event.target.closest(".rec-receipt-chip"); // @dokos
	const chip = receipt_chip || event.target.closest(".cf-category-chip");
	if (!chip) return;
	event.preventDefault();
	event.stopPropagation();
	if (receipt_chip) {
		erpnext.accounts.show_receipts("Bank Transaction", chip.dataset.name, get_transaction_list);
	} else {
		set_cash_flow_category([chip.dataset.name]);
	}
}

// @dokos: receipt requests
const selected_names = () => props.selected_transactions.map((t) => t.name);

function request_receipts(names) {
	erpnext.accounts.prompt_receipt_request(names, get_transaction_list);
}

function mark_receipts_not_needed(names) {
	erpnext.accounts.mark_receipts_not_needed(names, get_transaction_list);
}

function set_cash_flow_category(names) {
	if (!names.length) return;
	const current = names.length === 1 ? tableData.value.find((row) => row.name === names[0]) : null;
	const dialog = new frappe.ui.Dialog({
		title:
			names.length === 1
				? __("Cash Flow Category")
				: __("Cash Flow Category for {0} transactions", [names.length]),
		fields: [
			{
				fieldname: "cash_flow_category",
				fieldtype: "Link",
				options: "Cash Flow Category",
				label: __("Cash Flow Category"),
				default: current ? current.cash_flow_category : null,
				description: __(
					"Reconciled transactions take their category from the accounting documents; a category chosen here is kept whatever happens next. Leave empty to go back to the derived category."
				),
				get_query: () => ({ filters: { is_group: 0, disabled: 0 } }),
			},
		],
		primary_action_label: __("Save"),
		primary_action: (values) => {
			dialog.hide();
			frappe
				.xcall("erpnext.accounts.cash_flow_forecast.api.set_cash_flow_allocations_bulk", {
					bank_transactions: names,
					category: values.cash_flow_category || null,
				})
				.then(() => {
					frappe.show_alert({ message: __("Category saved"), indicator: "green" });
					get_transaction_list();
				});
		},
	});
	dialog.show();
}

function change_filter(filter) {
	list_filter.value = filter.value;
	offset.value = 0;
	get_transaction_list();
}

// @dokos: money in / money out filter
function change_direction(value) {
	money_direction.value = value;
	offset.value = 0;
	get_transaction_list();
}

// @dokos: receipt filter
function change_receipt_filter(value) {
	receipt_filter.value = value;
	offset.value = 0;
	get_transaction_list();
}

async function auto_reconciliation() {
	if (loading.value || auto_reconciling.value || !tableData.value.length) return;
	auto_reconciling.value = true;
	frappe.show_alert({ message: __("Automatic reconciliation in progress"), indicator: "green" });
	try {
		const summary = await frappe.xcall(
			"erpnext.accounts.page.bank_reconciliation.auto_bank_reconciliation.auto_bank_reconciliation",
			{ bank_transactions: tableData.value }
		);
		show_auto_reconciliation_summary(summary); // @dokos
		await get_transaction_list();
		show_auto_reconciliation_proposals(summary?.proposals, get_transaction_list); // @dokos
	} finally {
		auto_reconciling.value = false;
	}
}

// @dokos
function show_auto_reconciliation_summary(summary) {
	if (!summary) return;
	let message = __("{0} transaction(s) reconciled", [summary.reconciled]);
	if (summary.skipped) {
		message +=
			"<br>" +
			__("{0} transaction(s) left for manual reconciliation (ambiguous match)", [summary.skipped]);
	}
	if (summary.proposals?.length) {
		message += "<br>" + __("{0} proposal(s) to review", [summary.proposals.length]);
	}
	const needs_attention = summary.skipped || summary.proposals?.length;
	frappe.show_alert({ message, indicator: needs_attention ? "orange" : "green" }, 7);
}

async function make_journal_entry() {
	let data = [];
	const bank_account_gl = await frappe.db.get_value("Bank Account", props.bank_account, "account");
	const dialog = new frappe.ui.Dialog({
		size: "large",
		fields: [
			{
				fieldname: "journal_entry_template",
				fieldtype: "Link",
				options: "Journal Entry Template",
				label: __("Journal Entry Template"),
				reqd: 1,
				onchange: () => {
					const values = dialog.get_values();
					update_preview_table(values);
				},
				get_query: () => ({
					query: "erpnext.accounts.doctype.journal_entry_template.journal_entry_template.get_bank_journal_entry_template",
					filters: {
						bank_account: bank_account_gl.message.account,
					},
				}),
			},
			{
				fieldname: "journal_entry_preview",
				fieldtype: "Table",
				label: __("Journal Entry"),
				get_data: () => {
					return data;
				},
				in_place_edit: true,
				cannot_add_rows: true,
				fields: [
					{
						fieldname: "account",
						fieldtype: "Link",
						options: "Account",
						label: __("Account"),
						in_list_view: 1,
					},
					{
						fieldname: "party_type",
						fieldtype: "Link",
						options: "Doctype",
						label: __("Party Type"),
						hidden: 1,
					},
					{
						fieldname: "party",
						fieldtype: "Dynamic Link",
						options: "party_type",
						label: __("Party"),
						hidden: 1,
					},
					{
						fieldname: "project",
						fieldtype: "Link",
						options: "Project",
						label: __("Project"),
						hidden: 1,
					},
					{
						fieldname: "cost_center",
						fieldtype: "Link",
						options: "Cost Center",
						label: __("Cost Center"),
						hidden: 1,
					},
					{
						fieldname: "debit",
						fieldtype: "Currency",
						label: __("Debit"),
						in_list_view: 1,
						change: function () {
							set_totals();
						},
					},
					{
						fieldname: "credit",
						fieldtype: "Currency",
						label: __("Credit"),
						in_list_view: 1,
						change: () => {
							set_totals();
						},
					},
				],
			},
			{
				fieldname: "section_break",
				fieldtype: "Section Break",
			},
			{
				fieldname: "debit",
				fieldtype: "Currency",
				label: __("Total Debit"),
				read_only: 1,
			},
			{
				fieldname: "column_break",
				fieldtype: "Column Break",
			},
			{
				fieldname: "credit",
				fieldtype: "Currency",
				label: __("Total Credit"),
				read_only: 1,
			},
		],
		title: __("Make a new entry and reconcile it"),
		primary_action_label: __("Create and reconcile"),
		primary_action: () => {
			set_totals();
			const values = dialog.get_values();
			const precision = cint(frappe.boot.sysdefaults && frappe.boot.sysdefaults.float_precision) || 2;
			if (flt(values.debit, precision) != flt(values.credit, precision)) {
				frappe.show_alert({
					message: __(`Total debit should be equal to total credit`),
					indicator: "green",
				});
				return;
			}

			frappe
				.call({
					method: "erpnext.accounts.page.bank_reconciliation.bank_reconciliation.make_journal_entry_and_reconcile",
					args: {
						template: dialog.get_values(),
						bank_account: props.bank_account,
						transactions: props.selected_transactions,
					},
				})
				.then(() => {
					frappe.show_alert({
						message: __(`Voucher created and automatically reconciled`),
						indicator: "green",
					});
					get_transaction_list();
				});
			dialog.hide();
		},
	});
	dialog.show();

	const update_preview_table = async (values) => {
		data = [];
		if (!values.journal_entry_template) {
			dialog.fields_dict.journal_entry_preview.grid.refresh();
			return;
		}

		await frappe.model.with_doctype("Journal Entry Template");
		await frappe.model.with_doc("Journal Entry Template", values.journal_entry_template);
		const doc = frappe.get_doc("Journal Entry Template", values.journal_entry_template);

		let total_allocated = false;
		const total_amount = props.selected_transactions.reduce((prev, curr) => prev + curr.amount, 0.0);

		doc.accounts.forEach((row) => {
			if (bank_account_gl.message.account == row.account) {
				data.push({
					account: row.account,
					party_type: row.party_type,
					party: row.party,
					cost_center: row.cost_center,
					project: row.project,
					debit: total_amount > 0 ? Math.abs(total_amount) : 0.0,
					credit: total_amount < 0 ? Math.abs(total_amount) : 0.0,
				});
			} else {
				data.push({
					account: row.account,
					party_type: row.party_type,
					party: row.party,
					cost_center: row.cost_center,
					project: row.project,
					debit: total_amount < 0 && !total_allocated ? Math.abs(total_amount) : 0.0,
					credit: total_amount > 0 && !total_allocated ? Math.abs(total_amount) : 0.0,
				});
				if (!total_allocated) {
					total_allocated = true;
				}
			}
		});
		set_totals();
		dialog.fields_dict.journal_entry_preview.grid.refresh();
	};

	const set_totals = () => {
		const values = dialog.get_values();
		dialog.set_value(
			"debit",
			values.journal_entry_preview.reduce((prev, curr) => prev + curr.debit, 0.0)
		);
		dialog.set_value(
			"credit",
			values.journal_entry_preview.reduce((prev, curr) => prev + curr.credit, 0.0)
		);
	};
}

const emit = defineEmits(["transactionsChange"]);
function onSelectionChange(selection) {
	emit("transactionsChange", selection);
}

watch(
	() => [props.bank_account, props.start_date, props.end_date],
	() => {
		offset.value = 0;
		get_transaction_list();
	},
	{ flush: "sync" }
);

onMounted(() => {
	// @dokos: the status filter is the framework segmented control (es-tab-buttons)
	$(filter_tabs_ref.value).append(
		erpnext.dokos.ui.tab_buttons({
			label: __("Filter transactions"),
			options: filters,
			value: list_filter.value,
			on_change: (value) => change_filter({ value }),
		})
	);
	// @dokos: money in / money out filter
	$(direction_tabs_ref.value).append(
		erpnext.dokos.ui.tab_buttons({
			label: __("Transaction direction"),
			type: "ghost",
			options: directions,
			value: money_direction.value,
			on_change: change_direction,
		})
	);
	// @dokos: receipt filter
	$(receipt_tabs_ref.value).append(
		erpnext.dokos.ui.tab_buttons({
			label: __("Receipts"),
			type: "ghost",
			options: receipt_filters,
			value: receipt_filter.value,
			on_change: change_receipt_filter,
		})
	);
	get_transaction_list();
});

onUnmounted(() => {
	disposed = true;
	request_id += 1;
	clearTimeout(search_timer);
});

defineExpose({
	get_transaction_list,
});
</script>

<style lang="scss" scoped>
/* @dokos: scoped — these rules used to leak into the whole desk */
.transactions-table {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 3);
}

/* @dokos: direction arrows; the tabs are appended outside Vue, hence :deep */
.transactions-table :deep(.rec-direction-in > svg) {
	--icon-stroke: var(--ink-green-7);
}
.transactions-table :deep(.rec-direction-out > svg) {
	--icon-stroke: var(--ink-red-7);
}

/* @dokos: money in / money out and receipt filters side by side */
.rec-toolbar-filters {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: calc(var(--dk-space) * 2);
}

/* @dokos: receipt chip: a bare button around the status pill */
.transactions-table :deep(.rec-receipt-chip) {
	display: inline-flex;
	padding: 0;
	border: 0;
	border-radius: var(--dk-radius-full);
	background: none;
	cursor: pointer;
}
.transactions-table :deep(.rec-receipt-chip:hover .es-badge) {
	text-decoration: underline;
}
.transactions-table :deep(.rec-receipt-chip:focus-visible) {
	outline: 2px solid var(--primary);
	outline-offset: 2px;
}

/* cash flow category chips rendered inside the child table */
.transactions-table :deep(.cf-category-chip) {
	display: inline-flex;
	align-items: center;
	gap: calc(var(--dk-space) * 1.5);
	padding: 1px calc(var(--dk-space) * 2);
	border-radius: var(--dk-radius-full);
	background: var(--surface-gray-2);
	color: var(--dk-ink);
	font-size: var(--text-xs);
	text-decoration: none;
	white-space: nowrap;
}
.transactions-table :deep(.cf-category-chip:hover) {
	background: var(--surface-gray-3);
	text-decoration: none;
}
.transactions-table :deep(.cf-category-chip--empty) {
	background: var(--surface-amber-2);
	color: var(--dk-ink-amber);
}
.transactions-table :deep(.cf-category-chip__provenance) {
	color: var(--dk-ink-meta);
	font-size: var(--text-xs);
}
</style>
