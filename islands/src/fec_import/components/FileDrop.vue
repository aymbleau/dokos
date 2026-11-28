<script setup>
import { ref, useId } from "vue";
import { Button } from "frappe-ui";

// The FEC file, dropped or chosen. It is uploaded as soon as it is picked.

// `upload(file)` stores the file and resolves when the form has it.
const props = defineProps({
	upload: { type: Function, required: true },
});

const __ = window.__;
const EXTENSIONS = [".txt", ".csv"];
const HINT = __(
	"A .txt or .csv file named <SIREN>FEC<closing date>, for example 812345678FEC20231231.txt. The company and the period are read from its name."
);
const label_id = useId();
const input = ref(null);
const dragging = ref(false);
const uploading = ref(false);
const error = ref("");

const browse = () => !uploading.value && input.value?.click();

function on_pick(event) {
	upload(event.target.files?.[0]);
	event.target.value = "";
}

function on_drop(event) {
	dragging.value = false;
	upload(event.dataTransfer?.files?.[0]);
}

async function upload(file) {
	if (!file || uploading.value) return;
	error.value = "";
	if (!EXTENSIONS.some((extension) => file.name.toLowerCase().endsWith(extension))) {
		error.value = __("Choose a .txt or .csv file.");
		return;
	}
	uploading.value = true;
	try {
		await props.upload(file);
	} catch {
		error.value = __("The file could not be uploaded.");
	} finally {
		uploading.value = false;
	}
}
</script>

<template>
	<div class="flex flex-col gap-1.5">
		<div
			class="flex flex-col items-center gap-3 rounded-6 border border-dashed px-6 py-10 text-center transition-colors motion-reduce:transition-none"
			:class="[
				dragging ? 'border-outline-gray-4 bg-surface-gray-2' : 'bg-surface-gray-1',
				error ? 'border-outline-red-3' : 'border-outline-gray-3',
			]"
			role="group"
			:aria-labelledby="label_id"
			@dragover.prevent="dragging = true"
			@dragleave="dragging = false"
			@drop.prevent="on_drop"
		>
			<input
				ref="input"
				type="file"
				class="hidden"
				:accept="EXTENSIONS.join(',')"
				:aria-label="__('FEC file')"
				@change="on_pick"
			/>
			<span
				class="flex size-10 items-center justify-center rounded-full bg-surface-base text-ink-gray-6 shadow-sm"
				aria-hidden="true"
			>
				<span class="lucide-file-up size-5" />
			</span>
			<div class="flex flex-col gap-1">
				<span :id="label_id" class="text-base-medium text-ink-gray-9">
					{{ __("Drop your FEC file here") }}
				</span>
				<span class="text-p-sm text-ink-gray-6">
					{{ HINT }}
				</span>
			</div>
			<Button
				variant="solid"
				icon-left="lucide-upload"
				:label="uploading ? __('Uploading…') : __('Choose a file')"
				:loading="uploading"
				@click="browse"
			/>
		</div>
		<p v-if="error" role="alert" class="text-p-sm text-ink-red-5">{{ error }}</p>
	</div>
</template>
