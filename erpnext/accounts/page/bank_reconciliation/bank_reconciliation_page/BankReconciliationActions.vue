<template>
	<div class="actions-wrapper border rounded">
		<div class="flex flex-wrap justify-center align-center">
			<div class="amount-recap">
				<h4>{{ __("Bank Transactions") }}</h4>
				<p class="strong">{{ transactions_formatted_amount }}</p>
			</div>
			<div class="amount-recap">
				<h4>{{ __("Documents") }}</h4>
				<p class="strong">{{ documents_formatted_amount }}</p>
			</div>
		</div>
		<div class="flex flex-wrap justify-center align-center">
			<button
				type="submit"
				:class="
					is_reconciliation_disabled || btn_clicked ? 'btn btn-success disabled' : 'btn btn-success'
				"
				@click="reconcile_entries"
			>
				<span>{{
					btn_clicked ? __("In progress...") : __("Reconcile", null, "Bank Transaction")
				}}</span>
				<i v-show="!btn_clicked" class="uil uil-check"></i>
			</button>
		</div>
		<!-- @dokos: Reconcile from Payment Order -->
		<div class="flex flex-wrap justify-center align-center mt-3">
			<div class="w-100 text-center mb-2">
				<label class="text-muted small">
					{{ __("Or reconcile from Payment Order", null, "Bank Transaction") }}
				</label>
			</div>
			<div class="d-flex align-items-center gap-2">
				<div ref="po_field_ref" class="payment-order-link-field"></div>
				<button
					type="button"
					:class="
						!payment_order_name || !selected_transactions.length || po_btn_clicked
							? 'btn btn-default btn-sm disabled'
							: 'btn btn-default btn-sm'
					"
					@click="reconcile_from_payment_order"
				>
					{{ po_btn_clicked ? __("In progress...") : __("Reconcile", null, "Bank Transaction") }}
				</button>
			</div>
		</div>
	</div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from "vue";

const emit = defineEmits(["resetList"]);

const props = defineProps({
	selected_transactions: {
		type: Array,
		default: () => [],
	},
	selected_documents: {
		type: Array,
		default: () => [],
	},
});

const btn_clicked = ref(false);

// @dokos: Reconcile from Payment Order
const payment_order_name = ref("");
const po_btn_clicked = ref(false);
const po_field_ref = ref(null);
let po_control = null;

onMounted(() => {
	if (!po_field_ref.value) return;
	po_control = frappe.ui.form.make_control({
		df: {
			fieldtype: "Link",
			fieldname: "payment_order_input",
			options: "Payment Order",
			label: __("Payment Order", null, "Bank Transaction"),
			get_query: () => ({
				filters: {
					docstatus: 1,
					payment_order_type: ["in", ["Purchase Invoice", "Payment Entry"]],
				},
			}),
		},
		parent: po_field_ref.value,
		only_input: false,
	});
	po_control.refresh();
	po_control.$input.on("change awesomplete-selectcomplete", () => {
		payment_order_name.value = po_control.get_value();
	});
});

onUnmounted(() => {
	if (po_control?.$input) {
		po_control.$input.off("change awesomplete-selectcomplete");
	}
});

function get_transactions_amount() {
	return Math.abs(
		props.selected_transactions.reduce((p, v) => {
			return p + v.amount;
		}, 0)
	);
}

function get_documents_amount() {
	return Math.abs(
		props.selected_documents.reduce((p, v) => {
			return p + v.amount;
		}, 0)
	);
}

function get_currency() {
	return props.selected_transactions[0]?.currency;
}

const is_reconciliation_disabled = computed(() => {
	return get_transactions_amount() == 0 || get_documents_amount() == 0;
});

const is_pos = () => {
	return props.selected_documents.filter((f) => f.is_pos == 1 || f.is_paid == 1);
};

const transactions_formatted_amount = computed(() => {
	return format_currency(get_transactions_amount(), get_currency());
});

const documents_formatted_amount = computed(() => {
	return format_currency(get_documents_amount(), get_currency());
});

function reconcile_entries() {
	if (is_reconciliation_disabled.value || btn_clicked.value) {
		return;
	}

	if (
		(props.selected_transactions.length == 1 && props.selected_documents.length >= 1) ||
		(props.selected_transactions.length >= 1 && props.selected_documents.length == 1)
	) {
		if (
			["Sales Invoice", "Purchase Invoice", "Expense Claim"].includes(
				props.selected_documents[0]["doctype"]
			) &&
			!is_pos().length
		) {
			frappe.confirm(__("This action will create a new payment entry. Do you confirm ?"), () => {
				btn_clicked.value = true;
				call_reconciliation();
			});
		} else {
			btn_clicked.value = true;
			call_reconciliation();
		}
	} else {
		frappe.msgprint(
			__(
				"You can only reconcile one bank transaction with several documents or several bank transactions with one document."
			)
		);
		btn_clicked.value = false;
	}
}

// @dokos
function reconcile_from_payment_order() {
	if (!payment_order_name.value || !props.selected_transactions.length || po_btn_clicked.value) {
		return;
	}
	po_btn_clicked.value = true;
	frappe
		.xcall("erpnext.accounts.doctype.bank_transaction.bank_reconciliation.reconcile_from_payment_order", {
			bank_transaction_name: props.selected_transactions[0].name,
			payment_order_name: payment_order_name.value,
		})
		.then(() => {
			po_btn_clicked.value = false;
			payment_order_name.value = "";
			emit("resetList");
			frappe.show_alert({
				message: __("Reconciliation successful", null, "Bank Transaction"),
				indicator: "green",
			});
		})
		.catch(() => {
			po_btn_clicked.value = false;
		});
}

function call_reconciliation() {
	frappe
		.xcall("erpnext.accounts.page.bank_reconciliation.bank_reconciliation.reconcile", {
			bank_transactions: props.selected_transactions,
			documents: !is_pos().length ? props.selected_documents : is_pos(),
		})
		.then(() => {
			emit("resetList");
			btn_clicked.value = false;
			const message = __("{0} documents reconciled", [props.selected_documents.length]);
			frappe.show_alert({ message, indicator: "green" });
		})
		.catch((r) => {
			btn_clicked.value = false;
		});
}
</script>

<style lang="scss" scoped>
.amount-recap {
	margin: 20px;
	text-align: center;
	padding: 0 20px 0 20px;
}

.actions-wrapper {
	padding: 15px;
	width: 50%;
	margin: 0 auto;

	background-color: var(--fg-color);
	// position: sticky;
	// top: var(--navbar-height);
	// z-index: 99;
}
</style>
