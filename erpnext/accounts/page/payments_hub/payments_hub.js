// Copyright (c) 2026, Dokos SAS and Contributors
// For license information, please see license.txt

frappe.provide("erpnext.accounts");

// @dokos: the page body is a frappe-ui widget built by apps/erpnext/payments_hub (Vite), loaded
// on demand through its manifest, so none of its weight is paid on other desk pages.
const PAYMENTS_HUB_ASSET_BASE = "/assets/erpnext/payments_hub/";

erpnext.accounts.load_payments_hub_widget = async function () {
	if (window.ErpnextPaymentsHub) return window.ErpnextPaymentsHub;

	const response = await fetch(PAYMENTS_HUB_ASSET_BASE + "manifest.json", { cache: "no-cache" });
	if (!response.ok) {
		throw new Error("Payments hub widget is missing · run `yarn build` in apps/erpnext/payments_hub.");
	}
	const manifest = await response.json();
	await frappe.require([PAYMENTS_HUB_ASSET_BASE + manifest.js, PAYMENTS_HUB_ASSET_BASE + manifest.css]);
	return window.ErpnextPaymentsHub;
};

frappe.pages["payments-hub"].on_page_load = function (wrapper) {
	wrapper.page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Payments Hub"),
		single_column: true,
	});

	// the widget's CSS is prefixed under #payments-hub
	const $body = $('<div id="payments-hub" class="payments-hub-body"></div>').appendTo(wrapper.page.main);
	const route_options = { ...(frappe.route_options || {}) };
	frappe.route_options = null;

	erpnext.accounts
		.load_payments_hub_widget()
		.then((widget) => {
			widget.mount($body[0], {
				company: route_options.company || frappe.defaults.get_user_default("Company"),
				route: frappe.get_route(),
				// @dokos: links carry this desk's own prefix (/desk on Dodock, /app on Frappe)
				deskBase: window.location.pathname.split("/")[1] || "app",
				onNavigate: (route) => {
					const desk_route = route.match(/^\/(?:app|desk)\/(.*)$/);
					if (!desk_route) {
						window.open(route, "_blank");
						return;
					}
					const [path, query] = desk_route[1].split("?");
					// route options are read by the next page's render: set them first
					if (query) frappe.route_options = Object.fromEntries(new URLSearchParams(query));
					frappe.set_route(path.split("/").map(decodeURIComponent));
				},
			});
			wrapper.payments_hub_widget = widget;
		})
		.catch((error) => {
			$body.html(`<div class="text-muted p-4">${frappe.utils.escape_html(error.message)}</div>`);
		});

	// @dokos: the desk never fires on_page_hide. A modal left open locks pointer events on
	// <body>, which would make the next page unclickable: close it when the route leaves.
	frappe.router.on("change", () => {
		if (frappe.get_route()[0] === "payments-hub") return;
		const widget = wrapper.payments_hub_widget;
		if (widget && widget.closeOverlays) widget.closeOverlays($body[0]);
	});
};
