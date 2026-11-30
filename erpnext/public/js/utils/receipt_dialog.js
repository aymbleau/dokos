// @dokos: receipts of a bank transaction or of a transaction document, and the receipt requests.
frappe.provide("erpnext.accounts");

const RECEIPT_API = "erpnext.accounts.doctype.bank_transaction.receipt_request";
const RECEIPT_FILE_TYPES = ["image/*", "application/pdf"];
const RECEIPT_THEMES = { Requested: "amber", Received: "green", "Not needed": "gray" };

erpnext.accounts.show_receipts = function (doctype, name, on_change) {
	return new erpnext.accounts.ReceiptDialog(doctype, name, on_change);
};

erpnext.accounts.ReceiptDialog = class ReceiptDialog {
	constructor(doctype, name, on_change) {
		this.doctype = doctype;
		this.name = name;
		this.on_change = on_change;
		this.load_id = 0;
		this.make();
		this.load();
	}

	make() {
		this.dialog = new frappe.ui.Dialog({
			title: __("Receipts"),
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
		});
		const $body = this.dialog.fields_dict.body.$wrapper;
		$body.html(`<div class="receipt-dialog">
			<p class="receipt-dialog__status text-muted" role="status" aria-live="polite"></p>
			<div class="receipt-dialog__transactions"></div>
			<div class="receipt-dialog__files">
				<div class="receipt-dialog__list"></div>
				<div class="receipt-dialog__preview"></div>
			</div>
		</div>`);
		this.$status = $body.find(".receipt-dialog__status");
		this.$transactions = $body.find(".receipt-dialog__transactions");
		this.$list = $body.find(".receipt-dialog__list");
		this.$preview = $body.find(".receipt-dialog__preview");
		this.dialog.show();
	}

	async load(message) {
		const current = ++this.load_id;
		this.$status.text(__("Loading..."));
		try {
			const overview = await frappe.xcall("erpnext.accounts.receipt_files.get_receipt_overview", {
				doctype: this.doctype,
				name: this.name,
			});
			if (current !== this.load_id) return;
			this.overview = overview;
		} catch (e) {
			if (current === this.load_id) this.$status.text(__("The receipts could not be loaded."));
			return;
		}
		this.render();
		this.$status.text(message || this.files_summary());
	}

	changed(message) {
		this.load(message);
		this.on_change?.();
	}

	render() {
		this.$transactions.empty();
		(this.overview.transactions || []).forEach((transaction) =>
			this.$transactions.append(this.make_transaction(transaction))
		);
		if (!this.overview.transactions?.length && this.upload_targets().length) {
			this.$transactions.append(
				erpnext.dokos.ui.button({
					label: __("Upload receipt"),
					icon: "upload",
					onclick: () => this.upload(),
				})
			);
		}
		this.render_files();
	}

	files_summary() {
		const count = this.overview.files.length;
		return count ? __("{0} receipt(s)", [count]) : __("No receipt is linked to this document.");
	}

	make_transaction(transaction) {
		const escape = frappe.utils.escape_html;
		const status = transaction.receipt_status;
		const $item = $(`<div class="receipt-dialog__transaction">
			<div class="receipt-dialog__transaction-head">
				<a href="${frappe.utils.get_form_link("Bank Transaction", transaction.name)}">${escape(
			[frappe.datetime.str_to_user(transaction.date), transaction.amount].join(" · ")
		)}</a>
				${erpnext.accounts.receipt_pill_html(status)}
			</div>
			<p class="receipt-dialog__description text-muted">${escape(transaction.description || "")}</p>
			<div class="receipt-dialog__actions"></div>
		</div>`);
		if (status === "Requested" && transaction.receipt_holder) {
			$item
				.find(".receipt-dialog__description")
				.after(
					$(`<p class="receipt-dialog__request text-muted"></p>`).text(
						__("Requested from {0} on {1}", [
							transaction.receipt_holder_name || transaction.receipt_holder,
							frappe.datetime.str_to_user(transaction.receipt_requested_on),
						])
					)
				);
		}
		$item.find(".receipt-dialog__actions").append(this.make_actions(transaction));
		return $item;
	}

	make_actions(transaction) {
		const status = transaction.receipt_status || "";
		const names = [transaction.name];
		const done = (message) => () => this.changed(message);
		const actions = [];
		if (transaction.can_upload && status !== "Not needed") {
			const is_holder = transaction.receipt_holder === frappe.session.user;
			actions.push({
				label: __("Upload receipt"),
				icon: "upload",
				variant: is_holder ? "solid" : "subtle",
				onclick: () => this.upload(transaction),
			});
		}
		if (transaction.can_manage && ["", "Requested"].includes(status)) {
			actions.push({
				label: status === "Requested" ? __("Remind") : __("Request receipt"),
				onclick: () =>
					erpnext.accounts.prompt_receipt_request(names, done(), transaction.receipt_holder),
			});
			actions.push({
				label: __("Receipt not needed"),
				onclick: () => erpnext.accounts.mark_receipts_not_needed(names, done()),
			});
		}
		if (transaction.can_manage && status === "Not needed") {
			actions.push({
				label: __("Receipt needed again"),
				onclick: () =>
					frappe
						.xcall(`${RECEIPT_API}.mark_receipts_needed`, { transactions: names })
						.then(done(__("The receipt is needed again."))),
			});
		}
		return actions.map((opts) => erpnext.dokos.ui.button(opts));
	}

	render_files() {
		this.$list.empty();
		this.$preview.empty();
		const files = this.overview.files || [];
		if (!files.length) {
			this.$list.append(
				erpnext.dokos.ui.empty_state({
					icon: "paperclip",
					title: __("No receipt yet"),
				})
			);
			return;
		}
		this.groups().forEach((group) => this.$list.append(this.make_group(group)));
		const selected = files.find((file) => file.name === this.selected) || files[0];
		this.select(selected);
	}

	groups() {
		const files = this.overview.files;
		const is_on = (doc) => (file) =>
			file.attached_to_doctype === doc.doctype && file.attached_to_name === doc.name;
		const groups = (this.overview.documents || [])
			.map((doc) => ({ doc, files: files.filter(is_on(doc)) }))
			.filter((group) => group.files.length);
		const grouped = new Set(groups.flatMap((group) => group.files));
		const others = files.filter((file) => !grouped.has(file));
		if (others.length) groups.push({ doc: null, files: others });
		return groups;
	}

	make_group({ doc, files }) {
		const escape = frappe.utils.escape_html;
		const title = doc
			? `<a href="${frappe.utils.get_form_link(doc.doctype, doc.name)}">${escape(
					`${__(doc.doctype)} ${doc.name}`
			  )}</a>`
			: escape(__("Other documents"));
		const $group = $(`<section class="receipt-dialog__group">
			<h5 class="receipt-dialog__group-title">${title}</h5>
			<ul class="receipt-dialog__group-files"></ul>
		</section>`);
		files.forEach((file) => {
			const $button = $(`<button type="button" class="receipt-dialog__file"></button>`)
				.attr("data-file", file.name)
				.text(file.file_name)
				.on("click", () => this.select(file));
			$group.find("ul").append($("<li></li>").append($button));
		});
		return $group;
	}

	select(file) {
		this.selected = file.name;
		this.$list.find(".receipt-dialog__file").each((_, button) => {
			if (button.dataset.file === file.name) button.setAttribute("aria-current", "true");
			else button.removeAttribute("aria-current");
		});
		this.$preview.empty().append(make_preview(file));
	}

	// The transaction goes through the receipt method (holders may not write on it); the
	// linked documents the user can write on take the standard upload.
	upload_targets(transaction) {
		const targets = transaction?.can_upload
			? [{ doctype: "Bank Transaction", name: transaction.name }]
			: [];
		(this.overview.documents || [])
			.filter((doc) => doc.can_write)
			.filter((doc) => !(doc.doctype === "Bank Transaction" && targets.length))
			.forEach((doc) => targets.push({ doctype: doc.doctype, name: doc.name }));
		return targets;
	}

	async upload(transaction) {
		const target = await choose_target(this.upload_targets(transaction));
		if (!target) return;
		const on_done = () => this.changed(__("Receipt uploaded."));
		if (target.doctype === "Bank Transaction") {
			erpnext.accounts.upload_bank_transaction_receipt(target.name, on_done);
		} else {
			open_uploader({ doctype: target.doctype, docname: target.name }, on_done);
		}
	}
};

// Shared by the dialog and the bank reconciliation page.
erpnext.accounts.receipt_pill_html = function (status) {
	return erpnext.dokos.ui.pill.html({
		label: erpnext.accounts.receipt_status_label(status),
		theme: RECEIPT_THEMES[status] || "gray",
		variant: status === "Not needed" ? "outline" : "subtle",
		icon: "paperclip",
		size: "sm",
	});
};

erpnext.accounts.receipt_status_label = function (status) {
	const labels = {
		Requested: __("Requested", null, "Receipt"),
		Received: __("Received", null, "Receipt"),
		"Not needed": __("Not needed", null, "Receipt"),
	};
	return labels[status] || __("Missing", null, "Receipt");
};

erpnext.accounts.upload_bank_transaction_receipt = function (transaction, on_done) {
	open_uploader({ method: `${RECEIPT_API}.upload_receipt`, docname: transaction }, on_done);
};

erpnext.accounts.prompt_receipt_request = function (transactions, on_done, holder) {
	const dialog = new frappe.ui.Dialog({
		title:
			transactions.length === 1
				? __("Request receipt")
				: __("Request receipts for {0} transactions", [transactions.length]),
		fields: [
			{
				fieldname: "holder",
				fieldtype: "Link",
				options: "User",
				label: __("Ask"),
				reqd: 1,
				default: holder || null,
				description: __("The person who can send the receipts. They get one email."),
				get_query: () => ({ filters: { user_type: "System User", enabled: 1 } }),
			},
			{ fieldname: "message", fieldtype: "Small Text", label: __("Message") },
		],
		primary_action_label: __("Send request"),
		primary_action: ({ holder, message }) => {
			dialog.hide();
			frappe
				.xcall(`${RECEIPT_API}.request_receipts`, { transactions, holder, message })
				.then((result) => {
					show_request_summary(result);
					on_done?.(result);
				});
		},
	});
	dialog.show();
	if (!holder) {
		frappe.xcall(`${RECEIPT_API}.get_default_holder`, { transactions }).then((user) => {
			if (user && !dialog.get_value("holder")) dialog.set_value("holder", user);
		});
	}
	return dialog;
};

erpnext.accounts.mark_receipts_not_needed = function (transactions, on_done) {
	frappe.confirm(
		__("No receipt will be asked for {0} transaction(s). Continue?", [transactions.length]),
		() =>
			frappe.xcall(`${RECEIPT_API}.mark_receipts_not_needed`, { transactions }).then((marked) => {
				const skipped = transactions.length - marked.length;
				if (skipped) {
					frappe.show_alert(
						{
							message: __("{0} transaction(s) skipped: receipt received or not needed", [
								skipped,
							]),
							indicator: "orange",
						},
						7
					);
				}
				on_done?.();
			})
	);
};

function show_request_summary({ requested = [], skipped = [], holder } = {}) {
	let message = __("Receipt requested from {0} for {1} transaction(s)", [
		frappe.user.full_name(holder),
		requested.length,
	]);
	if (skipped.length) {
		message +=
			"<br>" + __("{0} transaction(s) skipped: receipt received or not needed", [skipped.length]);
	}
	frappe.show_alert({ message, indicator: skipped.length ? "orange" : "green" }, 7);
}

function choose_target(targets) {
	if (targets.length <= 1) return Promise.resolve(targets[0]);
	return new Promise((resolve) => {
		const dialog = new frappe.ui.Dialog({
			title: __("Upload receipt"),
			fields: [
				{
					fieldname: "target",
					fieldtype: "Select",
					label: __("Attach to"),
					reqd: 1,
					default: "0",
					options: targets.map((target, index) => ({
						label: `${__(target.doctype)} ${target.name}`,
						value: String(index),
					})),
				},
			],
			primary_action_label: __("Continue"),
			primary_action: ({ target }) => {
				dialog.hide();
				resolve(targets[cint(target)]);
			},
		});
		dialog.show();
	});
}

function open_uploader(target, on_done) {
	let uploaded = false;
	const uploader = new frappe.ui.FileUploader({
		...target,
		dialog_title: __("Upload receipt"),
		restrictions: { allowed_file_types: RECEIPT_FILE_TYPES },
		allow_multiple: true,
		make_attachments_public: 0,
		forced_file_visibility: "Private",
		allow_toggle_private: false,
		// The receipt method reads the uploaded content: no library file, link or drive file.
		disable_file_browser: true,
		allow_web_link: false,
		allow_google_drive: false,
		on_success: () => (uploaded = true),
	});
	uploader.dialog?.$wrapper.one("hidden.bs.modal", () => uploaded && on_done?.());
}

function make_preview(file) {
	const escape = frappe.utils.escape_html;
	const url = escape(file.file_url);
	const name = escape(file.file_name);
	const open = `<a href="${url}" target="_blank" rel="noopener noreferrer">${escape(
		__("Open {0}", [file.file_name])
	)}</a>`;
	if (file.is_image) return `<img src="${url}" alt="${name}">${open}`;
	if (file.is_pdf) return `<iframe src="${url}" title="${name}"></iframe>${open}`;
	return `<p>${escape(__("No preview for this file type."))}</p>${open}`;
}

erpnext.accounts.add_receipts_button = function (frm) {
	const doctypes = frappe.boot.receipt_drawer_doctypes || [];
	if (frm.is_new() || !doctypes.includes(frm.doctype)) return;

	frm.add_custom_button(
		__("Receipts"),
		() => erpnext.accounts.show_receipts(frm.doctype, frm.doc.name, () => frm.reload_doc()),
		__("View")
	);
};

$(document).on("form-refresh", (event, frm) => erpnext.accounts.add_receipts_button(frm));
