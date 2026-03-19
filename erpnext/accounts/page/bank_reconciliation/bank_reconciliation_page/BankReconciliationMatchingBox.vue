<template>
	<div v-show="props.transactions.length" class="matching-box">
		<div class="text-center">
			<div class="section-title">
				<h4>{{ __("Documents") }}</h4>
			</div>
			<div>
				<div class="btn-group" role="group" aria-label="Document Options">
					<button
						v-for="(dt, i) in Object.keys(matching_documents)"
						:key="i"
						type="button"
						class="btn btn-xs px-2 py-1"
						:class="document_type == dt ? 'btn-secondary-dark' : 'btn-default'"
						@click="change_doctype(dt)"
					>
						{{ __(dt) }}
					</button>
				</div>
			</div>
		</div>
		<div class="documents-table">
			<div class="table-toolbar">
				<ColumnPicker
					v-if="currentVisibleFields"
					:allColumns="ALL_COLUMNS"
					:visibleFields="currentVisibleFields"
					@update:visibleFields="onColumnsChanged"
				/>
			</div>
			<div ref="matchingbox"></div>
		</div>
		<div
			v-show="tableData.length || (props.transactions.length && !tableData.length)"
			class="text-center document-options"
		>
			<div class="btn-group" role="group" aria-label="Document Options">
				<button type="button" class="btn btn-default" @click="get_linked_docs(false)">
					{{ __("Show the full list") }}
				</button>
				<button type="button" class="btn btn-primary" @click="create_new_document">
					{{ __("Create a new {0}", [__(document_type)]) }}
				</button>
			</div>
		</div>
	</div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from "vue";
import { TabulatorFull as Tabulator } from "tabulator-tables";
import ColumnPicker from "./ColumnPicker.vue";
import { useColumnPreferences } from "./useColumnPreferences";

const props = defineProps({
	transactions: {
		type: Array,
		default: () => [],
	},
});

const matchingbox = ref(null);
const tabulator = ref(null);
const tableData = ref([]);

const document_type = ref("Payment Entry");

const {
	visibleFields,
	loadPreferences,
	setVisibleFields,
	setColumnWidth,
	setColumnOrder,
	buildColumns,
	withResizeGuard,
} = useColumnPreferences("MatchingBox");

const formatDate = (cell) => {
	const value = cell.getValue();
	return value ? frappe.datetime.str_to_user(value) : null;
};

const formatCurrency = (cell) => {
	const value = cell.getValue();
	if (!value) return null;
	const row = cell.getRow().getData();
	return format_currency(value, row.currency);
};

const ALL_COLUMNS = [
	{
		field: "date",
		title: __("Date"),
		visible: true,
		required: true,
		widthGrow: 2,
		formatter: formatDate,
	},
	{
		field: "party",
		title: __("Party"),
		visible: true,
		widthGrow: 3,
		headerFilter: "input",
		headerSort: false,
		headerFilterPlaceholder: __("Party"),
		titleFormatter: () => "",
	},
	{
		field: "reference_string",
		title: __("Reference"),
		visible: true,
		widthGrow: 3,
		headerFilter: "input",
		headerSort: false,
		headerFilterPlaceholder: __("Reference"),
		titleFormatter: () => "",
	},
	{
		field: "mode_of_payment",
		title: __("Mode of payment"),
		visible: true,
		widthGrow: 2,
		headerFilter: "input",
		headerSort: false,
		headerFilterPlaceholder: __("Mode of payment"),
		titleFormatter: () => "",
	},
	{
		field: "reference_date",
		title: __("Reference Date"),
		visible: true,
		widthGrow: 2,
		formatter: formatDate,
	},
	{
		field: "name",
		title: __("Document ID"),
		visible: false,
		widthGrow: 2,
	},
	{
		field: "amount",
		title: __("Amount"),
		visible: true,
		required: true,
		widthGrow: 2,
		headerFilter: "input",
		headerSort: false,
		headerFilterPlaceholder: __("Amount"),
		titleFormatter: () => "",
		formatter: formatCurrency,
	},
];

const FIXED_START_COLUMNS = [
	{
		formatter: "rowSelection",
		titleFormatter: "rowSelection",
		titleFormatterParams: { rowRange: "active" },
		hozAlign: "center",
		headerSort: false,
	},
];

const FIXED_END_COLUMNS = [
	{
		title: __("Link"),
		field: "link",
		headerSort: false,
		formatter(cell) {
			const value = cell.getValue();
			if (!value) return null;
			return `<a href="${value}" target="_blank"><i class='uil uil-external-link-alt'></i></a>`;
		},
	},
];

const currentVisibleFields = computed(() => {
	if (visibleFields.value) return visibleFields.value;
	return ALL_COLUMNS.filter((col) => col.visible !== false).map((col) => col.field);
});

function onColumnsChanged(fields) {
	setVisibleFields(fields);
	if (tabulator.value) {
		withResizeGuard(() => {
			tabulator.value.setColumns(
				buildColumns(ALL_COLUMNS, FIXED_START_COLUMNS, FIXED_END_COLUMNS)
			);
		});
	}
}

const matching_documents = {
	"Payment Entry": [],
	"Journal Entry": [],
	"Sales Invoice": [],
	"Purchase Invoice": [],
};
// Todo: extend this with a hook
if (Object.keys(frappe.boot.module_app).filter((f) => f == "hr").length) {
	Object.assign(matching_documents, { "Expense Claim": [] });
}

const emit = defineEmits(["documentsChange"]);
function onSelectedRowsChange() {
	var selectedData = tabulator.value.getSelectedData();
	emit("documentsChange", selectedData);
}

function change_doctype(dt) {
	document_type.value = dt;
	get_linked_docs(true);
}

function get_linked_docs(match) {
	frappe
		.xcall("erpnext.accounts.page.bank_reconciliation.bank_transaction_match.get_linked_payments", {
			bank_transactions: props.transactions,
			document_type: document_type.value,
			match: match,
		})
		.then((result) => {
			const mapped_result = result.map((document) => ({
				...document,
				date: document.posting_date,
				doctype: document_type.value,
				link: frappe.utils.get_form_link(document_type.value, document.name),
			}));

			Object.assign(matching_documents, { [document_type.value]: mapped_result });
			tableData.value = mapped_result;
		});
}

function create_new_document() {
	if (document_type.value == "Payment Entry") {
		frappe
			.xcall("erpnext.accounts.doctype.bank_transaction.bank_transaction.make_new_document", {
				document_type: document_type.value,
				transactions: props.transactions,
			})
			.then((r) => {
				const doclist = frappe.model.sync(r);
				frappe.set_route("Form", doclist[0].doctype, doclist[0].name);
			});
	} else {
		frappe.new_doc(document_type.value);
	}
}

onMounted(async () => {
	await loadPreferences();

	tabulator.value = new Tabulator(matchingbox.value, {
		data: tableData.value,
		columns: buildColumns(ALL_COLUMNS, FIXED_START_COLUMNS, FIXED_END_COLUMNS),
		selectable: true,
		resizableColumns: true,
		movableColumns: true,
		placeholder: function () {
			return !props.transactions.length
				? __("Select a bank transaction to find matching transactions")
				: __("No matching document found for your selection");
		},
		pagination: true,
		paginationSize: 20,
		paginationSizeSelector: [20, 50, 100, true],
		locale: true,
		layout: "fitColumns",
		langs: {
			default: {
				pagination: {
					page_size: __("Page Size"),
					page_title: __("Show Page"),
					first: __("First"),
					first_title: __("First Page"),
					last: __("Last"),
					last_title: __("Last Page"),
					prev: __("Prev"),
					prev_title: __("Prev Page"),
					next: __("Next"),
					next_title: __("Next Page"),
					all: __("All"),
					counter: {
						showing: __("Showing"),
						of: __("of"),
						rows: __("rows"),
						pages: __("pages"),
					},
				},
			},
		},
	});

	tabulator.value.on("rowSelectionChanged", function (data, rows, selected, deselected) {
		onSelectedRowsChange();
	});

	tabulator.value.on("columnResized", function (column) {
		const field = column.getField();
		if (field) {
			setColumnWidth(field, column.getWidth());
		}
	});

	tabulator.value.on("columnMoved", function () {
		setColumnOrder(ALL_COLUMNS, tabulator.value.getColumns());
	});
});

watch(
	() => props.transactions,
	() => {
		get_linked_docs(true);
	}
);

watch(tableData, (newData, oldData) => {
	tabulator.value.replaceData(newData);
});
</script>

<style lang="scss">
.matching-box {
	.section-title {
		border-bottom: 1px solid #d1d8dd;
		margin-bottom: 10px;
		text-transform: uppercase;
	}

	.table-toolbar {
		display: flex;
		justify-content: flex-end;
		margin-bottom: 0.25rem;
	}

	table.vgt-table {
		font-size: 1rem;
	}
}

.document-options {
	margin: 20px;
}

.no-data {
	margin: 25px;
	height: 150px;
}

.documents-table {
	margin-top: 15px;
}
</style>
