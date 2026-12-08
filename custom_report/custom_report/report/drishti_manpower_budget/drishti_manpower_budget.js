// Copyright (c) 2026, atul and contributors
// For license information, please see license.txt

frappe.query_reports["Drishti Manpower budget"] = {
	filters: [
		{
			fieldname: "zone",
			label: __("Zone"),
			fieldtype: "Link",
			options: "Zone",
		},
		{
			fieldname: "sol_id",
			label: __("SOL ID"),
			fieldtype: "Data",
		},
		{
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: "Link",
			options: "Sahayog Branch",
		},
	],

	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "update_budget") {
			return `<button class="btn btn-xs btn-primary update-budget-btn" data-branch="${frappe.utils.escape_html(data.name || "")}">Update</button>`;
		}
		return value;
	},

	onload: function (report) {
		$(report.page.main).off("click", ".update-budget-btn").on("click", ".update-budget-btn", function () {
			const branch = $(this).data("branch");
			if (!branch) return;
			frappe.set_route("Form", "Sahayog Branch", branch);
		});
	},
};
