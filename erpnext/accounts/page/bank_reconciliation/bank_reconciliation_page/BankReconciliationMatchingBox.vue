<template>
	<div v-show="props.transactions.length" class="matching-box">
		<div class="rec-panel-head">
			<div class="rec-panel-head__titles">
				<h4 class="rec-panel-head__title">{{ __("Documents") }}</h4>
				<p class="rec-panel-head__subtitle">
					{{ __("Pick the documents that match the selected transaction") }}
				</p>
			</div>
			<div class="rec-segmented" role="group" :aria-label="__('Document type')">
				<button
					v-for="(dt, i) in Object.keys(matching_documents)"
					:key="i"
					type="button"
					class="rec-segmented__btn"
					:class="{ 'rec-segmented__btn--active': document_type == dt }"
					@click="change_doctype(dt)"
				>
					{{ __(dt) }}
				</button>
			</div>
		</div>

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
			<button type="button" class="btn btn-default btn-sm" @click="get_linked_docs(false)">
				{{ __("Show the full list") }}
			</button>
			<button type="button" class="btn btn-primary btn-sm" @click="create_new_document">
				{{ __("Create a new {0}", [__(document_type)]) }}
			</button>
		</div>
	</div>
</template>

<script setup>
import { ref, watch } from "vue";
import ReconciliationTable from "./ReconciliationTable.vue";

const props = defineProps({
	transactions: {
		type: Array,
		default: () => [],
	},
});

const tableData = ref([]);
const document_type = ref("Payment Entry");

const formatDate = (value) => (value ? frappe.datetime.str_to_user(value) : "");
const formatAmount = (value, row) => (value ? format_currency(value, row.currency) : "");
const formatLink = (value) =>
	value ? `<a href="${value}" target="_blank"><i class='uil uil-external-link-alt'></i></a>` : "";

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

<style lang="scss">
.matching-box {
	margin-top: 1rem;
}

.documents-table {
	margin-top: 15px;
}
</style>
