frappe.provide("frappe.ury.price_hike_review");

(() => {
	function escape(value) {
		return frappe.utils.escape_html(value == null ? "" : String(value));
	}

	function money(value, currency) {
		return escape(format_currency(Number(value) || 0, currency));
	}

	function percentage(value) {
		return `${escape(format_number(Number(value) || 0, null, 2))}%`;
	}

	function parse_comparisons(details) {
		if (Array.isArray(details)) return details;
		if (!details) return [];
		try {
			const parsed = JSON.parse(details);
			return Array.isArray(parsed) ? parsed : [];
		} catch (error) {
			return [];
		}
	}

	function limit_status(limit) {
		const crossed = [];
		if (limit.amount_crossed) crossed.push(__("Amount crossed"));
		if (limit.percentage_crossed) crossed.push(__("Percentage crossed"));
		if (!crossed.length) return `<span class="text-muted">${__("Within limit")}</span>`;
		return `<span class="text-warning"><strong>${escape(crossed.join(", "))}</strong></span>`;
	}

	function limits_html(row, currency) {
		if (!row.warning_limits && !(row.approval_limits || []).length) return "";
		const warning = row.warning_limits
			? `<p class="text-muted">${__("Warning when increase is over {0} or {1}.", [
					money(row.warning_limits.price_limit, currency),
					percentage(row.warning_limits.percentage_limit),
				])}</p>`
			: "";
		const limits = (row.approval_limits || [])
			.map(
				(limit) => `<tr>
					<td>${__("Level {0}", [escape(limit.level)])}</td>
					<td class="text-right">&gt; ${money(limit.price_limit, currency)}</td>
					<td class="text-right">&gt; ${percentage(limit.percentage_limit)}</td>
					<td>${limit_status(limit)}</td>
				</tr>`
			)
			.join("");
		return `<details class="mt-2">
			<summary>${__("Configured limits and trigger details")}</summary>
			${warning}
			<div class="table-responsive">
				<table class="table table-bordered table-sm">
					<thead><tr>
						<th>${__("Authority")}</th>
						<th class="text-right">${__("Amount Limit")}</th>
						<th class="text-right">${__("Percentage Limit")}</th>
						<th>${__("Evaluation")}</th>
					</tr></thead>
					<tbody>${limits}</tbody>
				</table>
			</div>
		</details>`;
	}

	function comparison_html(comparisons) {
		if (!comparisons.length) {
			return `<div class="alert alert-warning">${__(
				"No price comparison snapshot is available. Save the source document again before approving."
			)}</div>`;
		}
		return comparisons
			.map((row) => {
				const currency = row.currency || __("Company Currency");
				const item = row.item_name
					? `<strong>${escape(row.item_code)}</strong><br><span class="text-muted">${escape(row.item_name)}</span>`
					: `<strong>${escape(row.item_code)}</strong>`;
				const reference_source =
					row.reference_source === "Last Purchase Rate"
						? __("Last Purchase Rate")
						: `${__("Price List")}: ${row.price_list || ""}`;
				const inherited = row.inherited_from
					? `<span class="badge badge-info" title="${__("Approval inherited from source document")}">${__("Inherited from {0} {1}", [
							escape(row.inherited_from.source_doctype || ""),
							escape(row.inherited_from.source_document || ""),
						])}</span>`
					: "";
				return `<div class="mb-4" data-item-code="${escape(row.item_code)}">
					<div class="d-flex justify-content-between align-items-center mb-1">
						<h6 class="mb-0">${item}</h6>
						${inherited}
					</div>
					<div class="table-responsive">
						<table class="table table-bordered table-sm ury-price-hike-comparison">
							<thead><tr>
								<th class="text-right" style="white-space: nowrap;">${__("Quantity")}</th>
								<th class="text-right" style="white-space: nowrap;">${__("Reference Rate")}</th>
								<th class="text-right" style="white-space: nowrap;">${__("Reference Source")}</th>
								<th class="text-right" style="white-space: nowrap;">${__("Purchase Rate")}</th>
								<th class="text-right" style="white-space: nowrap; min-width: 90px;">${__("Increase")}</th>
								<th class="text-right" style="white-space: nowrap; min-width: 90px;">${__("Increase %")}</th>
								<th>${__("Required Authority")}</th>
							</tr></thead>
							<tbody><tr>
								<td class="text-right" style="white-space: nowrap;">${escape(format_number(row.quantity || 0))} ${escape(row.uom)}</td>
								<td class="text-right" style="white-space: nowrap;">${money(row.reference_rate, currency)}</td>
								<td class="text-right" style="white-space: nowrap;"><small class="text-muted">${escape(reference_source)}</small></td>
								<td class="text-right" style="white-space: nowrap;"><strong>${money(row.rate, currency)}</strong></td>
								<td class="text-right text-warning" style="white-space: nowrap;"><strong>+${money(row.difference, currency)}</strong></td>
								<td class="text-right text-warning" style="white-space: nowrap;"><strong>+${percentage(row.percentage)}</strong></td>
								<td>${__("Level {0}", [escape(row.approval_level)])}</td>
							</tr></tbody>
						</table>
					</div>
					${limits_html(row, currency)}
				</div>`;
			})
			.join("");
	}

	function show({ request, details, document_name, branch, on_approve }) {
		const comparisons = parse_comparisons(details || request.price_comparisons);
		const approver = request.approver_role || request.approver_user || __("Not configured");
		const can_approve = typeof on_approve === "function";
		const dialog = new frappe.ui.Dialog({
			title: __("Review Purchase Price Hike"),
			size: "large",
			fields: [{ fieldname: "comparison", fieldtype: "HTML" }],
			primary_action_label: __("Approve Price Hike"),
			primary_action() {
				dialog.hide();
				on_approve();
			},
		});
		const branch_tag = branch
			? `<span class="badge badge-light ml-2 align-middle">${__("Branch")}: ${escape(branch)}</span>`
			: "";
		const heading = `<div class="alert alert-warning">
			<div class="d-flex flex-wrap align-items-center">
				<strong class="mr-2">${__("Level {0} approval: {1}", [escape(request.current_level), escape(approver)])}</strong>
				${branch_tag}
			</div>
			<div class="mt-1 text-muted small">${escape(document_name || request.reference_name)}</div>
		</div>
		<p class="text-muted">${__(
			"Only items requiring price approval are shown. Reference uses the saved Last Purchase Rate when available, otherwise the buying Price List. Currency and UOM conversion are applied."
		)}</p>`;
		dialog.fields_dict.comparison.$wrapper.html(
			`${heading}<div data-testid="ury-price-hike-review">${comparison_html(comparisons)}</div>
			<p class="text-muted"><small>${__(
				"Crossing either the amount or percentage limit is evaluated. Any later rate change must be reviewed again before submission."
			)}</small></p>`
		);
		dialog.show();
		if (!can_approve) {
			dialog.get_primary_btn().hide();
		} else if (!comparisons.length) {
			dialog.get_primary_btn().prop("disabled", true);
		}
		return dialog;
	}

	frappe.ury.price_hike_review = { show, comparison_html, parse_comparisons };
})();
