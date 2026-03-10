import { ref, computed } from "vue";

const SETTINGS_KEY = "Bank Reconciliation";
let settingsLoaded = false;

export function useColumnPreferences(tableKey) {
	const visibleFields = ref(null); // null = not yet loaded, use defaults
	const columnWidths = ref({});

	let saveTimeout = null;

	async function loadPreferences() {
		if (settingsLoaded) {
			applyFromCache();
			return;
		}

		try {
			const settings = await frappe.model.user_settings.get(SETTINGS_KEY);
			frappe.model.user_settings[SETTINGS_KEY] = settings;
			settingsLoaded = true;
			applyFromCache();
		} catch {
			// No saved settings — use defaults
		}
	}

	function applyFromCache() {
		const saved = frappe.get_user_settings(SETTINGS_KEY, tableKey);
		if (saved.columns?.length) {
			visibleFields.value = saved.columns;
		}
		if (saved.widths) {
			columnWidths.value = { ...saved.widths };
		}
	}

	function savePreferences() {
		clearTimeout(saveTimeout);
		saveTimeout = setTimeout(() => {
			const value = {
				columns: visibleFields.value,
				widths: columnWidths.value,
			};
			frappe.model.user_settings.save(SETTINGS_KEY, tableKey, value);
		}, 500);
	}

	function setVisibleFields(fields) {
		visibleFields.value = fields;
		savePreferences();
	}

	function setColumnWidth(field, width) {
		columnWidths.value[field] = width;
		savePreferences();
	}

	function buildColumns(allColumns, fixedStart = [], fixedEnd = []) {
		const fields = visibleFields.value;
		const widths = columnWidths.value;

		const visible = fields
			? allColumns.filter((col) => fields.includes(col.field))
			: allColumns.filter((col) => col.visible !== false);

		// Sort by user's saved order if available
		if (fields) {
			visible.sort((a, b) => fields.indexOf(a.field) - fields.indexOf(b.field));
		}

		// Apply saved widths
		const withWidths = visible.map((col) => {
			if (widths[col.field]) {
				const { widthGrow, ...rest } = col;
				return { ...rest, width: widths[col.field] };
			}
			return { ...col };
		});

		return [...fixedStart, ...withWidths, ...fixedEnd];
	}

	return {
		visibleFields,
		columnWidths,
		loadPreferences,
		setVisibleFields,
		setColumnWidth,
		buildColumns,
	};
}
