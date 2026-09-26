<template>
	<Dialog :open="open" :title="title" size="4xl" @update:open="(value) => emit('update:open', value)">
		<template #default>
			<div v-if="current" ref="content" tabindex="-1" class="flex flex-col gap-3 outline-none">
				<div v-if="stack.length > 1">
					<!-- the list row that opened this document is gone: focus lands here instead -->
					<Button
						ref="backButton"
						variant="ghost"
						size="sm"
						icon-left="lucide-arrow-left"
						@click="back"
					>
						{{ __("Back to {0}", [titleOf(stack[stack.length - 2])]) }}
					</Button>
				</div>
				<ListPreview
					v-if="current.kind === 'list'"
					:key="key(current)"
					:doctype="current.doctype"
					:filters="current.filters"
					:desk-base="deskBase"
					@open="(name) => push(doc((current as ListTarget).doctype, name))"
				/>
				<DocumentPreview
					v-else-if="current.kind === 'doc' || current.kind === 'single'"
					:key="key(current)"
					:doctype="current.doctype"
					:name="current.kind === 'doc' ? current.name : current.doctype"
					@loaded="(value) => (titles[key(current!)] = value)"
				/>
			</div>
		</template>
		<template #actions>
			<div class="flex w-full justify-end">
				<Button v-if="current" variant="subtle" @click="openFullPage">{{
					current.kind === "list" ? __("Open full list") : __("Open full form")
				}}</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from "vue";
import { Button, Dialog } from "frappe-ui";
import DocumentPreview from "./DocumentPreview.vue";
import ListPreview from "./ListPreview.vue";
import { __ } from "../translation";
import { doc, targetRoute, type LinkTarget } from "../lib/links";

type ListTarget = Extract<LinkTarget, { kind: "list" }>;

/**
 * Documents and lists opened from the page, in one dialog: a list row opens its
 * document in place with a way back, instead of a second modal stacked on the first
 * (reka's modals lock <body> and release it one at a time).
 */
const props = defineProps<{ open: boolean; target: LinkTarget | null; deskBase: string }>();
const emit = defineEmits<{
	(e: "update:open", value: boolean): void;
	(e: "navigate", route: string): void;
}>();

const stack = ref<LinkTarget[]>([]);
const titles = reactive<Record<string, string>>({});
const backButton = ref<{ $el: HTMLElement } | null>(null);
const content = ref<HTMLElement | null>(null);
const current = computed(() => stack.value[stack.value.length - 1] || null);

watch(
	() => [props.open, props.target] as const,
	([open, target]) => {
		if (open && target) stack.value = [target];
	},
	{ immediate: true }
);

function key(target: LinkTarget) {
	return JSON.stringify(target);
}

function titleOf(target: LinkTarget): string {
	const loaded = titles[key(target)];
	if (loaded) return loaded;
	if (target.kind === "doc") return target.name;
	if (target.kind === "route") return target.route;
	return __(target.doctype);
}

const title = computed(() => {
	if (!current.value) return "";
	if (current.value.kind === "doc") return `${__(current.value.doctype)} · ${titleOf(current.value)}`;
	return titleOf(current.value);
});

// the element that had focus is replaced along with the content: keep focus in the dialog
async function refocus() {
	await nextTick();
	(backButton.value?.$el || content.value)?.focus();
}

function push(target: LinkTarget) {
	stack.value = [...stack.value, target];
	refocus();
}

function back() {
	stack.value = stack.value.slice(0, -1);
	refocus();
}

function openFullPage() {
	if (current.value) emit("navigate", targetRoute(current.value));
}
</script>
