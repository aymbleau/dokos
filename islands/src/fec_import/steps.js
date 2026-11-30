import { number } from "./format.js";

// The four steps of the Import tab, from the server state. Pure, so it stays testable.
export function build_steps({ doc, status, summary, preparation, running, busy }) {
	const __ = window.__;
	const imported = ["Completed", "Partially Completed"].includes(status);
	const ready = Boolean(doc.company && doc.import_settings);
	return [
		check_step("accounts", __("Chart of accounts"), preparation?.accounts, busy, {
			missing: (missing, total) =>
				__("{0} of the {1} accounts in the file are not in your chart of accounts yet.", [
					number(missing),
					number(total),
				]),
			complete: (total) => __("All {0} accounts in the file exist.", [number(total)]),
			action: __("Create accounts"),
			icon: "lucide-list-tree",
		}),
		check_step("journals", __("Accounting journals"), preparation?.journals, busy, {
			missing: (missing) =>
				__(
					"{0} journals of the file are missing. Check the Bank and Cash ones after creating them.",
					[number(missing)]
				),
			complete: (total) => __("All {0} journals in the file exist or are mapped.", [number(total)]),
			action: __("Create journals"),
			icon: "lucide-book-open",
		}),
		{
			key: "import",
			label: __("Import the entries"),
			done: status === "Completed",
			locked: !ready || running || busy.import,
			loading: running || busy.import,
			detail: import_detail({ status, summary, ready, running, imported }),
			action: running ? __("Importing…") : imported ? __("Import again") : __("Start import"),
			icon: "lucide-play",
		},
		{
			key: "reconcile",
			label: __("Reconcile open entries"),
			done: Boolean(summary?.reconciliation),
			locked: !imported || running || busy.reconcile,
			loading: busy.reconcile,
			detail: summary?.reconciliation
				? __("{0} lettering codes reconciled.", [number(summary.reconciliation.reconciled)])
				: __("Matches invoices and payments that share a lettering code in the file."),
			action: __("Reconcile"),
			icon: "lucide-link",
		},
	];
}

function check_step(key, label, check, busy, text) {
	if (!check) {
		return { key, label, detail: window.__("Checking the file…"), action: text.action, icon: text.icon };
	}
	return {
		key,
		label,
		done: !check.missing,
		warning: check.missing > 0,
		detail: check.missing ? text.missing(check.missing, check.total) : text.complete(check.total),
		action: check.missing ? text.action : null,
		loading: busy[key],
		icon: text.icon,
	};
}

function import_detail({ status, summary, ready, running, imported }) {
	const __ = window.__;
	if (status === "Queued") return __("Waiting for a background worker.");
	if (running) return __("Import in progress.");
	if (!ready) return __("Set a company and import settings in the Details tab first.");
	if (imported) {
		return __("{0} vouchers created from {1} lines.", [
			number(summary?.counts.Completed),
			number(summary?.lines),
		]);
	}
	if (status === "Failed") return __("The last import failed. Fix the cause, then start again.");
	return __("Creates one invoice or journal entry per voucher. Vouchers already imported are skipped.");
}
