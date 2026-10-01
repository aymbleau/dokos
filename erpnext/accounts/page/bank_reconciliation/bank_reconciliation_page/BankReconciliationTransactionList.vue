<template>
	<div class="transactions-table" @click.capture="on_table_click">
		<div class="rec-panel-head">
			<div class="rec-panel-head__titles">
				<h4 class="rec-panel-head__title">{{ __("Bank Transactions") }}</h4>
				<p class="rec-panel-head__subtitle">
					{{ __("Select one or more lines to reconcile") }}
				</p>
			</div>
			<div class="rec-segmented" role="group" :aria-label="__('Filter transactions')">
				<button
					v-for="(filter, i) in filters"
					:key="i"
					type="button"
					class="rec-segmented__btn"
					:class="{ 'rec-segmented__btn--active': list_filter == filter.value }"
					@click="change_filter(filter)"
				>
					{{ filter.label }}
				</button>
			</div>
		</div>

		<ReconciliationTable
			:rows="tableData"
			:columns="columns"
			selectable
			:search-fields="['description', 'reference_number', 'bank_party_name']"
			:search-placeholder="__('Search description, reference or party')"
			:placeholder="__('No data available for this period')"
			:row-filter="direction_filter"
			@update:selection="onSelectionChange"
		>
			<!-- @dokos: money in / money out filter, styled like the status filter -->
			<template #toolbar>
				<div class="rec-segmented" role="group" :aria-label="__('Transaction direction')">
					<button
						v-for="option in directions"
						:key="option.value"
						type="button"
						class="rec-segmented__btn"
						:class="[
							option.css_class,
							{ 'rec-segmented__btn--active': direction == option.value },
						]"
						:aria-pressed="direction == option.value"
						@click="direction = option.value"
					>
						<span v-if="option.icon" class="rec-direction__icon" v-html="option.icon"></span>
						{{ option.label }}
					</button>
				</div>
			</template>
		</ReconciliationTable>

		<div class="rec-panel-actions">
			<button type="button" class="btn btn-default btn-sm" @click="auto_reconciliation">
				{{ __("Automatic reconciliation") }}
			</button>
			<!-- @dokos: treasury category of the selected lines (see cash_flow_forecast.allocation) -->
			<button
				v-if="selected_transactions.length"
				type="button"
				class="btn btn-default btn-sm"
				@click="set_cash_flow_category(selected_transactions.map((t) => t.name))"
			>
				{{ __("Set cash flow category") }}
			</button>
			<button
				v-if="selected_transactions.length"
				type="button"
				class="btn btn-primary btn-sm"
				@click="make_journal_entry"
			>
				{{ __("Match with a new journal entry") }}
			</button>
		</div>
	</div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from "vue";
import ReconciliationTable from "./ReconciliationTable.vue";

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
});

const tableData = ref([]);
const list_filter = ref("Unreconciled");

const filters = [
	{ value: "All", label: __("All") },
	{ value: "Unreconciled", label: __("Unreconciled") },
	{ value: "Reconciled", label: __("Reconciled") },
];

// @dokos: money in / money out filter over the loaded rows (v5 has no server pagination),
// keyed on the bank line's own sign: a reconciled line's amount nets to zero
const movement = (row) => flt(row.credit) - flt(row.debit);
const direction = ref("All");
const directions = [
	{ value: "All", label: __("All") },
	{
		value: "In",
		label: __("Money in"),
		icon: frappe.utils.icon("arrow-down-left", "sm"),
		css_class: "rec-direction--in",
	},
	{
		value: "Out",
		label: __("Money out"),
		icon: frappe.utils.icon("arrow-up-right", "sm"),
		css_class: "rec-direction--out",
	},
];
const direction_filter = computed(() => {
	if (direction.value == "In") return (row) => movement(row) > 0;
	if (direction.value == "Out") return (row) => movement(row) < 0;
	return null;
});

const formatDate = (value) => (value ? frappe.datetime.str_to_user(value) : "");
const formatAmount = (value, row) => (value ? format_currency(value, row.currency) : "");
const formatLink = (value) =>
	value ? `<a href="${value}" target="_blank"><i class='uil uil-external-link-alt'></i></a>` : "";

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

const columns = [
	{ field: "date", label: __("Date"), format: formatDate, sortable: true },
	{ field: "bank_party_name", label: __("Party"), primary: true },
	{ field: "description", label: __("Description"), html: true },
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
	{
		field: "amount",
		label: __("Amount"),
		align: "right",
		numeric: true,
		format: formatAmount,
		sortable: true,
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

function get_transaction_list() {
	if (props.bank_account && props.start_date && props.end_date) {
		const query_filters = [
			["Bank Transaction", "bank_account", "=", props.bank_account],
			["Bank Transaction", "date", "between", [props.start_date, props.end_date]],
			["Bank Transaction", "docstatus", "=", 1],
		];

		if (list_filter.value == "Unreconciled") {
			query_filters.push(["Bank Transaction", "unallocated_amount", "!=", 0]);
		} else if (list_filter.value == "Reconciled") {
			query_filters.push(["Bank Transaction", "unallocated_amount", "=", 0]);
		}

		return frappe
			.xcall("frappe.client.get_list", {
				doctype: "Bank Transaction",
				order_by: "date DESC",
				fields: [
					"name",
					"date",
					"currency",
					"debit",
					"credit",
					"total_debit",
					"total_credit",
					"description",
					"allocated_amount",
					"unallocated_amount",
					"bank_account",
					"reference_number",
					"bank_party_name",
					"cash_flow_category", // @dokos
					"cash_flow_provenance", // @dokos
				],
				filters: query_filters,
				limit_page_length: 500,
				limit_start: 0,
			})
			.then((r) => {
				const mapped_transactions = r.map((transaction) => ({
					...transaction,
					// Round to the currency precision: the raw subtraction can produce binary
					// float noise (e.g. 314.41 - 260.29 = 54.120000000000005) that breaks the
					// server-side amount match against stored document amounts.
					amount: flt(
						transaction.credit -
							transaction.total_debit -
							(transaction.debit - transaction.total_credit),
						2
					),
					link: frappe.utils.get_form_link("Bank Transaction", transaction.name),
				}));

				tableData.value = mapped_transactions;
			});
	}
}

// @dokos: categorisation of bank transactions for the cash flow forecast
function on_table_click(event) {
	const chip = event.target.closest(".cf-category-chip");
	if (!chip) return;
	event.preventDefault();
	event.stopPropagation();
	set_cash_flow_category([chip.dataset.name]);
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
	get_transaction_list();
}

function auto_reconciliation() {
	frappe.show_alert({ message: __(`Automatic reconciliation in progress`), indicator: "green" });
	frappe
		.xcall(
			"erpnext.accounts.page.bank_reconciliation.auto_bank_reconciliation.auto_bank_reconciliation",
			// @dokos: only the transactions the direction filter shows
			{
				bank_transactions: direction_filter.value
					? tableData.value.filter(direction_filter.value)
					: tableData.value,
			}
		)
		.then(() => {
			get_transaction_list();
		});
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
		get_transaction_list();
	}
);

onMounted(() => {
	get_transaction_list();
});

defineExpose({
	get_transaction_list,
});
</script>

<style lang="scss">
.transactions-table {
	margin-bottom: 50px;
	margin-top: 1rem;
}

.rec-panel-head {
	display: flex;
	align-items: flex-start;
	justify-content: space-between;
	gap: 12px;
	flex-wrap: wrap;
	padding-bottom: 12px;
	margin-bottom: 12px;
	border-bottom: 1px solid var(--border-color);

	&__title {
		font-size: 16px;
		font-weight: 600;
		margin: 0 0 2px;
	}

	&__subtitle {
		font-size: 12px;
		color: var(--text-muted);
		margin: 0;
	}
}

.rec-segmented {
	display: inline-flex;
	gap: 4px;
	padding: 3px;
	background: var(--bg-color);
	border: 1px solid var(--border-color);
	border-radius: 999px;

	&__btn {
		border: none;
		background: transparent;
		color: var(--text-muted);
		font-size: 12px;
		font-weight: 600;
		padding: 4px 12px;
		border-radius: 999px;
		cursor: pointer;
		transition: all 0.15s;

		&:hover {
			color: var(--text-color);
		}

		&--active {
			background: var(--primary);
			color: white;

			&:hover {
				color: white;
			}
		}
	}
}

// @dokos: money in / money out pills, coloured by direction (word and arrow)
.rec-segmented__btn.rec-direction--in,
.rec-segmented__btn.rec-direction--out {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	--icon-stroke: currentColor;
}

.rec-segmented__btn.rec-direction--in,
.rec-segmented__btn.rec-direction--in:hover {
	color: var(--text-on-green);
}

.rec-segmented__btn.rec-direction--out,
.rec-segmented__btn.rec-direction--out:hover {
	color: var(--text-on-red);
}

// text-on-* turn near-white in dark, and the ink tokens are too light for small text in light
[data-theme="dark"] {
	.rec-segmented__btn.rec-direction--in,
	.rec-segmented__btn.rec-direction--in:hover {
		color: var(--ink-green-3);
	}

	.rec-segmented__btn.rec-direction--out,
	.rec-segmented__btn.rec-direction--out:hover {
		color: var(--ink-red-4);
	}
}

.rec-segmented__btn--active.rec-direction--in {
	background: var(--surface-green-2);
}

.rec-segmented__btn--active.rec-direction--out {
	background: var(--surface-red-2);
}

.rec-direction__icon {
	display: inline-flex;
}

.rec-panel-actions {
	display: flex;
	justify-content: center;
	gap: 8px;
	margin-top: 16px;
}
</style>

<style scoped>
/* @dokos: cash flow category chips rendered inside the child table */
.transactions-table :deep(.cf-category-chip) {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	padding: 1px 8px;
	border-radius: var(--radius-full, 999px);
	background: var(--surface-gray-2, var(--bg-light-gray));
	color: var(--ink-gray-8, var(--text-color));
	font-size: var(--text-xs, 12px);
	text-decoration: none;
	white-space: nowrap;
}
.transactions-table :deep(.cf-category-chip:hover) {
	background: var(--surface-gray-3, var(--gray-200));
	text-decoration: none;
}
.transactions-table :deep(.cf-category-chip--empty) {
	background: var(--surface-amber-2, #fff4d9);
	color: var(--ink-amber-8, #6e4507);
}
.transactions-table :deep(.cf-category-chip__provenance) {
	color: var(--ink-gray-5, var(--text-muted));
	font-size: var(--text-tiny, 11px);
}
</style>
