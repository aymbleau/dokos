<script setup>
import { inject, watch, shallowRef, computed } from "vue";
import CatalogItemGroupTree from "./CatalogItemGroupTree.vue";

const props = defineProps({
	node: {
		type: Object,
		default: null,
	},
	depth: {
		type: Number,
		default: 0,
	},
});

const bus = inject("bus");
const tree = shallowRef(null);

function emitFilter(name) {
	const filters = [["Item", "item_group", "descendants of (inclusive)", name, false]];
	bus.emit("setFilters", filters);
}

async function getTree() {
	const groups = await frappe.db.get_list("Item Group", {
		fields: ["parent_item_group", "name"],
		limit: 9999,
	});
	const id_field = "name";
	const parent_field = "parent_item_group";
	const title_field = "name";
	const tmp_tree = {};
	const register_node = (id, values = null) => {
		let node = tmp_tree[id];
		if (!node) {
			node = tmp_tree[id] = { children: [] };
		}
		Object.assign(node, values);
		return node;
	};
	for (const grp of groups) {
		const parent_id = String(grp[parent_field] || "");
		const name = grp[id_field];
		const title = grp[title_field] || name;
		const parent = register_node(parent_id);
		parent.children.push(register_node(name, { name, title }));
	}
	return tmp_tree[""];
}

const sortedChildren = computed(() => {
	if (!tree.value?.children?.length) {
		return null;
	}
	const array = [...tree.value.children];
	array.sort((x, y) => {
		const x1 = +(x.children.length || 0);
		const y1 = +(y.children.length || 0);
		if (x1 != y1) {
			return y1 - x1;
		}
		return x.title?.localeCompare(y.title);
	});
	return array;
});

// @dokos: Espresso skeleton rows while the item group tree loads (was plain "Loading..." text)
const skeleton = () =>
	["80%", "60%", "70%"].map((width) => erpnext.dokos.ui.skeleton.html({ width, height: "14px" })).join("");

watch(
	() => props.node,
	async () => {
		if (props.node) {
			tree.value = props.node;
		} else {
			tree.value = (await getTree()) || false;
		}
	},
	{ immediate: true }
);
</script>

<template>
	<div v-if="tree == false"></div>
	<div v-else-if="!tree" class="catalog-tree__loading" aria-busy="true" v-html="skeleton()"></div>
	<details v-else-if="tree.name && sortedChildren?.length" class="catalog-tree" :open="depth < 2">
		<summary class="catalog-tree__summary">
			<button
				type="button"
				class="es-button catalog-tree__node"
				data-variant="ghost"
				data-size="xs"
				@click="emitFilter(tree.name)"
			>
				<span class="es-button__label">{{ tree.title || tree.name }}</span>
			</button>
		</summary>
		<div class="catalog-tree__children">
			<CatalogItemGroupTree
				:depth="depth + 1"
				:node="child"
				v-for="child in sortedChildren"
				:key="child.name"
			/>
		</div>
	</details>
	<div v-else-if="tree.name" class="catalog-tree__leaf">
		<button
			type="button"
			class="es-button catalog-tree__node"
			data-variant="ghost"
			data-size="xs"
			@click="emitFilter(tree.name)"
		>
			<span class="es-button__label">{{ tree.title || tree.name }}</span>
		</button>
	</div>
	<template v-else>
		<CatalogItemGroupTree
			:depth="depth + 1"
			:node="child"
			v-for="child in sortedChildren"
			:key="child.name"
		/>
	</template>
</template>

<style scoped>
/* @dokos: the tree's indent guide and ghost node buttons on tokens (was a multi-line inline
   style reading --border-color, and Bootstrap btn-xs btn-link p-0) */
.catalog-tree__summary {
	display: list-item;
	cursor: pointer;
	color: var(--dk-ink-meta);
}

.catalog-tree__children {
	padding-inline-start: calc(var(--dk-space) * 1.5);
	margin-inline-start: var(--dk-space);
	border-inline-start: 1px solid var(--dk-line);
}

.catalog-tree__node {
	max-width: 100%;
	justify-content: flex-start;
	color: var(--dk-ink);
	text-align: start;
}

.catalog-tree__node .es-button__label {
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.catalog-tree__loading {
	display: flex;
	flex-direction: column;
	gap: calc(var(--dk-space) * 2);
	padding: calc(var(--dk-space) * 2) 0;
}
</style>
