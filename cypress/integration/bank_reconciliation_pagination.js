// @dokos: browser contracts for the Desk transaction table; the Python suite covers the real query.
const api = "erpnext.accounts.page.bank_reconciliation.bank_reconciliation.get_bank_transactions";
const panel = ".transactions-table";
const rows = `${panel} tbody .rec-table__row`;
const footer = `${panel} .rec-table__footer`;
const search = `${panel} .rec-search__input`;
const RECEIPT_STATUSES = ["", "Requested", "Received", "Not needed"];

function requestArgs(request) {
	return typeof request.body === "string"
		? Object.fromEntries(new URLSearchParams(request.body))
		: request.body;
}

context("Bank reconciliation pagination", () => {
	let transactions;
	let failNext;
	let delaySearch;
	let delayedDispatched;
	let lastArgs;

	before(() => cy.login());

	beforeEach(() => {
		failNext = false;
		delaySearch = false;
		delayedDispatched = false;
		transactions = Array.from({ length: 600 }, (_, i) => ({
			name: `PAGINATION-${String(i).padStart(4, "0")}`,
			date: i < 100 ? "2026-01-01" : "2026-06-01",
			bank_account: "Pagination account",
			currency: "EUR",
			description: i < 100 ? "ACME older" : "ACME recent",
			bank_party_name: "ACME",
			amount: i + 1,
			unallocated_amount: i < 100 ? i + 1 : 0,
			receipt_status: RECEIPT_STATUSES[i % 4],
			receipt_holder: i % 4 === 1 ? "Administrator" : null,
		}));
		cy.intercept("POST", `**/api/method/${api}`, (req) => {
			const args = requestArgs(req);
			lastArgs = args;
			if (delaySearch && args.search === "recent") {
				delayedDispatched = true;
				req.alias = "delayedSearch";
			}
			if (failNext) {
				failNext = false;
				req.reply({ statusCode: 503, body: {} });
				return;
			}
			let matches = transactions.filter(
				(row) =>
					args.status === "All" || (args.status === "Unreconciled") === !!row.unallocated_amount
			);
			matches = matches.filter(
				(row) =>
					!args.receipt ||
					args.receipt === "All" ||
					(args.receipt === "Missing"
						? ["", "Requested"].includes(row.receipt_status)
						: row.receipt_status === args.receipt)
			);
			matches = matches.filter((row) =>
				row.description.toLowerCase().includes((args.search || "").trim().toLowerCase())
			);
			matches.sort((a, b) => {
				const order =
					args.sort_field === "amount" ? a.amount - b.amount : a.date.localeCompare(b.date);
				return order * (args.sort_order === "asc" ? 1 : -1) || b.name.localeCompare(a.name);
			});
			const offset = Number(args.offset);
			req.reply({
				delay: delaySearch && args.search === "recent" ? 1000 : 0,
				body: {
					message: {
						rows: matches.slice(offset, offset + Number(args.page_size)),
						total: matches.length,
					},
				},
			});
		}).as("transactions");
		cy.intercept(
			"POST",
			"**/api/method/erpnext.accounts.page.bank_reconciliation.bank_transaction_match.get_*",
			(req) => {
				if (!req.url.endsWith("get_linked_payments")) {
					req.reply({ message: {} });
					return;
				}
				const raw = requestArgs(req).bank_transactions;
				const selected = typeof raw === "string" ? JSON.parse(raw) : raw;
				req.reply({
					message: selected?.length
						? [
								{
									name: "PAYMENT-ALPHA",
									party: "Alpha",
									posting_date: "2026-01-01",
									amount: 10,
								},
								{
									name: "PAYMENT-BETA",
									party: "Beta",
									posting_date: "2026-01-02",
									amount: 20,
								},
						  ]
						: [],
				});
			}
		);
		cy.visit("/desk/bank-reconciliation");
		cy.window().its("erpnext.accounts.bank_reconciliation_page").should("exist");
		cy.get("body").should("have.attr", "data-ajax-state", "complete");
		cy.window().then((win) => {
			win.erpnext.bank_reconciliation.trigger("filter_change", {
				name: "BANK_ACCOUNT",
				value: "Pagination account",
			});
			win.erpnext.bank_reconciliation.trigger("filter_change", {
				name: "DATE_RANGE",
				value: ["2026-01-01", "2026-12-31"],
			});
		});
		cy.get(rows).should("have.length", 100);
	});

	function showAll() {
		cy.get(panel).contains("button", /^All$/).click();
		cy.get(footer).should("contain", "of 600");
	}

	it("retains search across status filters and reaches transactions beyond row 500", () => {
		cy.get(search).type("ACME");
		cy.get(panel).contains("button", /^All$/).click();
		cy.get(footer).should("contain", "1–100 of 600");
		cy.get(search).should("have.value", "ACME");
		for (let page = 1; page <= 5; page++) {
			cy.get(panel)
				.contains("button", /^Next$/)
				.click();
			cy.get(footer).should("contain", `${page * 100 + 1}–${(page + 1) * 100} of 600`);
		}
		cy.get(rows).should("contain", "ACME older");
		cy.get(panel)
			.contains("button", /^Next$/)
			.should("be.disabled");
		cy.get(search).clear().type("missing");
		cy.get(footer).should("contain", "0–0 of 0");
		cy.get(panel).should("contain", "No match for your search");
	});

	it("changes page size, sorts globally, and clears current-page selection", () => {
		showAll();
		cy.get(`${panel} thead input[type=checkbox]`).check();
		cy.get(`${rows}.rec-table__row--selected`).should("have.length", 100);
		cy.get(panel)
			.contains("button", /^Next$/)
			.click();
		cy.get(footer).should("contain", "101–200");
		cy.get(`${rows}.rec-table__row--selected`).should("not.exist");
		cy.get(panel).should("not.contain", "Match with a new journal entry");
		cy.get(`${panel} select`).select("50");
		cy.get(footer).should("contain", "1–50 of 600");
		cy.get(panel)
			.contains("button", /^Amount$/)
			.click();
		cy.get(rows).first().should("contain", "ACME older");
		cy.get(`${panel} th[aria-sort=ascending]`).should("contain", "Amount");
	});

	it("preserves local search and sorting in the matching-documents table", () => {
		cy.get(`${rows} input[type=checkbox]`).first().check();
		cy.get(".matching-box tbody .rec-table__row").should("have.length", 2);
		cy.get(".matching-box")
			.contains("button", /^Amount$/)
			.click()
			.click();
		cy.get(".matching-box tbody .rec-table__row").first().should("contain", "Beta");
		cy.get(".matching-box .rec-search__input").type("Alpha");
		cy.get(".matching-box tbody .rec-table__row").should("have.length", 1).and("contain", "Alpha");
		cy.get(".matching-box .rec-table__pagination").should("not.exist");
	});

	it("reconciles only the current page and falls back when the last page disappears", () => {
		showAll();
		cy.get(`${panel} select`).select("500");
		cy.get(footer).should("contain", "1–500 of 600");
		cy.get(panel)
			.contains("button", /^Next$/)
			.click();
		cy.get(footer).should("contain", "501–600 of 600");
		cy.intercept(
			"POST",
			"**/api/method/erpnext.accounts.page.bank_reconciliation.auto_bank_reconciliation.auto_bank_reconciliation",
			(req) => {
				const raw = requestArgs(req).bank_transactions;
				const selected = typeof raw === "string" ? JSON.parse(raw) : raw;
				expect(selected).to.have.length(100);
				expect(selected.every((row) => row.description === "ACME older")).to.eq(true);
				transactions = transactions.filter((row) => !selected.some((item) => item.name === row.name));
				req.reply({ message: null });
			}
		).as("automatic");
		cy.get(panel).contains("button", "Automatically reconcile this page").click();
		cy.wait("@automatic");
		cy.get(footer).should("contain", "1–500 of 500");
	});

	it("ignores stale search responses and retries failed requests", () => {
		showAll();
		delaySearch = true;
		cy.get(search).type("recent");
		// Wait for dispatch, not completion, then supersede the delayed response.
		cy.get(`${panel} [role=status]`).should("contain", "Loading");
		cy.wrap(null).should(() => expect(delayedDispatched).to.eq(true));
		cy.get(search).clear().type("older");
		cy.get(footer).should("contain", "of 100");
		cy.wait("@delayedSearch");
		cy.get(rows).first().should("contain", "ACME older");
		cy.get(footer).should("contain", "of 100");
		cy.then(() => {
			failNext = true;
		});
		cy.get(panel)
			.contains("button", /^Reconciled$/)
			.click();
		cy.get(panel)
			.contains("button", /^Retry$/)
			.should("be.visible")
			.click();
		cy.get(footer).should("contain", "0–0 of 0");
	});

	it("shows a receipt chip per status and filters missing receipts", () => {
		showAll();
		// Newest first: PAGINATION-0599 (Not needed), 0598 (Received), 0597 (Requested), 0596 (Missing).
		const chip = (index) => cy.get(rows).eq(index).find(".rec-receipt-chip");
		chip(0).should("contain", "Not needed").and("have.attr", "aria-label").and("contain", "Not needed");
		chip(1).should("contain", "Received");
		chip(2)
			.should("contain", "Requested")
			.and("have.attr", "aria-label")
			.and("contain", "Requested from");
		chip(3).should("contain", "Missing");
		cy.get(`${panel} .rec-table__toolbar`)
			.contains("button", /^Missing$/)
			.click();
		cy.get(footer).should("contain", "of 300");
		cy.wrap(null).should(() => expect(lastArgs.receipt).to.eq("Missing"));
		cy.get(`${rows} .rec-receipt-chip`).each(($chip) =>
			expect($chip.text()).to.match(/Missing|Requested/)
		);
	});
});
