<script setup>
import { inject, ref, computed } from "vue";
import { fetchItemDetails } from "./common";

const frm = inject("frm");
const item = inject("item");

const details = ref(null);

fetchItemDetails(item.name, frm, (info) => {
	details.value = info;
});

// @dokos: Espresso skeleton while the price/stock line loads (was plain "Loading" text)
const skeleton = () => erpnext.dokos.ui.skeleton.html({ width: "60%", height: "14px" });

// @dokos: stock as a status pill. get_item_details only returns `actual_qty` for stock items
// (update_bin_details), so its presence tells a stock item from a service; the data carries no
// reorder level, so there is no "low stock" tone — in stock is green, out of stock red.
const stockPill = computed(() => {
	const info = details.value;
	if (!info || info.actual_qty == null) return "";
	const qty = flt(info.actual_qty);
	if (qty <= 0) {
		return erpnext.dokos.ui.pill.html({ label: __("Out of Stock"), theme: "red" });
	}
	return erpnext.dokos.ui.pill.html({
		label: `${format_number(qty, null, Number.isInteger(qty) ? 0 : undefined)} ${__(
			info.stock_uom || ""
		)}`.trim(),
		title: __("In Stock"),
		theme: "green",
	});
});
</script>

<template>
	<div class="catalog-item-contents" :aria-busy="details ? 'false' : 'true'">
		<template v-if="details">
			<div
				class="dk-num"
				v-html="frappe.format(details.price_list_rate, { fieldtype: 'Currency' }, frm.doc)"
			/>
			<span v-if="stockPill" v-html="stockPill" />
		</template>
		<div v-else class="catalog-item-contents__loading" v-html="skeleton()" />
	</div>
</template>

<style scoped>
/* @dokos: layout on tokens instead of Bootstrap utilities and an inline gap */
.catalog-item-contents {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: calc(var(--dk-space) * 2);
	padding: 0 calc(var(--dk-space) * 2);
	min-height: 20px;
}

.catalog-item-contents__loading {
	flex: 1;
}
</style>
