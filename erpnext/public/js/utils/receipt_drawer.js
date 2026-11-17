// @dokos: side drawer listing the receipts of a bank transaction or of a transaction document.
frappe.provide("erpnext.accounts");

const FOCUSABLE =
	'a[href], button:not([disabled]), iframe, [tabindex]:not([tabindex="-1"]), input, select, textarea';

erpnext.accounts.ReceiptDrawer = class ReceiptDrawer {
	constructor(doctype, name) {
		this.doctype = doctype;
		this.name = name;
		this.opener = document.activeElement;
		this.files = [];
		this.make();
		this.load();
	}

	make() {
		this.backdrop = document.createElement("div");
		this.backdrop.className = "receipt-drawer-backdrop";
		this.backdrop.addEventListener("click", () => this.close());

		this.panel = document.createElement("aside");
		this.panel.className = "receipt-drawer";
		this.panel.setAttribute("role", "dialog");
		this.panel.setAttribute("aria-modal", "true");
		this.panel.setAttribute("aria-labelledby", "receipt-drawer-title");

		const header = document.createElement("div");
		header.className = "receipt-drawer-header";
		this.title = document.createElement("h2");
		this.title.id = "receipt-drawer-title";
		this.title.textContent = __("Receipts");
		this.close_button = document.createElement("button");
		this.close_button.type = "button";
		this.close_button.className = "btn btn-default btn-sm";
		this.close_button.textContent = __("Close");
		this.close_button.addEventListener("click", () => this.close());
		header.append(this.title, this.close_button);

		this.status = document.createElement("p");
		this.status.className = "receipt-drawer-status text-muted";
		this.status.setAttribute("role", "status");
		this.list = document.createElement("ul");
		this.list.className = "receipt-drawer-list";
		this.preview = document.createElement("div");
		this.preview.className = "receipt-drawer-preview";

		this.panel.append(header, this.status, this.list, this.preview);
		document.body.append(this.backdrop, this.panel);

		this.on_keydown = (event) => this.handle_keydown(event);
		document.addEventListener("keydown", this.on_keydown);
		this.close_button.focus();
	}

	load() {
		this.status.textContent = __("Loading...");
		frappe
			.call({
				method: "erpnext.accounts.receipt_files.get_receipt_files",
				args: { doctype: this.doctype, name: this.name },
			})
			.then((response) => {
				this.files = response.message || [];
				this.render();
			});
	}

	render() {
		this.list.replaceChildren();
		if (!this.files.length) {
			this.status.textContent = __("No receipt is linked to this document.");
			return;
		}
		this.status.textContent = __("{0} receipt(s)", [this.files.length]);
		this.files.forEach((file, index) => this.list.append(this.make_item(file, index)));
		this.show(0);
	}

	make_item(file, index) {
		const item = document.createElement("li");
		const button = document.createElement("button");
		button.type = "button";
		button.className = "btn btn-link receipt-drawer-file";
		button.textContent = file.file_name;
		button.addEventListener("click", () => this.show(index));
		item.append(button);
		return item;
	}

	show(index) {
		const file = this.files[index];
		this.list.querySelectorAll("button").forEach((button, i) => {
			if (i === index) button.setAttribute("aria-current", "true");
			else button.removeAttribute("aria-current");
		});
		this.preview.replaceChildren(this.make_preview(file));
	}

	make_preview(file) {
		const source = file.file_url;
		if (file.is_image) {
			const image = document.createElement("img");
			image.src = source;
			image.alt = file.file_name;
			return image;
		}
		if (file.is_pdf) {
			const frame = document.createElement("iframe");
			frame.src = source;
			frame.title = file.file_name;
			return frame;
		}
		const link = document.createElement("a");
		link.href = source;
		link.target = "_blank";
		link.rel = "noopener";
		link.textContent = __("Download {0}", [file.file_name]);
		return link;
	}

	handle_keydown(event) {
		if (event.key === "Escape") {
			event.preventDefault();
			event.stopPropagation();
			this.close();
		} else if (event.key === "Tab") {
			this.trap_focus(event);
		}
	}

	trap_focus(event) {
		const focusable = [...this.panel.querySelectorAll(FOCUSABLE)];
		const first = focusable[0];
		const last = focusable[focusable.length - 1];
		if (!this.panel.contains(document.activeElement)) {
			event.preventDefault();
			first.focus();
		} else if (event.shiftKey && document.activeElement === first) {
			event.preventDefault();
			last.focus();
		} else if (!event.shiftKey && document.activeElement === last) {
			event.preventDefault();
			first.focus();
		}
	}

	close() {
		document.removeEventListener("keydown", this.on_keydown);
		this.backdrop.remove();
		this.panel.remove();
		this.opener?.focus?.();
	}
};

erpnext.accounts.add_receipts_button = function (frm) {
	const doctypes = frappe.boot.receipt_drawer_doctypes || [];
	if (frm.is_new() || !doctypes.includes(frm.doctype)) return;

	frm.add_custom_button(
		__("Receipts"),
		() => new erpnext.accounts.ReceiptDrawer(frm.doctype, frm.doc.name),
		__("View")
	);
};

$(document).on("form-refresh", (event, frm) => erpnext.accounts.add_receipts_button(frm));
