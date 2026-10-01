<template>
	<button
		type="button"
		class="account-preview dk-card"
		:class="{ 'dk-card--selected': isSelected }"
		:aria-pressed="isSelected ? 'true' : 'false'"
		@click="selectAccount(account.name)"
	>
		<span class="account-preview__logo">
			<img v-if="account.logo" :src="account.logo" :alt="account.name" />
			<span v-else class="account-preview__well" v-html="bankIcon"></span>
		</span>
		<span class="account-info">
			<span class="account-info__name">{{ account.account_name }}</span>
			<span class="account-info__bank">{{ account.bank }}</span>
			<span class="dk-muted">{{ account.company }}</span>
		</span>
	</button>
</template>

<script setup>
import { computed } from "vue";

const props = defineProps({
	account: {
		type: Object,
		default: {},
	},
	selectedAccount: {
		type: String,
		default: null,
	},
});

const emit = defineEmits(["accountSelected"]);

// @dokos: the selected card is the shared dk-card--selected ring (follows --primary, so it
// adapts to dark mode — was #024a70 and a literal Tailwind shadow); the card is a real button
const isSelected = computed(() => props.selectedAccount == props.account.name);

// @dokos: an icon well instead of a 4rem Unicons glyph when the bank has no logo
const bankIcon = frappe.utils.icon("landmark", "md");

function selectAccount(account) {
	emit("accountSelected", account);
}
</script>

<style lang="scss" scoped>
/* @dokos: Espresso tokens, no hex / literal shadows */
.account-preview {
	display: flex;
	flex-direction: column;
	align-items: center;
	gap: calc(var(--dk-space) * 2);
	width: 100%;
	padding: calc(var(--dk-space) * 3);
	color: var(--dk-ink);
	text-align: center;
	cursor: pointer;

	&:hover {
		background: var(--dk-surface-muted);
	}

	&:focus-visible {
		outline: 2px solid var(--primary);
		outline-offset: 2px;
	}

	& + & {
		margin-top: 0;
	}
}

.account-preview__logo {
	display: flex;
	align-items: center;
	justify-content: center;
	height: 64px;

	img {
		max-height: 64px;
		max-width: 100%;
		object-fit: contain;
	}
}

.account-preview__well {
	display: flex;
	align-items: center;
	justify-content: center;
	width: 44px;
	height: 44px;
	border-radius: var(--dk-radius-full);
	background: var(--surface-gray-2);
	color: var(--dk-ink-meta);
}

.account-info {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 0.5);
	min-width: 0;
	font-size: var(--text-sm);
}

.account-info__name {
	color: var(--dk-ink-title);
	font-weight: var(--dk-weight-semibold);
}
</style>
