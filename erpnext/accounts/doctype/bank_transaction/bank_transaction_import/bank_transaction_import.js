import { createApp } from "vue";
import BankTransactionImporter from "./BankTransactionImporter.vue";
frappe.provide("erpnext.bank_transaction");

erpnext.accounts.bankTransactionUpload = class bankTransactionUpload {
	constructor(upload_type) {
		this.data = [];
		this.upload_type = upload_type;
		this.includes_credit_cards = true;
		erpnext.bank_transaction = {};

		frappe.utils.make_event_emitter(erpnext.bank_transaction);
		this.make();
	}

	make() {
		this.dialog = new frappe.ui.Dialog({
			size: "extra-large",
			title:
				this.upload_type == "plaid"
					? __("Synchronize an account")
					: __("Upload New Bank Transactions"),
			fields: [
				{
					fieldname: "transactions",
					label: __("New Transactions"),
					fieldtype: "HTML",
				},
				{
					fieldname: "credit_card",
					fieldtype: "HTML",
				},
			],
		});
		this.dialog.show();
		this.show_uploader();

		// @dokos: a façade button that toggles its own label/icon (was a Bootstrap btn-secondary
		// with hand-assembled icon markup)
		erpnext.bank_transaction.on("add_credit_card", (transactions) => {
			const make_button = () =>
				erpnext.dokos.ui.button({
					label: this.includes_credit_cards
						? __("{0} credit card transactions included in import", [transactions])
						: __("{0} credit card transactions excluded from import", [transactions]),
					icon: this.includes_credit_cards ? "solid-success" : "solid-warning",
					attrs: { "aria-pressed": this.includes_credit_cards ? "true" : "false" },
					onclick: () => {
						this.includes_credit_cards = !this.includes_credit_cards;
						$credit_card_btn.empty().append(make_button());
					},
				});

			const $credit_card_btn = $(`<div class="mt-2 text-center"></div>`).append(make_button());

			this.dialog.fields_dict.credit_card.$wrapper.html($credit_card_btn);
		});

		erpnext.bank_transaction.on("add_primary_action", () => {
			this.dialog.set_primary_action(__("Submit"), () => {
				erpnext.bank_transaction.trigger("add_bank_entries", this.includes_credit_cards);
				this.dialog.disable_primary_action();
			});
		});

		erpnext.bank_transaction.on("add_plaid_action", () => {
			this.dialog.set_primary_action(__("Synchronize"), () => {
				erpnext.bank_transaction.trigger("synchronize_via_plaid");
				this.dialog.disable_primary_action();
			});
		});

		erpnext.bank_transaction.on("close_dialog", () => {
			this.dialog.hide();
		});
	}

	show_uploader() {
		this.wrapper = this.dialog.fields_dict.transactions.$wrapper[0];

		frappe
			.xcall("erpnext.accounts.doctype.bank_transaction.bank_transaction_upload.get_bank_accounts_list")
			.then((r) => {
				const app = createApp(BankTransactionImporter, {
					upload_type: this.upload_type,
					bank_accounts: r,
				});
				window.SetVueGlobals(app);
				app.mount(this.wrapper);
			});
	}
};
