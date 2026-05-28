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
	}

	_buildHTML(jobCards) {
		const doc = this.doc;
		const produced = flt(doc.produced_qty);
		const qty = flt(doc.qty);
		const transferred = flt(doc.material_transferred_for_manufacturing);
		const progressPct = qty > 0 ? Math.min(100, Math.round((produced / qty) * 100)) : 0;
		const statusClass = this._statusClass(doc.status);

		const materialsHtml = this._buildMaterialsHTML(doc);
		const jobCardsHtml = this._buildJobCardsHTML(jobCards);
		const actionsHtml = this._buildActionsHTML(doc, transferred, produced);

		return `
<div class="wo-operator-dashboard">

	<div class="wo-card">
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
			<span class="indicator-pill ${statusClass}">${frappe.utils.escape_html(doc.status)}</span>
		</div>

		<div class="wo-progress-header">
			<span class="wo-progress-label">${__("Production Progress")}</span>
			<span class="wo-progress-value">${produced} / ${qty} ${frappe.utils.escape_html(doc.stock_uom || "")}</span>
		</div>
		${this._progressBar(produced, qty, "var(--surface-blue-3)")}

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
				const pct = req > 0 ? Math.min(100, Math.round((trans / req) * 100)) : 0;
				const fillColor =
					pct >= 100
						? "var(--surface-green-3)"
						: pct > 0
						? "var(--surface-amber-3)"
						: "var(--surface-gray-4)";
				return `
			<div class="wo-material-row">
				<div class="wo-material-name">
					${frappe.utils.escape_html(item.item_name || item.item_code)}
					<span class="wo-material-code">${frappe.utils.escape_html(item.item_code)}</span>
				</div>
				<div class="wo-material-qty">${req} ${__("req")}</div>
				<div>${this._progressBar(trans, req, fillColor)}</div>
				<div class="wo-material-ratio">${trans} / ${req}</div>
			</div>`;
			})
			.join("");

		return `
	<div class="wo-card">
		<div class="wo-section-header">
			<h4 class="wo-section-title">${__("Raw Materials")}</h4>
			${
				showTransferBtn
					? `<div class="btn-group wo-transfer-group">
						<button class="btn btn-sm btn-primary wo-transfer-btn">${__("Transfer Materials")}</button>
						<button class="btn btn-sm btn-primary dropdown-toggle dropdown-toggle-split wo-transfer-toggle"
							data-toggle="dropdown" aria-haspopup="true" aria-expanded="false">
						</button>
						<div class="dropdown-menu dropdown-menu-right">
							<a class="dropdown-item wo-transfer-manual-btn" href="#">
								${__("Open Stock Entry to Complete Manually")}
							</a>
						</div>
					</div>`
					: ""
			}
		</div>
		<div>${rows}</div>
	</div>`;
	}

	_buildJobCardsHTML(jobCards) {
		if (!jobCards.length) {
			return `
		<div class="wo-card">
			<h4 class="wo-section-title">${__("Job Cards")}</h4>
			<p class="wo-empty">${__("No job cards yet.")}</p>
		</div>`;
		}

		const isJobCardTransfer = this.doc.transfer_material_against === "Job Card";

		const cards = jobCards
			.map((jc) => {
				const statusClass = this._statusClass(jc.status);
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
				const fillColor =
					done >= forQty && forQty > 0
						? "var(--surface-green-3)"
						: done > 0
						? "var(--surface-amber-3)"
						: "var(--surface-gray-4)";

				const jcItems = (this._itemsByJc || {})[jc.name] || [];
				const itemsHtml =
					isJobCardTransfer && !jc.skip_material_transfer && jcItems.length
						? this._buildJobCardItemsHTML(jcItems)
						: "";

				return `
			<div class="wo-job-card">
				<div class="wo-job-card-header">
					<div class="wo-job-card-title" title="${frappe.utils.escape_html(jc.operation)}">
						${frappe.utils.escape_html(jc.operation)}
					</div>
					<span class="indicator-pill ${statusClass}" style="flex-shrink:0;">
						${frappe.utils.escape_html(jc.status)}
					</span>
				</div>
				${jc.workstation ? `<div class="wo-job-card-ws">${frappe.utils.escape_html(jc.workstation)}</div>` : ""}

				<div>
					<div class="wo-job-card-qty-row">
						<span>${__("Qty")}</span>
						<span class="wo-job-card-qty-value">${done} / ${forQty}</span>
					</div>
					${this._progressBar(done, forQty, fillColor)}
				</div>

				${itemsHtml}

				<div class="wo-job-card-time">⏱ ${timeActual} / ${timePlanned} ${__("min")}</div>

				<div class="wo-job-card-actions">
					<a href="/app/job-card/${encodeURIComponent(jc.name)}" target="_blank"
						class="btn btn-sm btn-default" style="flex:1; text-align:center;">
						${__("View")} ↗
					</a>
					${
						canTransfer
							? `<div class="btn-group" style="flex:1;">
								<button class="btn btn-sm btn-primary btn-transfer-jc"
									data-jc="${frappe.utils.escape_html(jc.name)}" style="flex:1;">
									↑ ${__("Transfer")}
								</button>
								<button class="btn btn-sm btn-primary dropdown-toggle dropdown-toggle-split btn-transfer-jc-toggle"
									data-toggle="dropdown" aria-haspopup="true" aria-expanded="false">
								</button>
								<div class="dropdown-menu dropdown-menu-right">
									<a class="dropdown-item btn-transfer-jc-manual" href="#"
										data-jc="${frappe.utils.escape_html(jc.name)}">
										${__("Open Stock Entry to Complete Manually")}
									</a>
								</div>
							</div>`
							: ""
					}
					${
						canComplete
							? `<button class="btn btn-sm btn-success btn-complete-jc"
							data-jc="${frappe.utils.escape_html(jc.name)}" data-qty="${forQty}" data-time="${timeActual}"
							style="flex:1;">
							✓ ${__("Complete")}
						</button>`
							: ""
					}
				</div>
			</div>`;
			})
			.join("");

		return `
	<div class="wo-card">
		<h4 class="wo-section-title">${__("Job Cards")}</h4>
		<div class="wo-job-cards-grid">${cards}</div>
	</div>`;
	}

	_buildJobCardItemsHTML(items) {
		const rows = items
			.map((item) => {
				const req = flt(item.required_qty);
				const trans = flt(item.transferred_qty);
				const fillColor =
					req > 0 && trans >= req
						? "var(--surface-green-3)"
						: trans > 0
						? "var(--surface-amber-3)"
						: "var(--surface-gray-4)";
				return `
				<div class="wo-jc-material-item">
					<div class="wo-jc-material-name">
						${frappe.utils.escape_html(item.item_name || item.item_code)}
						<span class="wo-material-code">${frappe.utils.escape_html(item.item_code)}</span>
					</div>
					<div class="wo-jc-material-bar">
						${this._progressBar(trans, req, fillColor)}
						<span class="wo-jc-material-ratio">${trans} / ${req}</span>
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

		return `
	<div class="wo-actions-footer">
		<div class="btn-group wo-finish-group">
			<button class="btn btn-primary wo-finish-btn">
				${__("Create Finished Goods")} →
			</button>
			<button class="btn btn-primary dropdown-toggle dropdown-toggle-split wo-finish-toggle"
				data-toggle="dropdown" aria-haspopup="true" aria-expanded="false">
			</button>
			<div class="dropdown-menu dropdown-menu-right">
				<a class="dropdown-item wo-finish-manual-btn" href="#">
					${__("Open Stock Entry to Complete Manually")}
				</a>
			</div>
		</div>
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
			const totalTimeInMins = flt(btn.data("time"));
			this._openCompleteDialog(jcName, forQty, totalTimeInMins);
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

	_openCompleteDialog(jcName, forQty, totalTimeInMins) {
		const alreadySpent = flt(totalTimeInMins, 2);
		const timeInfoHTML = `
			<div style="padding: 8px 12px; margin-bottom: 4px; background: var(--alert-bg-warning, #fff8e1);
				border-left: 3px solid var(--yellow-400, #ffc107); border-radius: 4px; font-size: 13px;">
				${
					alreadySpent > 0
						? `⏱ ${__("Already recorded for this job card")}: <strong>${alreadySpent} ${__(
								"min"
						  )}</strong><br>
						   <span style="color: var(--text-muted);">${__(
								"The duration you enter below will be added to this total."
							)}</span>`
						: `⏱ ${__("No time recorded yet for this job card.")}<br>
						   <span style="color: var(--text-muted);">${__("Enter the duration to record for this session.")}</span>`
				}
			</div>`;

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
					label: __("Additional Time (minutes)"),
					fieldname: "time_in_mins",
					reqd: 0,
					description:
						alreadySpent > 0
							? __("Adds to the {0} min already recorded", [alreadySpent])
							: __("Duration of this session"),
				},
			],
			(data) => {
				if (flt(data.completed_qty) <= 0) {
					frappe.throw(__("Quantity must be greater than 0"));
					return;
				}
				this._submitCompletion(jcName, data.completed_qty, data.time_in_mins);
			},
			__("Complete Job Card"),
			__("Submit")
		);
	}

	async _submitCompletion(jcName, completedQty, timeInMins) {
		frappe.show_progress(__("Completing Job Card…"), 0, 100, __("Please wait"));
		try {
			await frappe.call({
				method: "erpnext.manufacturing.doctype.job_card.job_card.quick_complete_job_card",
				args: {
					job_card: jcName,
					completed_qty: completedQty,
					time_in_mins: timeInMins || 0,
					end_time: frappe.datetime.now_datetime(),
				},
				freeze: false,
			});
			await this.frm.reload_doc();
			await this.render();
		} catch (e) {
			frappe.msgprint(__("Error completing job card: {0}", [e.message]));
		} finally {
			frappe.hide_progress();
		}
	}

	async _transferJobCardMaterialsInBackground(jcName) {
		frappe.show_progress(__("Transferring Materials…"), 0, 100, __("Please wait"));
		try {
			const name = await frappe.xcall(
				"erpnext.manufacturing.doctype.job_card.job_card.quick_transfer_job_card_materials",
				{ job_card: jcName }
			);
			frappe.show_alert({
				message: __("Materials transferred: {0}", [name]),
				indicator: "green",
			});
			await this.frm.reload_doc();
			await this.render();
		} catch (e) {
			frappe.msgprint(__("Error transferring materials: {0}", [e.message]));
		} finally {
			frappe.hide_progress();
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
			.then(async (data) => {
				frappe.show_progress(__("Transferring Materials…"), 0, 100, __("Please wait"));
				try {
					const name = await frappe.xcall(
						"erpnext.manufacturing.doctype.work_order.work_order.quick_transfer_raw_materials",
						{ work_order_id: this.doc.name, qty: data.qty }
					);
					frappe.show_alert({
						message: __("Materials transferred: {0}", [name]),
						indicator: "green",
					});
					await this.frm.reload_doc();
					await this.render();
				} catch (e) {
					frappe.msgprint(__("Error transferring materials: {0}", [e.message]));
				} finally {
					frappe.hide_progress();
				}
			});
	}

	_transferMaterialsManually() {
		erpnext.work_order.make_se(this.frm, "Material Transfer for Manufacture");
	}

	_createFinishedGoodsInBackground() {
		erpnext.work_order.show_prompt_for_qty_input(this.frm, "Manufacture").then(async (data) => {
			frappe.show_progress(__("Creating Finished Goods…"), 0, 100, __("Please wait"));
			try {
				const name = await frappe.xcall(
					"erpnext.manufacturing.doctype.work_order.work_order.quick_create_finished_goods",
					{ work_order_id: this.doc.name, qty: data.qty }
				);
				frappe.show_alert({
					message: __("Finished goods entry created: {0}", [name]),
					indicator: "green",
				});
				await this.frm.reload_doc();
				await this.render();
			} catch (e) {
				frappe.msgprint(__("Error creating finished goods: {0}", [e.message]));
			} finally {
				frappe.hide_progress();
			}
		});
	}

	_createFinishedGoodsManually() {
		erpnext.work_order.make_se(this.frm, "Manufacture");
	}

	_statusClass(status) {
		const map = {
			Open: "blue",
			"Work In Progress": "orange",
			"Material Transferred": "purple",
			"In Process": "orange",
			Completed: "green",
			Cancelled: "red",
			Stopped: "red",
			Draft: "gray",
			"Not Started": "gray",
		};
		return map[status] || "gray";
	}

	_progressBar(value, total, fillColor) {
		const pct = total > 0 ? Math.min(100, Math.round((flt(value) / flt(total)) * 100)) : 0;
		return `
		<div class="wo-progress-track">
			<div class="wo-progress-fill" style="background:${fillColor}; width:${pct}%;"></div>
		</div>`;
	}
};
