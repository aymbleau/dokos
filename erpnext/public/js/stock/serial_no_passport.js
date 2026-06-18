// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
// As-built serial passport: shows the components (with serial/batch numbers) actually
// consumed to manufacture this serialized item, in a printable dialog.
frappe.ui.form.on("Serial No", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}

		frm.add_custom_button(__("As-Built Passport"), () => {
			frappe.call({
				method: "erpnext.stock.doctype.serial_no.serial_no_dokos.get_serial_passport",
				args: { serial_no: frm.doc.name },
				freeze: true,
				callback(r) {
					if (r.message) {
						erpnext.show_serial_passport(r.message);
					}
				},
			});
		});
	},
});

erpnext.show_serial_passport = function (passport) {
	if (!passport.components.length) {
		frappe.msgprint(
			__("No as-built components found for {0}. Is it a manufactured serialized item?", [
				passport.serial_no,
			])
		);
		return;
	}

	const rows = passport.components
		.map(
			(c) => `<tr>
				<td>${frappe.utils.escape_html(c.item_code || "")}</td>
				<td>${frappe.utils.escape_html(c.item_name || "")}</td>
				<td>${frappe.utils.escape_html(c.serial_no || "")}</td>
				<td>${frappe.utils.escape_html(c.batch_no || "")}</td>
				<td class="text-right">${format_number(c.qty)}</td>
			</tr>`
		)
		.join("");

	const html = `
		<div class="serial-passport">
			<p>
				<strong>${__("Item")}:</strong> ${frappe.utils.escape_html(passport.item_name || passport.item_code)}
				(${frappe.utils.escape_html(passport.serial_no)})<br>
				<strong>${__("Work Order")}:</strong> ${frappe.utils.escape_html(passport.work_order || "-")}
				&nbsp; <strong>${__("Manufactured On")}:</strong> ${frappe.utils.escape_html(passport.manufactured_on || "-")}
			</p>
			<table class="table table-bordered">
				<thead><tr>
					<th>${__("Component")}</th>
					<th>${__("Name")}</th>
					<th>${__("Serial No")}</th>
					<th>${__("Batch No")}</th>
					<th class="text-right">${__("Qty")}</th>
				</tr></thead>
				<tbody>${rows}</tbody>
			</table>
		</div>`;

	const dialog = new frappe.ui.Dialog({
		title: __("As-Built Passport"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "passport", options: html }],
		primary_action_label: __("Print"),
		primary_action() {
			// Build the print window via DOM APIs (no document.write); content is pre-escaped.
			const w = window.open("", "_blank");
			w.document.title = passport.serial_no;
			const container = w.document.createElement("div");
			container.innerHTML = html;
			w.document.body.appendChild(container);
			w.focus();
			w.print();
		},
	});
	dialog.show();
};
