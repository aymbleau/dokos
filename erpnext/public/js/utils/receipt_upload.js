// @dokos: upload of a receipt for a bank transaction, shared by the form and the request page.
frappe.provide("erpnext.accounts");

const RECEIPT_ACCEPT = ".pdf,.png,.jpg,.jpeg,.gif,.webp,.heic";

// The standard uploader needs write access on the transaction, which a card holder does not have.
erpnext.accounts.upload_receipt = async function (transaction, file) {
	const body = new FormData();
	body.append("file", file);
	body.append("transaction", transaction);
	const response = await fetch(
		"/api/method/erpnext.accounts.doctype.bank_transaction.receipt_request.upload_receipt",
		{ method: "POST", headers: { "X-Frappe-CSRF-Token": frappe.csrf_token }, body }
	);
	if (!response.ok) throw new Error("upload failed");
};

erpnext.accounts.show_receipt_upload = function (transaction, on_done) {
	const dialog = new frappe.ui.Dialog({
		title: __("Upload receipt"),
		fields: [{ fieldtype: "HTML", fieldname: "file_input" }],
		primary_action_label: __("Upload"),
		primary_action: () => {
			const file = input.files[0];
			if (!file) {
				message.textContent = __("Choose a file to upload");
				input.focus();
				return;
			}
			erpnext.accounts
				.upload_receipt(transaction, file)
				.then(() => {
					dialog.hide();
					frappe.show_alert({
						message: __("Thank you, the receipt was sent."),
						indicator: "green",
					});
					on_done?.();
				})
				.catch(() => {
					message.textContent = __("The receipt could not be sent. Check the file type and size.");
				});
		},
	});

	const wrapper = dialog.fields_dict.file_input.$wrapper[0];
	const label = document.createElement("label");
	label.htmlFor = "receipt-file-input";
	label.textContent = __("Receipt (PDF or image)");
	const input = document.createElement("input");
	input.type = "file";
	input.id = "receipt-file-input";
	input.accept = RECEIPT_ACCEPT;
	input.className = "form-control";
	const message = document.createElement("p");
	message.setAttribute("role", "status");
	message.className = "text-muted";
	wrapper.append(label, input, message);
	input.setAttribute("aria-describedby", "receipt-upload-message");
	message.id = "receipt-upload-message";

	dialog.show();
	input.focus();
};
