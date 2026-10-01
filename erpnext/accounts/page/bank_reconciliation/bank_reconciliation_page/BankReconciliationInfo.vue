<template>
	<!-- @dokos: one full-width stat row (dk-stat) — period balances, then the selection recap -->
	<div class="dk-stat-grid bank-reconciliation-info" v-html="stats_html"></div>
</template>

<script>
export default {
	name: "BankReconciliationInfo",
	props: {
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
		// @dokos: the bank account's currency, shared by every amount on the page
		currency: {
			type: String,
			default: null,
		},
		selected_transactions: {
			type: Array,
			default: () => [],
		},
		selected_documents: {
			type: Array,
			default: () => [],
		},
	},
	data() {
		return {
			transaction_initial_balance: 0,
			transaction_final_balance: 0,
			balance_currency: null,
		};
	},
	computed: {
		// @dokos: amounts are formatted here, in one currency format, rather than taken
		// pre-formatted from the server (which printed "0,00" next to the client's "€ 0,000")
		amount_currency() {
			return this.currency || this.balance_currency || this.selected_transactions[0]?.currency;
		},
		transactions_amount() {
			return Math.abs(this.selected_transactions.reduce((total, row) => total + flt(row.amount), 0));
		},
		documents_amount() {
			return Math.abs(this.selected_documents.reduce((total, row) => total + flt(row.amount), 0));
		},
		difference() {
			return this.transactions_amount - this.documents_amount;
		},
		is_balanced() {
			const precision =
				cint(frappe.boot.sysdefaults && frappe.boot.sysdefaults.currency_precision) || 2;
			return (
				this.transactions_amount > 0 &&
				this.documents_amount > 0 &&
				flt(this.difference, precision) === 0
			);
		},
		difference_tone() {
			if (!this.selected_transactions.length || !this.selected_documents.length) return null;
			return this.is_balanced ? "green" : "amber";
		},
		stats_html() {
			const money = (value) => erpnext.dokos.ui.format_money(value, this.amount_currency);
			return [
				{ label: __("Initial balance"), value: money(this.transaction_initial_balance) },
				{ label: __("Final balance"), value: money(this.transaction_final_balance) },
				{ label: __("Bank Transactions"), value: money(this.transactions_amount) },
				{ label: __("Documents"), value: money(this.documents_amount) },
				{
					label: this.is_balanced ? __("Balanced") : __("Difference"),
					value: money(Math.abs(this.difference)),
					tone: this.difference_tone,
				},
			]
				.map((stat) => erpnext.dokos.ui.stat.html(stat))
				.join("");
		},
	},
	mounted() {
		this.get_initial_balance();
		this.get_final_balance();
	},
	watch: {
		bank_account: function () {
			this.get_initial_balance();
			this.get_final_balance();
		},
		start_date: function () {
			this.get_initial_balance();
		},
		end_date: function () {
			this.get_final_balance();
		},
	},
	methods: {
		get_initial_balance: function () {
			if (this.bank_account && this.start_date) {
				frappe
					.xcall(
						"erpnext.accounts.page.bank_reconciliation.bank_transaction_match.get_initial_balance",
						{
							account: this.bank_account,
							start_date: this.start_date,
						}
					)
					.then((r) => {
						if (r) {
							this.transaction_initial_balance = flt(r.balance);
							this.balance_currency = r.currency || this.balance_currency;
						}
					});
			}
		},
		get_final_balance: function () {
			if (this.bank_account && this.end_date) {
				frappe
					.xcall(
						"erpnext.accounts.page.bank_reconciliation.bank_transaction_match.get_final_balance",
						{
							account: this.bank_account,
							end_date: this.end_date,
						}
					)
					.then((r) => {
						if (r) {
							this.transaction_final_balance = flt(r.balance);
							this.balance_currency = r.currency || this.balance_currency;
						}
					});
			}
		},
	},
};
</script>
