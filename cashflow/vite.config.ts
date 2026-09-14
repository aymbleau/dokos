import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, URL } from "node:url";
import vue from "@vitejs/plugin-vue";
import { defineConfig, type Plugin } from "vite";
import tailwindcss from "tailwindcss";
import autoprefixer from "autoprefixer";
import prefixSelector from "postcss-prefix-selector";
import frameworkUI from "@framework/ui/vite";
import frappeui from "frappe-ui/vite";

/**
 * Cash flow forecast widget, embedded in the Frappe desk page `cash-flow-forecast`.
 *
 * Same recipe as dokos_ai's desk chat widget: an IIFE (frappe.require injects plain
 * scripts, an ES module would never execute), every stylesheet rule prefixed under the
 * widget root so preflight and utilities cannot leak onto the desk, content-hashed file
 * names recorded in manifest.json (frappe.require cannot take a `?v=` query).
 *
 * Two elements carry the scope: the widget root inside the page and the body-level host
 * overlays teleport to (see main.ts). `:is()` keeps an id's specificity, so the desk's
 * own rules still lose to the widget's.
 */
const ROOT = ":is(#cash-flow-forecast,#cash-flow-forecast-overlays)";
const OUT_DIR = fileURLToPath(new URL("../erpnext/public/cashflow", import.meta.url));
const BASENAME = "cash-flow-forecast";

function hashedAssets(outDir: string): Plugin {
	return {
		name: "erpnext-cashflow-hashed-assets",
		enforce: "post",
		// closeBundle, not writeBundle: the css file is emitted after the js chunk
		closeBundle() {
			if (!fs.existsSync(path.join(outDir, `${BASENAME}.js`))) return;
			const manifest: Record<string, string> = {};
			for (const [key, source] of [
				["js", `${BASENAME}.js`],
				["css", `${BASENAME}.css`],
			]) {
				const sourcePath = path.join(outDir, source);
				if (!fs.existsSync(sourcePath)) continue;
				const contents = fs.readFileSync(sourcePath);
				const hash = createHash("sha256").update(contents).digest("hex").slice(0, 10);
				const hashedName = source.replace(/\.(js|css)$/, `.${hash}.$1`);
				fs.renameSync(sourcePath, path.join(outDir, hashedName));
				manifest[key] = hashedName;
			}
			for (const entry of fs.readdirSync(outDir)) {
				if (entry === "manifest.json") continue;
				if (!Object.values(manifest).includes(entry)) {
					fs.rmSync(path.join(outDir, entry), { force: true });
				}
			}
			fs.writeFileSync(path.join(outDir, "manifest.json"), JSON.stringify(manifest));
		},
	};
}

export default defineConfig({
	define: {
		"process.env.NODE_ENV": JSON.stringify("production"),
		__VUE_OPTIONS_API__: "true",
		__VUE_PROD_DEVTOOLS__: "false",
		__VUE_PROD_HYDRATION_MISMATCH_DETAILS__: "false",
	},
	plugins: [
		vue(),
		// icons (`~icons/lucide/*`) and barrel resolution only: no dev proxy, boot data or
		// build config, the widget lives inside the desk and never runs as its own site
		frappeui({ frappeProxy: false, jinjaBootData: false, buildConfig: false, lucideIcons: true, barrelImports: true }),
		frameworkUI(),
		hashedAssets(OUT_DIR),
	],
	resolve: {
		alias: [{ find: "@", replacement: fileURLToPath(new URL("./src", import.meta.url)) }],
	},
	css: {
		postcss: {
			plugins: [
				tailwindcss({ config: "./tailwind.config.js" }),
				autoprefixer(),
				prefixSelector({
					prefix: ROOT,
					transform(prefix, selector, prefixedSelector) {
						// keyframe steps are not selectors
						if (/^(\d+%|from|to)$/.test(selector)) return selector;
						// a rule written against the widget root already (component styles)
						if (selector.startsWith(prefix)) return selector;
						// tokens declared by our own css sit on the widget root
						if (selector === ":root") return prefix;
						// theme blocks apply when the widget root carries data-theme (mirrored from <html>)
						if (/^\[data-theme/.test(selector)) return `${prefix}${selector}`;
						// a bare `.dark` ancestor (not tailwind's `.dark\:` variant classes)
						if (/^\.dark(?![\\:-])/.test(selector)) return `${prefix}[data-theme="dark"]${selector.slice(5)}`;
						// document-level selectors (preflight) collapse onto the widget root
						if (selector === "html" || selector === "body" || selector === ":host") return prefix;
						return prefixedSelector;
					},
				}),
			],
		},
	},
	build: {
		outDir: OUT_DIR,
		emptyOutDir: true,
		cssCodeSplit: false,
		sourcemap: false,
		target: "es2019",
		lib: {
			entry: fileURLToPath(new URL("./src/main.ts", import.meta.url)),
			formats: ["iife"],
			name: "ErpnextCashFlow",
			fileName: () => `${BASENAME}.js`,
		},
		rollupOptions: {
			output: { assetFileNames: `${BASENAME}.[ext]` },
		},
	},
	test: {
		environment: "node",
		include: ["src/**/*.test.ts"],
	},
});
