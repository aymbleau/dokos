<template>
	<div class="matching-box">
		<div class="rec-panel-head">
			<div class="rec-panel-head__titles">
				<h4 class="dk-sh__title rec-panel-head__title">{{ __("Documents") }}</h4>
				<p class="dk-sh__meta rec-panel-head__subtitle">
					{{ __("Pick the documents that match the selected transaction") }}
				</p>
			</div>
			<div
				v-show="props.transactions.length"
				ref="doctype_tabs_ref"
				class="rec-panel-head__filter"
			></div>
		</div>

		<!-- @dokos: an explicit empty state instead of a panel that vanishes until a line is picked -->
		<div v-if="!props.transactions.length" v-html="empty_html"></div>

		<!-- v-show, not v-if: the table must stay mounted so clearing the transactions still
			 clears (and emits) the document selection -->
		<div v-show="props.transactions.length" class="matching-box">
			<ReconciliationTable
				:rows="tableData"
				:columns="columns"
				selectable
				:search-fields="['party', 'party_name', 'reference_string', 'mode_of_payment', 'amount']"
				:search-placeholder="__('Search party, reference or amount')"
				:placeholder="__('No matching document found for your selection')"
				@update:selection="onSelectionChange"
			/>

			<div class="rec-panel-actions">
				<button type="button" class="es-button" @click="get_linked_docs(false)">
					<span class="es-button__label">{{ __("Show the full list") }}</span>
				</button>
				<button type="button" class="es-button" data-variant="outline" @click="create_new_document">
					<span class="es-button__label">{{ __("Create a new {0}", [__(document_type)]) }}</span>
				</button>
			</div>
		</div>
	</div>
</template>

<script setup>
import { ref, watch, onMounted } from "vue";
import ReconciliationTable from "./ReconciliationTable.vue";

const props = defineProps({
	transactions: {
		type: Array,
		default: () => [],
	},
	// @dokos: the bank account's currency, the fallback when a document row carries none
	currency: {
		type: String,
		default: null,
	},
});

const tableData = ref([]);
const document_type = ref("Payment Entry");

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

const doctype_tabs_ref = ref(null);
let doctype_tabs = null;
const empty_html = erpnext.dokos.ui.empty_state({
	icon: "mouse-pointer-click",
	title: __("Select one or more lines to reconcile"),
})[0].outerHTML;

const columns = [
	{ field: "date", label: __("Date"), format: formatDate, sortable: true },
	{ field: "party", label: __("Party"), primary: true },
	{ field: "party_name", label: __("Party Name"), hidden: true },
	{ field: "reference_string", label: __("Reference") },
	{ field: "mode_of_payment", label: __("Mode of payment") },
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
function onSelectionChange(selection) {
	emit("documentsChange", selection);
}

function change_doctype(dt) {
	document_type.value = dt;
	get_linked_docs(true);
}

// @dokos: the document type switch is the framework segmented control (es-tab-buttons)
onMounted(() => {
	doctype_tabs = erpnext.dokos.ui.tab_buttons({
		label: __("Document type"),
		options: Object.keys(matching_documents).map((dt) => ({ label: __(dt), value: dt })),
		value: document_type.value,
		on_change: (value) => change_doctype(value),
	});
	$(doctype_tabs_ref.value).append(doctype_tabs);
});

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

watch(
	() => props.transactions,
	() => {
		get_linked_docs(true);
	}
);
</script>

<style lang="scss" scoped>
/* @dokos: scoped — these rules used to leak into the whole desk */
.matching-box {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 3);
}
</style>
