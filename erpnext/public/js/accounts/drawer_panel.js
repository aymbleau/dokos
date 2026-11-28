frappe.provide("erpnext.accounts"); // @dokos

// @dokos: host the shared panel scaffold inside a frappe.views.dodock_drawer. The drawer keeps the
// slide-in mechanics (width, backdrop, open / close); the panel draws the header (title + close),
// the scrolling body and the sticky footer. The drawer's own header and footer are hidden by
// `.dokos-drawer-panel` (drawer_panel.scss). Shared by the Payment Request panel and the Bank
// Reconciliation Manager overlay.
erpnext.accounts.mount_drawer_panel = (drawer, { title, on_close } = {}) => {
	const parts = erpnext.dokos.ui.panel({ title, on_close: on_close || (() => drawer.close()) });
	drawer.sidebar.classList.add("dokos-drawer-panel");
	$(drawer.mainSection).empty().append(parts.$el);
	return parts;
};
