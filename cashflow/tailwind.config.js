import frappeUIPreset from "frappe-ui/tailwind";

/**
 * Tailwind config for the cash flow desk widget.
 *
 * The CSS lands in the desk's <head> next to Frappe's Bootstrap 4, which declares
 * `.mb-2`, `.d-flex` and friends *with* `!important`; scoping under #cash-flow-forecast
 * (postcss-prefix-selector in vite.config.ts) raises specificity but never beats an
 * `!important`, so our utilities carry one too. Preflight stays on for frappe-ui's sake
 * and is confined to the widget root by the same prefixer.
 *
 * Colours: the preset resolves every `surface-*` / `ink-*` / `outline-*` class through
 * the `--surface-*` custom properties the desk already publishes (Espresso tokens), so
 * the widget follows the host theme, Frappe or Dodock, light or dark, without a palette
 * of its own.
 */
export default {
	presets: [frappeUIPreset],
	important: true,
	content: [
		"./src/**/*.{vue,js,ts}",
		"./node_modules/frappe-ui/src/components/**/*.{vue,js,ts}",
		"./node_modules/frappe-ui/src/composables/**/*.{vue,js,ts}",
		"./node_modules/frappe-ui/src/utils/**/*.{vue,js,ts}",
		"./node_modules/frappe-ui/src/charts/**/*.{vue,js,ts}",
		"../../frappe/ui/src/components/Link/**/*.{vue,ts}",
	],
	theme: { extend: {} },
	plugins: [],
};
