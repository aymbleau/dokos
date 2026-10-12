frappe.provide("erpnext.manufacturing");

erpnext.manufacturing.WorkOrderOperatorDashboard = class WorkOrderOperatorDashboard {
	constructor(frm) {
		this.frm = frm;
		this.doc = frm.doc;
	}

	async render() {
		this.doc = this.frm.doc;
		const jobCards = await this._fetchJobCards();
		this._itemsByJc = await this._fetchJobCardItems(jobCards);
		this._renderHTML(jobCards);
		this._bindEvents(jobCards);
	}

	async _fetchJobCards() {
		const r = await frappe.call({
			method: "frappe.client.get_list",
			args: {
				doctype: "Job Card",
				filters: { work_order: this.doc.name },
				fields: [
					"name",
					"operation",
					"workstation",
					"status",
					"for_quantity",
					"total_completed_qty",
					"time_required",
					"total_time_in_mins",
					"transferred_qty",
					"skip_material_transfer",
				],
				order_by: "creation asc",
				limit: 200,
			},
			freeze: false,
		});
		return r.message || [];
	}

	async _fetchJobCardItems(jobCards) {
		if (!jobCards.length) return {};
		const r = await frappe.call({
			method: "erpnext.manufacturing.doctype.job_card.job_card.get_job_card_items_for_operator_dashboard",
			args: { work_order: this.doc.name },
			freeze: false,
		});
		const items = r.message || [];
		const byJc = {};
		for (const item of items) {
			if (!byJc[item.parent]) byJc[item.parent] = [];
			byJc[item.parent].push(item);
		}
		return byJc;
	}

	_renderHTML(jobCards) {
		const wrapper = $(this.frm.fields_dict.operator_dashboard_html.wrapper);
		wrapper.html(this._buildHTML(jobCards));
		// @dokos: Espresso empty state (element form, so it is mounted after the markup)
		wrapper
			.find(".wo-jc-empty")
			.append(erpnext.dokos.ui.empty_state({ icon: "inbox", title: __("No job cards yet.") }));
	}

	_buildHTML(jobCards) {
		const doc = this.doc;
		const produced = flt(doc.produced_qty);
		const qty = flt(doc.qty);
		const transferred = flt(doc.material_transferred_for_manufacturing);
		const progressPct = qty > 0 ? Math.min(100, Math.round((produced / qty) * 100)) : 0;

		const materialsHtml = this._buildMaterialsHTML(doc);
		const jobCardsHtml = this._buildJobCardsHTML(jobCards);
		const actionsHtml = this._buildActionsHTML(doc, transferred, produced);

		// @dokos: dk-card, façade status pill and progress bar
		return `
<div class="wo-operator-dashboard">

	<div class="wo-card dk-card">
		<div class="wo-header-row">
			<div>
				<div class="wo-title">${frappe.utils.escape_html(doc.item_name || doc.production_item)}</div>
				<div class="wo-meta">
					${frappe.utils.escape_html(doc.production_item)}
					${doc.bom_no ? ` &nbsp;·&nbsp; BOM: ${frappe.utils.escape_html(doc.bom_no)}` : ""}
					${
						doc.planned_start_date
							? ` &nbsp;·&nbsp; ${frappe.format(doc.planned_start_date, { fieldtype: "Date" })}`
							: ""
					}
					${doc.planned_end_date ? ` → ${frappe.format(doc.planned_end_date, { fieldtype: "Date" })}` : ""}
				</div>
			</div>
			${this._statusPill(doc.status)}
		</div>

		<div class="wo-progress-header">
			<span class="wo-progress-label">${__("Production Progress")}</span>
			<span class="wo-progress-value">${produced} / ${qty} ${frappe.utils.escape_html(doc.stock_uom || "")}</span>
		</div>
		${this._progressBar(produced, qty, produced >= qty && qty > 0 ? "green" : "blue")}

		<div class="wo-progress-stats">
			<span><strong>${transferred}</strong> / ${qty} ${__("transferred")}</span>
			<span><strong>${progressPct}%</strong> ${__("complete")}</span>
		</div>
	</div>

	${materialsHtml}
	${jobCardsHtml}
	${actionsHtml}

</div>`;
	}

	_buildMaterialsHTML(doc) {
		if (!doc.required_items || !doc.required_items.length) return "";

		const showTransferBtn =
			doc.docstatus === 1 &&
			flt(doc.material_transferred_for_manufacturing) < flt(doc.qty) &&
			!doc.skip_transfer &&
			doc.transfer_material_against !== "Job Card";

		const rows = doc.required_items
			.map((item) => {
				const req = flt(item.required_qty);
				const trans = flt(item.transferred_qty);
				return `
			<div class="wo-material-row">
				<div class="wo-material-name">
					${frappe.utils.escape_html(item.item_name || item.item_code)}
					<span class="wo-material-code">${frappe.utils.escape_html(item.item_code)}</span>
				</div>
				<div class="wo-material-qty">${__("{0} required", [this._qty(req)])}</div>
				<div>${this._progressBar(trans, req, this._fillTone(trans, req))}</div>
				<div class="wo-material-ratio dk-num">${this._qty(trans)} / ${this._qty(req)}</div>
			</div>`;
			})
			.join("");

		// @dokos: dk-card + dk-sh section header, façade split button
		return `
	<div class="wo-card dk-card">
		<div class="wo-section-header dk-sh">
			<h4 class="wo-section-title dk-sh__title">${__("Raw Materials")}</h4>
			${
				showTransferBtn
					? `<span class="dk-sh__actions">${this._splitButton({
							label: __("Transfer Materials"),
							variant: "solid",
							css_class: "wo-transfer-btn",
							toggle_class: "wo-transfer-toggle",
							group_class: "wo-transfer-group",
							menu_item: `<a class="dropdown-item wo-transfer-manual-btn" href="#">
								${__("Open Stock Entry to Complete Manually")}
							</a>`,
					  })}</span>`
					: ""
			}
		</div>
		<div>${rows}</div>
	</div>`;
	}

	_buildJobCardsHTML(jobCards) {
		// @dokos: the empty state is mounted into .wo-jc-empty by _renderHTML
		if (!jobCards.length) {
			return `
		<div class="wo-card dk-card">
			<div class="dk-sh"><h4 class="wo-section-title dk-sh__title">${__("Job Cards")}</h4></div>
			<div class="wo-jc-empty"></div>
		</div>`;
		}

		const isJobCardTransfer = this.doc.transfer_material_against === "Job Card";

		const cards = jobCards
			.map((jc) => {
				const done = flt(jc.total_completed_qty);
				const forQty = flt(jc.for_quantity);
				const timeActual = flt(jc.total_time_in_mins, 2);
				const timePlanned = flt(jc.time_required);
				const isActive = !["Completed", "Cancelled"].includes(jc.status);
				const canComplete = this.doc.docstatus === 1 && isActive;
				const canTransfer =
					this.doc.docstatus === 1 &&
					isJobCardTransfer &&
					isActive &&
					!jc.skip_material_transfer &&
					flt(jc.transferred_qty) < flt(jc.for_quantity);
				const jcItems = (this._itemsByJc || {})[jc.name] || [];
				const itemsHtml =
					isJobCardTransfer && !jc.skip_material_transfer && jcItems.length
						? this._buildJobCardItemsHTML(jcItems)
						: "";

				// @dokos: façade pill, progress and buttons; "Complete" is the card's only solid CTA
				return `
			<div class="wo-job-card">
				<div class="wo-job-card-header">
					<div class="wo-job-card-title" title="${frappe.utils.escape_html(jc.operation)}">
						${frappe.utils.escape_html(jc.operation)}
					</div>
					${this._statusPill(jc.status, "wo-job-card-status")}
				</div>
				${jc.workstation ? `<div class="wo-job-card-ws">${frappe.utils.escape_html(jc.workstation)}</div>` : ""}

				<div>
					<div class="wo-job-card-qty-row">
						<span>${__("Qty")}</span>
						<span class="wo-job-card-qty-value dk-num">${done} / ${forQty}</span>
					</div>
					${this._progressBar(done, forQty, this._fillTone(done, forQty))}
				</div>

				${itemsHtml}

				<div class="wo-job-card-time dk-num">
					${frappe.utils.icon("clock", "xs")} ${timeActual} / ${timePlanned} ${__("min")}
				</div>

				<div class="wo-job-card-actions">
					${erpnext.dokos.ui.link_button.html({
						label: __("View"),
						icon_right: "external-link",
						href: `/app/job-card/${encodeURIComponent(jc.name)}`,
						new_tab: true,
						css_class: "wo-jc-view",
					})}
					${
						canTransfer
							? this._splitButton({
									label: __("Transfer"),
									icon: "arrow-up",
									css_class: "btn-transfer-jc",
									toggle_class: "btn-transfer-jc-toggle",
									attrs: { "data-jc": jc.name },
									menu_item: `<a class="dropdown-item btn-transfer-jc-manual" href="#"
										data-jc="${frappe.utils.escape_html(jc.name)}">
										${__("Open Stock Entry to Complete Manually")}
									</a>`,
							  })
							: ""
					}
					${
						canComplete
							? erpnext.dokos.ui.button.html({
									label: __("Complete"),
									icon: "check",
									variant: "solid",
									css_class: "btn-complete-jc",
									attrs: {
										"data-jc": jc.name,
										"data-qty": forQty,
									},
							  })
							: ""
					}
				</div>
			</div>`;
			})
			.join("");

		return `
	<div class="wo-card dk-card">
		<div class="dk-sh"><h4 class="wo-section-title dk-sh__title">${__("Job Cards")}</h4></div>
		<div class="wo-job-cards-grid">${cards}</div>
	</div>`;
	}

	_buildJobCardItemsHTML(items) {
		const rows = items
			.map((item) => {
				const req = flt(item.required_qty);
				const trans = flt(item.transferred_qty);
				return `
				<div class="wo-jc-material-item">
					<div class="wo-jc-material-name">
						${frappe.utils.escape_html(item.item_name || item.item_code)}
						<span class="wo-material-code">${frappe.utils.escape_html(item.item_code)}</span>
					</div>
					<div class="wo-jc-material-bar">
						${this._progressBar(trans, req, this._fillTone(trans, req))}
						<span class="wo-jc-material-ratio dk-num">${this._qty(trans)} / ${this._qty(req)}</span>
					</div>
				</div>`;
			})
			.join("");
		return `<div class="wo-jc-materials">${rows}</div>`;
	}

	_buildActionsHTML(doc, transferred, produced) {
		const canFinish =
			doc.docstatus === 1 && (produced < transferred || (doc.skip_transfer && produced < flt(doc.qty)));
		if (!canFinish) return "";

		// @dokos: façade split button
		return `
	<div class="wo-actions-footer">
		${this._splitButton({
			label: __("Create Finished Goods"),
			icon_right: "arrow-right",
			variant: "solid",
			size: "md",
			css_class: "wo-finish-btn",
			toggle_class: "wo-finish-toggle",
			group_class: "wo-finish-group",
			menu_item: `<a class="dropdown-item wo-finish-manual-btn" href="#">
				${__("Open Stock Entry to Complete Manually")}
			</a>`,
		})}
	</div>`;
	}

	_bindEvents(jobCards) {
		const frm = this.frm;
		const wrapper = $(frm.fields_dict.operator_dashboard_html.wrapper);

		wrapper.find(".wo-transfer-btn").on("click", () => this._transferMaterialsInBackground());
		wrapper.find(".wo-transfer-manual-btn").on("click", (e) => {
			e.preventDefault();
			this._transferMaterialsManually();
		});
		wrapper.find(".wo-finish-btn").on("click", () => this._createFinishedGoodsInBackground());
		wrapper.find(".wo-finish-manual-btn").on("click", (e) => {
			e.preventDefault();
			this._createFinishedGoodsManually();
		});

		wrapper.find(".btn-complete-jc").on("click", (e) => {
			const btn = $(e.currentTarget);
			const jcName = btn.data("jc");
			const forQty = flt(btn.data("qty"));
			this._openCompleteDialog(jcName, forQty);
		});

		wrapper.find(".btn-transfer-jc").on("click", (e) => {
			const jcName = $(e.currentTarget).data("jc");
			this._transferJobCardMaterialsInBackground(jcName);
		});

		wrapper.find(".btn-transfer-jc-manual").on("click", (e) => {
			e.preventDefault();
			const jcName = $(e.currentTarget).data("jc");
			this._transferJobCardMaterialsManually(jcName);
		});
	}

	async _openCompleteDialog(jcName, forQty) {
		// @dokos: the operator enters the total time spent, so the time already recorded and a
		// running timer are read when the dialog opens
		const time = await frappe.xcall(
			"erpnext.manufacturing.doctype.job_card.job_card.get_quick_complete_time",
			{ job_card: jcName }
		);
		const recorded = flt(time.recorded, 2);
		const running = flt(time.running, 2);
		let description = __("Enter the time spent on the operation.");
		if (running > 0) {
			description = __(
				"A timer is running: {0} min so far. Enter the total time spent on the operation.",
				[running]
			);
		} else if (recorded > 0) {
			description = __(
				"Enter the total time spent on the operation, including the time already recorded."
			);
		}
		// @dokos: Espresso alert instead of a hand-styled box
		const timeInfoHTML = erpnext.dokos.ui.alert.html({
			theme: "amber",
			icon: "clock",
			title:
				recorded > 0
					? `${__("Already recorded for this job card")}: ${recorded} ${__("min")}`
					: __("No time recorded yet for this job card."),
			description,
		});

		frappe.prompt(
			[
				{
					fieldtype: "Float",
					label: __("Completed Qty"),
					fieldname: "completed_qty",
					reqd: 1,
					default: forQty,
				},
				{
					fieldtype: "HTML",
					fieldname: "time_info_html",
					options: timeInfoHTML,
				},
				{
					fieldtype: "Float",
					label: __("Actual Time (minutes)"),
					fieldname: "actual_time_in_mins",
					reqd: 0,
					default: flt(recorded + running, 2) || undefined,
					description:
						recorded > 0
							? __("Cannot be lower than the {0} min already recorded", [recorded])
							: "",
				},
			],
			(data) => {
				if (flt(data.completed_qty) <= 0) {
					frappe.throw(__("Quantity must be greater than 0"));
					return;
				}
				const hasActualTime = ![undefined, null, ""].includes(data.actual_time_in_mins);
				if (hasActualTime && flt(data.actual_time_in_mins, 2) < recorded) {
					frappe.throw(
						__("The actual time cannot be lower than the {0} min already recorded.", [recorded])
					);
					return;
				}
				this._submitCompletion(
					jcName,
					data.completed_qty,
					hasActualTime ? data.actual_time_in_mins : undefined
				);
			},
			__("Complete Job Card"),
			__("Submit")
		);
	}

	async _submitCompletion(jcName, completedQty, actualTimeInMins) {
		try {
			await frappe.call({
				method: "erpnext.manufacturing.doctype.job_card.job_card.quick_complete_job_card",
				args: {
					job_card: jcName,
					completed_qty: completedQty,
					actual_time_in_mins: actualTimeInMins,
					end_time: frappe.datetime.now_datetime(),
				},
				freeze: true,
				freeze_message: __("Completing Job Card…"),
			});
			await this.frm.reload_doc();
			await this.render();
		} catch (e) {
			frappe.msgprint(__("Error completing job card: {0}", [e.message]));
		}
	}

	async _transferJobCardMaterialsInBackground(jcName) {
		// @dokos: preview quantities to transfer vs. available stock before submitting
		this._openTransferPreview(
			{ job_card: jcName },
			() => this._submitJobCardTransfer(jcName),
			() => this._transferJobCardMaterialsManually(jcName)
		);
	}

	async _submitJobCardTransfer(jcName) {
		try {
			const name = await frappe.xcall(
				"erpnext.manufacturing.doctype.job_card.job_card.quick_transfer_job_card_materials",
				{ job_card: jcName },
				"POST",
				{ freeze: true, freeze_message: __("Transferring Materials…") }
			);
			await this._showQuickEntryOutcome(name, __("Materials transferred: {0}", [name]));
		} catch (e) {
			frappe.msgprint(__("Error transferring materials: {0}", [e.message]));
		}
	}

	async _transferJobCardMaterialsManually(jcName) {
		const se = await frappe.xcall("erpnext.manufacturing.doctype.job_card.job_card.make_stock_entry", {
			source_name: jcName,
		});
		frappe.model.sync(se);
		frappe.set_route("Form", "Stock Entry", se.name);
	}

	_transferMaterialsInBackground() {
		erpnext.work_order
			.show_prompt_for_qty_input(this.frm, "Material Transfer for Manufacture")
			.then((data) => {
				// @dokos: preview quantities to transfer vs. available stock before submitting
				this._openTransferPreview(
					{ work_order: this.doc.name, qty: data.qty },
					() => this._submitWorkOrderTransfer(data.qty),
					() => this._transferMaterialsManually()
				);
			});
	}

	async _submitWorkOrderTransfer(qty) {
		try {
			const name = await frappe.xcall(
				"erpnext.manufacturing.doctype.work_order.work_order.quick_transfer_raw_materials",
				{ work_order_id: this.doc.name, qty: qty },
				"POST",
				{ freeze: true, freeze_message: __("Transferring Materials…") }
			);
			await this._showQuickEntryOutcome(name, __("Materials transferred: {0}", [name]));
		} catch (e) {
			frappe.msgprint(__("Error transferring materials: {0}", [e.message]));
		}
	}

	_transferMaterialsManually() {
		erpnext.work_order.make_se(this.frm, "Material Transfer for Manufacture");
	}

	_createFinishedGoodsInBackground() {
		erpnext.work_order.show_prompt_for_qty_input(this.frm, "Manufacture").then(async (data) => {
			try {
				const name = await frappe.xcall(
					"erpnext.manufacturing.doctype.work_order.work_order.quick_create_finished_goods",
					{ work_order_id: this.doc.name, qty: data.qty },
					"POST",
					{ freeze: true, freeze_message: __("Creating Finished Goods…") }
				);
				await this._showQuickEntryOutcome(name, __("Finished goods entry created: {0}", [name]));
			} catch (e) {
				frappe.msgprint(__("Error creating finished goods: {0}", [e.message]));
			}
		});
	}

	async _showQuickEntryOutcome(name, successMessage) {
		// @dokos: quick actions keep the Stock Entry as a draft when stock runs short,
		// so only report success when it was actually submitted.
		const { message } = await frappe.db.get_value("Stock Entry", name, "docstatus");
		if (cint(message?.docstatus) === 1) {
			frappe.show_alert({ message: successMessage, indicator: "green" });
		} else {
			frappe.show_alert(
				{
					message: __("Stock Entry {0} was kept as a draft", [
						`<a href="/app/stock-entry/${encodeURIComponent(name)}">${frappe.utils.escape_html(
							name
						)}</a>`,
					]),
					indicator: "orange",
				},
				10
			);
		}
		await this.frm.reload_doc();
		await this.render();
	}

	async _openTransferPreview(args, onConfirm, onManual) {
		// @dokos
		const { items, pending_drafts, serial_batch_pick } = await frappe.xcall(
			"erpnext.manufacturing.utils.get_transfer_preview",
			args,
			"GET",
			{ freeze: true, freeze_message: __("Checking stock…") }
		);
		const blocking = items.filter((row) => row.shortfall > 0 && !row.negative_allowed);
		// @dokos: the submit picks these serial and batch numbers itself, or fails when it may not
		const picked = items.filter((row) => row.picks_serial_no || row.picks_batch_no);
		const cannotPick = picked.length > 0 && !serial_batch_pick.auto;

		const dialog = new frappe.ui.Dialog({
			title: __("Transfer Materials"),
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "preview_html" }],
			primary_action_label: __("Transfer"),
			primary_action: () => {
				dialog.hide();
				onConfirm();
			},
			secondary_action_label: __("Open Stock Entry to Complete Manually"),
			secondary_action: () => {
				dialog.hide();
				onManual();
			},
		});
		// @dokos: element form, so the draft-transfer alert can carry its links in a footer
		dialog.fields_dict.preview_html.$wrapper
			.empty()
			.append(
				this._buildTransferPreviewHTML(items, pending_drafts, blocking.length, serial_batch_pick)
			);
		if (blocking.length || cannotPick) {
			dialog.get_primary_btn().prop("disabled", true);
		}
		dialog.show();
	}

	_serialBatchPickRule(basedOn) {
		// @dokos: the order follows the creation of the Serial No or Batch, not the receipt date
		return (
			{
				LIFO: __("most recently created first"),
				Expiry: __("earliest expiry date first"),
			}[basedOn] || __("oldest created first")
		);
	}

	_serialBatchPickPill(row, pick) {
		if (!row.picks_serial_no && !row.picks_batch_no) return "";
		let label = __("Batch picked automatically");
		if (!pick.auto) {
			label = __("Serial or batch number to select");
		} else if (row.picks_serial_no) {
			label = __("Serial No picked automatically");
		}
		return erpnext.dokos.ui.pill.html({ label, theme: pick.auto ? "amber" : "red" });
	}

	_buildTransferPreviewHTML(items, pendingDrafts, blockingCount, pick) {
		const esc = frappe.utils.escape_html;
		const fmt = (value) => flt(value, 3);
		const draftLinks = pendingDrafts
			.map((name) => `<a href="/app/stock-entry/${encodeURIComponent(name)}">${esc(name)}</a>`)
			.join(", ");

		const rows = items
			.map((row) => {
				const short = row.shortfall > 0;
				const status = !short
					? ""
					: row.negative_allowed
					? erpnext.dokos.ui.pill.html({ label: __("Negative stock allowed"), theme: "amber" })
					: erpnext.dokos.ui.pill.html({ label: __("Insufficient stock"), theme: "red" });
				const pickPill = this._serialBatchPickPill(row, pick);
				return `
				<tr${short ? ' class="wo-row-short"' : ""}>
					<td>
						${esc(row.item_name || row.item_code)}
						<div class="dk-muted">${esc(row.item_code)}</div>
					</td>
					<td>${esc(row.s_warehouse)}</td>
					<td class="dk-r">${fmt(row.transfer_qty)} ${esc(row.stock_uom || "")}</td>
					<td class="dk-r" title="${esc(
						__("In stock: {0} · Reserved for other documents: {1}", [
							fmt(row.actual_qty),
							fmt(row.reserved_qty),
						])
					)}">${fmt(row.available_qty)}</td>
					<td class="dk-r">${short ? `<strong>${fmt(row.shortfall)}</strong>` : "—"}</td>
					<td>${status}${status && pickPill ? " " : ""}${pickPill}</td>
				</tr>`;
			})
			.join("");

		// @dokos: Espresso alerts and dk-table; returns elements (the draft alert links live in its footer)
		const $out = $("<div>");
		if (pendingDrafts.length) {
			$out.append(
				erpnext.dokos.ui.alert({
					theme: "amber",
					title: __(
						"A draft transfer already exists: {0}. Complete it instead of creating a new one.",
						[pendingDrafts.join(", ")]
					),
					footer: $(`<div class="dk-row">${draftLinks}</div>`),
					css_class: "wo-preview-alert",
				})
			);
		}
		if (blockingCount) {
			$out.append(
				erpnext.dokos.ui.alert({
					theme: "red",
					title: __(
						"{0} item(s) lack stock in their source warehouse. Receive or move stock first, or open the Stock Entry to adjust quantities.",
						[blockingCount]
					),
					css_class: "wo-preview-alert",
				})
			);
		}
		const pickedCount = items.filter((row) => row.picks_serial_no || row.picks_batch_no).length;
		if (pickedCount) {
			$out.append(
				erpnext.dokos.ui.alert({
					theme: pick.auto ? "amber" : "red",
					title: __("{0} item(s) are tracked by serial or batch number.", [pickedCount]),
					description: pick.auto
						? __(
								"The system picks the numbers itself ({0}). Open the Stock Entry to choose them yourself.",
								[this._serialBatchPickRule(pick.based_on)]
						  )
						: __(
								"Automatic picking is disabled in Stock Settings. Open the Stock Entry to select the numbers."
						  ),
					css_class: "wo-preview-alert",
				})
			);
		}
		$out.append(`
		<div class="dk-table-wrap">
			<table class="dk-table">
				<thead>
					<tr>
						<th scope="col">${__("Item")}</th>
						<th scope="col">${__("Source Warehouse")}</th>
						<th scope="col" class="dk-r">${__("To Transfer")}</th>
						<th scope="col" class="dk-r">${__("Available")}</th>
						<th scope="col" class="dk-r">${__("Shortfall")}</th>
						<th scope="col"><span class="sr-only">${__("Status")}</span></th>
					</tr>
				</thead>
				<tbody>${
					rows ||
					`<tr class="dk-empty-row"><td colspan="6">${__("No materials to transfer")}</td></tr>`
				}</tbody>
			</table>
		</div>`);
		return $out.children();
	}

	_createFinishedGoodsManually() {
		erpnext.work_order.make_se(this.frm, "Manufacture");
	}

	// @dokos: statuses resolve through the shared map. Job Card's "Work In Progress" is not in it
	// (the Work Order spelling is "In Process"), so it is aliased here.
	_statusTheme(status) {
		return status === "Work In Progress" ? "blue" : erpnext.dokos.ui.status_theme(status);
	}

	// @dokos
	_statusPill(status, css_class) {
		return erpnext.dokos.ui.pill.html({
			label: __(status),
			theme: this._statusTheme(status),
			css_class,
		});
	}

	// @dokos: done → green, started → amber, nothing yet → gray
	// @dokos: quantities at the system float precision, without trailing zeros and in the user's
	// number format ("155,333", "932") — the raw float printed "155.333333333".
	_qty(value) {
		const precision = cint(frappe.boot.sysdefaults.float_precision) || 3;
		const rounded = flt(value, precision);
		const decimals = (String(rounded).split(".")[1] || "").length;
		return format_number(rounded, null, decimals);
	}

	_fillTone(value, total) {
		if (flt(total) > 0 && flt(value) >= flt(total)) return "green";
		return flt(value) > 0 ? "amber" : "gray";
	}

	// @dokos: façade bar coloured through a tone
	_progressBar(value, total, tone) {
		const pct = total > 0 ? Math.min(100, Math.round((flt(value) / flt(total)) * 100)) : 0;
		return erpnext.dokos.ui.progress.html({ value: pct, theme: tone });
	}

	// @dokos: façade button + chevron toggle opening a Bootstrap dropdown with one item
	_splitButton({
		label,
		icon,
		icon_right,
		variant,
		size,
		css_class,
		toggle_class,
		group_class,
		attrs,
		menu_item,
	}) {
		return `<div class="btn-group wo-split ${group_class || ""}">
			${erpnext.dokos.ui.button.html({ label, icon, icon_right, variant, size, css_class, attrs })}
			${erpnext.dokos.ui.button.html({
				icon: "chevron-down",
				variant,
				size,
				title: __("More actions"),
				css_class: toggle_class,
				attrs: { "data-toggle": "dropdown", "aria-haspopup": "true", "aria-expanded": "false" },
			})}
			<div class="dropdown-menu dropdown-menu-right">${menu_item}</div>
		</div>`;
	}
};
