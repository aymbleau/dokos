<template>
	<div v-show="bank_account && start_date && end_date" class="bank-reconciliation-page">
		<BankReconciliationChart
			ref="reconciliationChart"
			:bank_account="bank_account"
			:start_date="start_date"
			:end_date="end_date"
		/>
		<BankReconciliationInfo
			:bank_account="bank_account"
			:start_date="start_date"
			:end_date="end_date"
			:currency="currency"
			:selected_transactions="selectedTransactions"
			:selected_documents="selectedDocuments"
		/>
		<div class="reconciliation-dashboard">
			<section class="dk-card reconciliation-dashboard__panel">
				<div class="dk-card__body">
					<BankReconciliationTransactionList
						ref="transactionsList"
						:bank_account="bank_account"
						:start_date="start_date"
						:end_date="end_date"
						:currency="currency"
						:selected_transactions="selectedTransactions"
						@transactionsChange="transactions_change"
					/>
				</div>
			</section>
			<section class="dk-card reconciliation-dashboard__panel">
				<div class="dk-card__body">
					<BankReconciliationMatchingBox
						:transactions="selectedTransactions"
						:currency="currency"
						@documentsChange="documents_change"
					/>
					<hr class="dk-divider" />
					<div v-if="selection_warning" v-html="selection_warning"></div>
					<BankReconciliationActions
						:selected_transactions="selectedTransactions"
						:selected_documents="selectedDocuments"
						@resetList="reset_list"
					/>
				</div>
			</section>
		</div>
	</div>
</template>

<script setup>
import { ref, computed } from "vue";

import BankReconciliationChart from "./BankReconciliationChart.vue";
import BankReconciliationTransactionList from "./BankReconciliationTransactionList.vue";
import BankReconciliationInfo from "./BankReconciliationInfo.vue";
import BankReconciliationMatchingBox from "./BankReconciliationMatchingBox.vue";
import BankReconciliationActions from "./BankReconciliationActions.vue";

const props = defineProps({
	bank_account: {
		type: String,
		default: null,
	},
	date_range: {
		type: Array,
		default: () => [],
	},
});

const bank_account = ref(props.bank_account);
const date_range = ref(props.date_range);
const transactionsList = ref(null);
const reconciliationChart = ref(null);
// @dokos: one currency for every amount on the page (the bank account's GL account currency)
const currency = ref(null);
const selectedTransactions = ref([]);
const selectedDocuments = ref([]);

const start_date = computed(() => {
	return date_range.value[0];
});

const end_date = computed(() => {
	return date_range.value[1];
});

// @dokos: the bank account's currency, so balances, selection totals and table amounts all
// share one format (the server-formatted balances and the client-formatted totals differed)
async function resolve_currency(name) {
	currency.value = null;
	if (!name) return;
	const bank = (await frappe.db.get_value("Bank Account", name, ["account", "company"]))?.message;
	let account_currency = null;
	if (bank?.account) {
		account_currency = (await frappe.db.get_value("Account", bank.account, "account_currency"))?.message
			?.account_currency;
	}
	if (bank_account.value === name) {
		currency.value = account_currency || erpnext.get_currency(bank?.company);
	}
}
resolve_currency(bank_account.value);

erpnext.bank_reconciliation.on("filter_change", (data) => {
	switch (data.name) {
		case "BANK_ACCOUNT":
			bank_account.value = data.value;
			resolve_currency(data.value);
			break;
		case "DATE_RANGE":
			date_range.value = data.value;
			break;
	}
});

erpnext.bank_reconciliation.on("refresh", () => {
	reset_list();
});

function transactions_change(selection) {
	selectedTransactions.value = selection;
}

function documents_change(selection) {
	selectedDocuments.value = selection;
}

// @dokos: a reconciliation matches one transaction to many documents or many transactions to one
// document. The old check read `.length` on the refs themselves (always undefined), so it never
// warned; it is now an inline banner that follows the selection instead of a modal per click.
const selection_warning = computed(() => {
	if (selectedTransactions.value.length > 1 && selectedDocuments.value.length > 1) {
		return erpnext.dokos.ui.alert.html({
			theme: "amber",
			title: __(
				"Please select only one bank transaction and multiple documents or multiple bank transactions and only one document."
			),
		});
	}
	return "";
});

function reset_list() {
	transactionsList.value.get_transaction_list();
	reconciliationChart.value.getChartData();
}
</script>

<style lang="scss" scoped>
/* @dokos: a page grid instead of floating blocks — stat row, then the two panels side by side */
.bank-reconciliation-page {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 4);
	padding: 0 calc(var(--dk-space) * 6) calc(var(--dk-space) * 12);

	@media (max-width: 768px) {
		padding: 0 calc(var(--dk-space) * 3) calc(var(--dk-space) * 8);
	}
}

.reconciliation-dashboard {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: calc(var(--dk-space) * 4);
	align-items: start;

	@media (min-width: 992px) {
		grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
	}

	// the cards sit in a grid: the stacked-card margin of .dk-card + .dk-card does not apply
	.reconciliation-dashboard__panel + .reconciliation-dashboard__panel {
		margin-top: 0;
	}
}
</style>

<style lang="scss">
/* @dokos: shared by the two panels (child components), so not scoped — every rule is prefixed
   with the page root and cannot leak into the rest of the desk */
.bank-reconciliation-page {
	.rec-panel-head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: calc(var(--dk-space) * 3);
	}

	.rec-panel-head__titles {
		display: flex;
		flex-direction: column;
		gap: calc(var(--dk-space) * 0.5);
		min-width: 0;
	}

	.rec-panel-head__title,
	.rec-panel-head__subtitle {
		margin: 0;
	}

	.rec-panel-actions {
		display: flex;
		flex-wrap: wrap;
		justify-content: flex-end;
		gap: calc(var(--dk-space) * 2);
	}
}
</style>

<style lang="scss">
/* @dokos: auto-reconciliation proposals dialog (auto_reconciliation_proposals.js), opened from
   this page only; prefixed so it cannot leak */
.rec-proposals {
	overflow: hidden;

	&[data-unchecked] .rec-proposals__table {
		opacity: 0.55;
	}

	.rec-proposals__head {
		flex-wrap: nowrap;
		padding: calc(var(--dk-space) * 2.5) calc(var(--dk-space) * 3);
		background: var(--dk-surface-muted);
		border-bottom: 1px solid var(--dk-line);
	}

	.rec-proposals__label {
		flex: 1;
		min-width: 0;
		margin: 0;
		font-weight: var(--dk-weight-regular);
		cursor: pointer;
	}

	.rec-proposals__title,
	.rec-proposals__strong {
		font-weight: var(--dk-weight-semibold);
		color: var(--dk-ink-title);
	}

	.rec-proposals__party {
		font-weight: var(--dk-weight-medium);
	}

	.rec-proposals__check {
		width: 32px;
	}

	.rec-proposals__foot {
		padding: calc(var(--dk-space) * 2) calc(var(--dk-space) * 3);
		border-top: 1px solid var(--dk-line);
	}

	.rec-proposals__footer {
		justify-content: flex-end;
	}
}
</style>
