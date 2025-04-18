// Copyright (c) 2025, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Booking Credit Type", {
	setup(frm) {
		frm.set_query("uom", "conversion_table", function (doc) {
			return {
				query: "bookings.bookings.doctype.venue_settings.venue_settings.get_booking_uoms",
			};
		});

		frm.set_query("item", "conversion_table", function (doc) {
			return {
				filters: {
					enable_item_booking: 1,
				},
			};
		});
	},

	refresh(frm) {
		if (!frm.conversion_rules) {
			frm.conversion_rules = new ConversionRuleTable({ frm: frm });
		}

		frm.conversion_rules.refresh()
	},

	new_rule_button(frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Add a new conversion rule for this credit type"),
			fields: [
				{
					label: __("How many credits should be used ?"),
					fieldname: "credits",
					fieldtype: "Int",
					placeholder: "1",
					required: true
				},
				{
					label: __("Against one"),
					fieldname: "uom",
					fieldtype: "Link",
					options: "UOM",
					placeholder: "Unit",
					required: true,
					get_query: function () {
						return { query: "bookings.bookings.doctype.venue_settings.venue_settings.get_booking_uoms" };
					}
				},
				{
					label: __("For this resource"),
					fieldname: "item",
					fieldtype: "Link",
					options: "Item",
					placeholder: __("20 coworking days ticket"),
					required: true,
					get_query: function () {
						return {
							filters: {
								enable_item_booking: 1,
							},
						};
					}
				}
			],
			primary_action_label: __("Add this rule"),
			primary_action: () => {
				frm.add_child("conversion_table", dialog.get_values());
				frm.conversion_rules && frm.conversion_rules.refresh();
				dialog.hide();
			}
		});
		dialog.show()
	}
});


class ConversionRuleTable {
	constructor(opts) {
		Object.assign(this, opts)
	}

	refresh() {
		this.frm.get_field("conversion_table_html").wrapper.innerHTML = ""
		this.get_table_content()
		this.frm.get_field("conversion_table_html").wrapper.appendChild(this.content)
		this.frm.refresh_fields("conversion_table_html");
	}

	get_table_content() {
		const rows_content = this.frm.doc.conversion_table.map(row => {
			const container = document.createElement("div");
			container.classList.add("mb-2", "p-3", "card", "shadow-sm", "rounded-lg", "d-flex", "flex-row", "align-items-center", "justify-content-between", "conversions-table-row");
			const credits = document.createElement("span");
			credits.innerHTML = 
				frappe.utils.icon("es-line-check") +
				"&nbsp;" +
				__("<strong>{}</strong> credit gives access to 1", [row.credits || "0"]) +
				"&nbsp;" +
				__("<strong>{}</strong> of", [__(row.uom)]) +
				"&nbsp;" +
				`<strong>${row.item}</strong>`

			container.appendChild(credits)

			const delete_button = document.createElement("div");
			delete_button.classList.add("ml-auto", "conversions-table-row-delete")
			delete_button.innerHTML = frappe.utils.icon("es-line-delete")
			delete_button.addEventListener("click", () => {
				this.frm.clear_table("conversion_table");
				const new_items = this.frm.doc.conversion_table.filter(item => item.name != row.name);
				new_items.forEach(new_item => {
					this.frm.add_child("conversion_table", new_item);
				})
				this.refresh()
			})

			container.appendChild(delete_button)

			return container
		})

		const outerContainer = document.createElement("div");
		outerContainer.classList.add("my-4");

		if (rows_content.length) {
			rows_content.forEach(r => outerContainer.appendChild(r))
		} else {
			const emptyState = document.createElement("div");
			emptyState.classList.add("my-2", "py-2", "d-flex", "empty-conversion-table");
			const emptyStateText = document.createElement("div");
			emptyStateText.classList.add("m-auto", "empty-conversion-table-text")
			emptyStateText.textContent = __("No rules added")
			emptyState.appendChild(emptyStateText)
			outerContainer.appendChild(emptyState);
		}

		this.content = outerContainer
	}
}
