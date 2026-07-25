// Cheap breadth: load the highest-traffic reports and desk pages and assert they render
// without throwing. This exercises the erpnext bundle entry points that silent import
// clobbers (erpnext.bundle.js) tend to break, without asserting on specific numbers.

const QUERY_REPORTS = [
	"General Ledger",
	"Accounts Receivable",
	"Trial Balance",
	"Stock Balance",
	"Stock Ledger",
	"Sales Register",
	"Purchase Register",
];

const DESK_PAGES = [
	{ route: "/desk/stock-balance", ready: ".page-form, .form-section" },
	{ route: "/desk/sales-funnel", ready: "#result, .chart-container, svg" },
];

context("Reports and pages load", () => {
	before(() => {
		cy.login();
	});

	QUERY_REPORTS.forEach((report) => {
		it(`loads the ${report} report`, () => {
			const slug = report.replace(/ /g, "%20");
			cy.visit(`/desk/query-report/${slug}`);

			// The report view is up and either rendered a datatable or is waiting on the
			// user to set a filter — both mean the report module loaded without error.
			cy.get(".report-wrapper, .page-form", { timeout: 60000 }).should("exist");
			cy.get(".layout-main").should("not.contain", "Traceback");
		});
	});

	DESK_PAGES.forEach(({ route, ready }) => {
		it(`loads ${route}`, () => {
			cy.visit(route);
			cy.get(ready, { timeout: 60000 }).should("exist");
		});
	});
});
