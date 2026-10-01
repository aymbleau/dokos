<template>
	<div class="bti">
		<div class="bti-accounts" v-if="props.bank_accounts.length > 1">
			<bank-account-preview
				v-for="(account, i) in props.bank_accounts"
				:key="i"
				:account="account"
				:selectedAccount="selectedBankAccount"
				@accountSelected="accountSelection"
			/>
		</div>
		<div class="bti-empty" v-if="!props.bank_accounts.length" ref="noAccountState"></div>
		<div
			class="dk-card bti-upload"
			v-show="
				!showData &&
				(selectedBankAccount || props.bank_accounts.length == 1) &&
				props.upload_type != 'plaid'
			"
		>
			<div class="dk-card__body">
				<div ref="uploadHint"></div>
				<file-uploader :on_success="onSuccess" :allow_multiple="false" :method="method" />
			</div>
		</div>
		<div v-show="showData" class="transactions-table">
			<div class="dk-table-wrap bti-preview__scroll">
				<table class="dk-table bti-preview__table">
					<thead>
						<tr>
							<th v-for="col in previewColumns" :key="col">{{ col }}</th>
						</tr>
					</thead>
					<tbody>
						<tr v-for="(row, i) in tableData" :key="i">
							<td v-for="col in previewColumns" :key="col">{{ row[col] }}</td>
						</tr>
					</tbody>
				</table>
			</div>
		</div>
		<div v-show="submitted" class="info-section" :aria-busy="show_spinner ? 'true' : 'false'">
			<div v-if="show_spinner" class="bti-skeleton" v-html="skeletonRows()"></div>
			<p class="dk-muted" v-html="text_msg"></p>
		</div>
	</div>
</template>

<script setup>
import FileUploader from "../../../../../../frappe/frappe/public/js/frappe/file_uploader/FileUploader.vue";
import BankAccountPreview from "./BankAccountPreview.vue";

import { ref, computed, onMounted } from "vue";

const props = defineProps({
	upload_type: {
		type: String,
		default: "csv",
	},
	bank_accounts: {
		type: Array,
		default: () => [],
	},
});

const tableData = ref([]);

// Derive preview headers from the parsed rows, as the previous auto-columns did.
const previewColumns = computed(() => (tableData.value.length ? Object.keys(tableData.value[0]) : []));

let columns = [];
const method =
	props.upload_type === "ofx"
		? "erpnext.accounts.doctype.bank_transaction.bank_transaction_upload.upload_ofx_bank_statement"
		: "erpnext.accounts.doctype.bank_transaction.bank_transaction_upload.upload_csv_bank_statement";
const showData = ref(false);
const selectedBankAccount = ref(null);
const submitted = ref(false);
const show_spinner = ref(true);
// @dokos: refs, so the template follows them — the template read `show_spinner.value` (the ref is
// already unwrapped there, so that was `true.value`: the spinner never showed) and `text_msg` was a
// plain `let` whose reassignment only appeared by accident of an unrelated re-render
const text_msg = ref(__("Bank transactions creation in progress. Please wait..."));
const noAccountState = ref(null);
const uploadHint = ref(null);

// @dokos: Espresso skeleton rows while the bank transactions are created (was a FontAwesome spinner)
function skeletonRows() {
	return ["100%", "85%", "70%"]
		.map((width) => erpnext.dokos.ui.skeleton.html({ width, height: "16px" }))
		.join("");
}

// @dokos: empty states through the façade — what to upload (the formats each endpoint really
// parses: upload_ofx_bank_statement → OFX, upload_csv_bank_statement → CSV/XLS/XLSX), and the
// no-account case
onMounted(() => {
	const ui = erpnext.dokos.ui;
	if (noAccountState.value) {
		ui.empty_state({
			icon: "landmark",
			title: __("No company bank account"),
			description: __(
				"Please add at least one company bank account. 'Is company account' must be checked."
			),
		}).appendTo(noAccountState.value);
	}
	if (uploadHint.value) {
		const is_ofx = props.upload_type === "ofx";
		ui.empty_state({
			icon: "upload",
			title: is_ofx ? __("Upload an ofx statement") : __("Upload a csv/xlsx statement"),
			description: is_ofx
				? __("An OFX file exported from your bank.")
				: __("A CSV, XLS or XLSX file exported from your bank, read with the bank's header mapping."),
			css_class: "bti-upload__hint",
		}).appendTo(uploadHint.value);
	}
});

function onSuccess(attachment, r) {
	if (!r.exc && r.message) {
		columns = r.message.columns;
		tableData.value = r.message.data;
		showData.value = true;

		const credit_card_entries = tableData.value.filter((f) => f.statement == "Credit Card");
		if (credit_card_entries) {
			erpnext.bank_transaction.trigger("add_credit_card", credit_card_entries.length);
		}
		erpnext.bank_transaction.trigger("add_primary_action");
	}
}

function addBankEntries(include_credit_cards) {
	if (!submitted.value) {
		frappe
			.xcall("erpnext.accounts.doctype.bank_transaction.bank_transaction_upload.create_bank_entries", {
				columns: columns,
				data: include_credit_cards
					? tableData.value
					: tableData.value.filter((f) => f.statement != "Credit Card"),
				bank_account: selectedBankAccount.value || props.bank_accounts[0].name,
				upload_type: props.upload_type,
			})
			.then((result) => {
				if (result.status == "Missing header map") {
					show_spinner.value = false;
					const bank_account = props.bank_accounts.filter(
						(f) => f.name == (selectedBankAccount.value || props.bank_accounts[0].name)
					);
					text_msg.value = __(
						"Please setup a <a href='{0}'>header mapping for this bank</a> before uploading a csv/xlsx file.",
						[frappe.utils.escape_html("/app/bank/" + bank_account[0].bank)]
					);
				} else {
					if (result.success !== 0) {
						frappe.show_alert({
							message: __("All bank transactions have been created"),
							indicator: "green",
						});
					}
					if (result.errors !== 0) {
						frappe.show_alert({
							message: __("Please check the error log for details about the import errors"),
							indicator: "red",
						});
					}
					if (result.duplicates !== 0) {
						const message = __("{0} entries are duplicates and have not been created", [
							result.duplicates,
						]);
						frappe.show_alert({ message, indicator: "orange" });
					}
					erpnext.bank_transaction.trigger("close_dialog");
					erpnext.bank_reconciliation.trigger("refresh");
				}
			});
	}
}

function accountSelection(account) {
	selectedBankAccount.value = account;

	if (props.upload_type == "plaid") {
		erpnext.bank_transaction.trigger("add_plaid_action");
	}
}

function syncPlaidTransactions() {
	const bank_account = props.bank_accounts.filter(
		(f) => f.name == (selectedBankAccount.value || props.bank_accounts[0].name)
	);
	frappe
		.xcall("erpnext.erpnext_integrations.doctype.plaid_settings.plaid_settings.sync_transactions", {
			bank: bank_account[0].bank,
			bank_account: bank_account[0].name,
		})
		.then((result) => {
			if (!result || result.exc) {
				show_spinner.value = false;
				text_msg.value = __(
					`Please <a href="/app/plaid-settings">link your bank account with Plaid first</a>`
				);
			} else {
				const msg1 = __("Bank account '{0}' has been synchronized", [bank_account[0].account_name]);
				const msg2 = __("{0} bank transaction(s) created", [result.length]);
				frappe.show_alert({ message: msg1, indicator: "green" });
				frappe.show_alert({ message: msg2, indicator: "green" });
				erpnext.bank_transaction.trigger("close_dialog");
				erpnext.bank_reconciliation.trigger("refresh");
			}
		});
}

erpnext.bank_transaction.on("add_bank_entries", (include_credit_cards) => {
	addBankEntries(include_credit_cards);
	submitted.value = true;
});

erpnext.bank_transaction.on("synchronize_via_plaid", () => {
	syncPlaidTransactions();
	submitted.value = true;
});
</script>

<style lang="scss" scoped>
/* @dokos: scoped, on the Espresso layer (was global, with legacy vars, px font sizes and a hex link colour) */
.bti {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 4);
}

.bti-accounts {
	display: grid;
	grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
	gap: calc(var(--dk-space) * 3);
}

.bti-upload :deep(.bti-upload__hint) {
	min-height: 0;
}

.bti-preview__scroll {
	max-height: 420px;
	overflow: auto;

	th {
		position: sticky;
		top: 0;
		z-index: 1;
	}

	td {
		white-space: nowrap;
	}
}

.info-section {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 3);
	min-height: 200px;
	padding: calc(var(--dk-space) * 4) 0;
}

.bti-skeleton {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 2);
}
</style>
