// @dokos: target of the receipt request email. Sends users who can read the bank transaction to
// its form; the requested card holder, who usually cannot, gets the amount and the upload here.
frappe.pages["receipt-request"].on_page_load = function (wrapper) {
	wrapper.page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Upload a receipt"),
		single_column: true,
	});
};

frappe.pages["receipt-request"].on_page_show = function (wrapper) {
	new erpnext.accounts.ReceiptRequestPage(wrapper.page, frappe.route_options?.transaction);
};

erpnext.accounts.ReceiptRequestPage = class ReceiptRequestPage {
	constructor(page, transaction) {
		this.page = page;
		this.transaction = transaction;
		this.page.main.empty();
		this.message = this.make_message();
		if (!transaction) {
			this.message.textContent = __("You are not allowed to add a receipt to this transaction");
			return;
		}
		this.load();
	}

	load() {
		frappe
			.call({
				method: "erpnext.accounts.doctype.bank_transaction.receipt_request.get_receipt_page",
				args: { transaction: this.transaction },
				freeze: true,
			})
			.then((response) => {
				const data = response.message;
				if (data.open_form) {
					frappe.set_route("Form", "Bank Transaction", this.transaction);
				} else {
					this.render(data.summary);
				}
			})
			.catch(() => {
				this.message.textContent = __("You are not allowed to add a receipt to this transaction");
			});
	}

	render(summary) {
		const main = this.page.main[0];
		const list = document.createElement("dl");
		for (const [label, value] of [
			[__("Date"), summary.date],
			[__("Amount"), summary.amount],
			[__("Description"), summary.description || ""],
		]) {
			const term = document.createElement("dt");
			term.textContent = label;
			const detail = document.createElement("dd");
			detail.textContent = value;
			list.append(term, detail);
		}
		main.append(list);

		const button = document.createElement("button");
		button.type = "button";
		button.className = "btn btn-primary btn-sm";
		button.textContent = __("Upload receipt");
		button.addEventListener("click", () =>
			erpnext.accounts.show_receipt_upload(this.transaction, () => this.load())
		);
		main.append(button);

		if (summary.files.length) {
			const heading = document.createElement("h2");
			heading.className = "h6";
			heading.textContent = __("Files sent");
			const files = document.createElement("ul");
			summary.files.forEach((name) => {
				const item = document.createElement("li");
				item.textContent = name;
				files.append(item);
			});
			main.append(heading, files);
		}
	}

	make_message() {
		const message = document.createElement("p");
		message.setAttribute("role", "status");
		message.className = "text-muted";
		this.page.main[0].append(message);
		return message;
	}
};
