# Copyright (c) 2026, atul and contributors
# For license information, please see license.txt

import frappe


def execute(filters=None):
	filters = filters or {}

	conditions = ""
	values = {}
	if filters.get("zone"):
		conditions += " and sb.zone = %(zone)s"
		values["zone"] = filters["zone"]
	if filters.get("sol_id"):
		conditions += " and sb.sol_id = %(sol_id)s"
		values["sol_id"] = filters["sol_id"]
	if filters.get("branch"):
		conditions += " and sb.name = %(branch)s"
		values["branch"] = filters["branch"]

	branches = frappe.db.sql(
		f"""
		select sb.name, sb.branch, sb.sol_id, sb.zone
		from `tabSahayog Branch` sb
		where 1=1 {conditions}
		order by sb.zone asc, sb.branch asc, sb.sol_id asc
		""",
		values,
		as_dict=True,
	)

	names = [b.name for b in branches]
	if names:
		child_rows = frappe.get_all(
			"Budgeted Staff",
			filters={
				"parent": ["in", names],
				"parenttype": "Sahayog Branch",
				"parentfield": "budgeted_staff",
			},
			fields=["parent", "designation", "staff_budget", "idx"],
			order_by="parent asc, idx asc",
		)
	else:
		child_rows = []

	# Designations from child table first column (dynamic, in order of appearance)
	designations = []
	seen = set()
	for row in child_rows:
		designation = (row.get("designation") or "").strip()
		if designation and designation not in seen:
			seen.add(designation)
			designations.append(designation)

	columns = [
		{"label": "Branch", "fieldname": "branch", "fieldtype": "Data", "width": 180},
		{"label": "Name", "fieldname": "name", "fieldtype": "Link", "options": "Sahayog Branch", "width": 120},
		{"label": "SOL ID", "fieldname": "sol_id", "fieldtype": "Data", "width": 90},
		{"label": "Zone", "fieldname": "zone", "fieldtype": "Data", "width": 120},
	]

	used_fieldnames = {c["fieldname"] for c in columns}
	for designation in designations:
		fieldname = frappe.scrub(designation) or "designation"
		base = fieldname
		idx = 1
		while fieldname in used_fieldnames:
			idx += 1
			fieldname = f"{base}_{idx}"
		used_fieldnames.add(fieldname)
		columns.append(
			{
				"label": designation,
				"fieldname": fieldname,
				"fieldtype": "Int",
				"width": 120,
				"_designation": designation,
			}
		)

	# Map: parent -> designation -> staff_budget (second column)
	budget_map = {}
	for row in child_rows:
		parent = row.get("parent")
		designation = (row.get("designation") or "").strip()
		if not parent or not designation:
			continue
		budget_map.setdefault(parent, {})[designation] = row.get("staff_budget")

	data = []
	for branch in branches:
		record = {
			"branch": branch.get("branch"),
			"name": branch.get("name"),
			"sol_id": branch.get("sol_id"),
			"zone": branch.get("zone"),
		}
		branch_budget = budget_map.get(branch.get("name"), {})
		for col in columns:
			designation = col.get("_designation")
			if not designation:
				continue
			value = branch_budget.get(designation)
			try:
				record[col["fieldname"]] = int(float(value)) if value not in (None, "") else 0
			except (TypeError, ValueError):
				record[col["fieldname"]] = 0
		data.append(record)

	for col in columns:
		col.pop("_designation", None)

	columns.append({
		"label": "Update BUDGET",
		"fieldname": "update_budget",
		"fieldtype": "Button",
		"width": 120,
	})
	for row in data:
		row["update_budget"] = "Update"

	return columns, data
