import { ref, computed } from "vue";

const SETTINGS_KEY = "Bank Reconciliation";
let settingsLoaded = false;

export function useColumnPreferences(tableKey) {
	const visibleFields = ref(null); // null = not yet loaded, use defaults
	const columnWidths = ref({});

	let saveTimeout = null;
	let ignoreResize = false;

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
		if (ignoreResize) return;
		columnWidths.value[field] = width;
		savePreferences();
	}

	function setColumnOrder(allColumns, tabulatorColumns) {
		// Extract the new field order from Tabulator, keeping only user-configurable columns
		const allFields = new Set(allColumns.map((col) => col.field));
		const newOrder = tabulatorColumns
			.map((col) => col.getField())
			.filter((f) => f && allFields.has(f));
		visibleFields.value = newOrder;
		savePreferences();
	}

	function withResizeGuard(fn) {
		ignoreResize = true;
		fn();
		// Tabulator fires columnResized synchronously during setColumns,
		// but use nextTick-style delay to be safe
		setTimeout(() => { ignoreResize = false; }, 0);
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

		// Build Tabulator column defs: strip internal flags (`visible`, `required`)
		// that are not Tabulator properties, and apply saved widths
		const withWidths = visible.map((col) => {
			const { visible: _visible, required: _required, ...def } = col;
			if (widths[def.field]) {
				const { widthGrow, ...rest } = def;
				return { ...rest, width: widths[def.field] };
			}
			return def;
		});

		return [...fixedStart, ...withWidths, ...fixedEnd];
	}

	return {
		visibleFields,
		columnWidths,
		loadPreferences,
		setVisibleFields,
		setColumnWidth,
		setColumnOrder,
		buildColumns,
		withResizeGuard,
	};
}
