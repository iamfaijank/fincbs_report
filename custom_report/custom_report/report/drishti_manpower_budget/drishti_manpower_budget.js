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
};
