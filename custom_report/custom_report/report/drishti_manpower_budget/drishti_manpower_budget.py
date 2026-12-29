# Copyright (c) 2026, atul and contributors
# For license information, please see license.txt

import frappe

EXCLUDED_BRANCH_NAMES = ("1000", "1031", "1059", "1081", "1104")
EXCLUDED_SOL_IDS = (
	"1000", "01000", "001000",
	"1031", "01031", "001031",
	"1059", "01059", "001059",
	"1081", "01081", "001081",
	"1104", "01104", "001104",
)
EXCLUDED_BRANCH_TYPE = "Zonal"


def _excluded_branch_sql(alias="sb"):
	prefix = f"{alias}." if alias else ""
	sol_list = ", ".join(f"'{s}'" for s in EXCLUDED_SOL_IDS)
	name_list = ", ".join(f"'{n}'" for n in EXCLUDED_BRANCH_NAMES)
	return (
		f"TRIM(COALESCE({prefix}sol_id, '')) NOT IN ({sol_list})"
		f" AND {prefix}name NOT IN ({name_list})"
		f" AND COALESCE({prefix}branch_type, '') != '{EXCLUDED_BRANCH_TYPE}'"
	)


def execute(filters=None):
	filters = filters or {}

	conditions = f" and {_excluded_branch_sql('sb')}"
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
		{"label": "Name", "fieldname": "name", "fieldtype": "Link", "options": "Sahayog Branch", "width": 120, "hidden": 1},
		{"label": "SOL ID", "fieldname": "sol_id", "fieldtype": "Data", "width": 90},
		{"label": "Zone", "fieldname": "zone", "fieldtype": "Data", "width": 120},
	]

	def get_designation_abbr(name):
		raw = (name or "").strip()
		if not raw:
			return ""
		upper = raw.upper()
		known = {
			"BRANCH MANAGER": "BM",
			"BRANCH OPERATION MANAGER": "BOM",
			"ASSISTANT BRANCH MANAGER": "ABM",
			"BLOCK DEVELOPMENT OFFICER": "BDO",
			"BUSINESS DEVELOPMENT EXECUTIVE": "BDE",
			"RELATIONSHIP OFFICER": "RO",
			"ZONAL OFFICER": "ZO",
			"CLUSTER HEAD": "CH",
			"AREA MANAGER": "AM",
			"REGIONAL MANAGER": "RM",
			"CHIEF MANAGER": "CM",
			"BRANCH CREDIT MANAGER": "BCM",
			"CUSTOMER SERVICE OFFICER": "CSO",
		}
		if known.get(upper):
			return known[upper]
		parts = [p for p in raw.replace("/", " ").replace("-", " ").split() if p]
		if len(parts) == 1:
			return parts[0][:3].upper()
		return "".join(p[0] for p in parts).upper()[:6]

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
				"label": get_designation_abbr(designation) or designation,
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
		"width": 180,
	})
	for row in data:
		row["update_budget"] = "Update"

	return columns, data


@frappe.whitelist()
def get_branch_budgeted_staff(branch):
	if not branch:
		frappe.throw("Branch is required")

	doc = frappe.get_doc("Sahayog Branch", branch)
	rows = []
	for row in doc.get("budgeted_staff") or []:
		rows.append({
			"designation": row.designation or "",
			"staff_budget": row.staff_budget or 0,
		})
	return {
		"name": doc.name,
		"branch": doc.branch,
		"sol_id": doc.sol_id,
		"budgeted_staff": rows,
	}


@frappe.whitelist()
def update_branch_budgeted_staff(branch, budgeted_staff):
	if not branch:
		frappe.throw("Branch is required")

	if isinstance(budgeted_staff, str):
		budgeted_staff = frappe.parse_json(budgeted_staff)

	doc = frappe.get_doc("Sahayog Branch", branch)
	existing = { (row.designation or "").strip(): row for row in (doc.get("budgeted_staff") or []) }

	# update existing rows; keep others unchanged
	for item in budgeted_staff or []:
		designation = (item.get("designation") or "").strip()
		if not designation:
			continue
		value = item.get("staff_budget")
		try:
			value = int(float(value)) if value not in (None, "") else 0
		except (TypeError, ValueError):
			value = 0

		if designation in existing:
			existing[designation].staff_budget = value
		else:
			doc.append("budgeted_staff", {
				"designation": designation,
				"staff_budget": value,
			})

	doc.save(ignore_permissions=False)
	frappe.db.commit()
	return {"status": "success", "name": doc.name}


def _get_designation_abbr(name):
	raw = (name or "").strip()
	if not raw:
		return ""
	upper = raw.upper()
	known = {
		"BRANCH MANAGER": "BM",
		"BRANCH OPERATION MANAGER": "BOM",
		"ASSISTANT BRANCH MANAGER": "ABM",
		"BLOCK DEVELOPMENT OFFICER": "BDO",
		"BUSINESS DEVELOPMENT EXECUTIVE": "BDE",
		"RELATIONSHIP OFFICER": "RO",
		"ZONAL OFFICER": "ZO",
		"CLUSTER HEAD": "CH",
		"AREA MANAGER": "AM",
		"REGIONAL MANAGER": "RM",
		"CHIEF MANAGER": "CM",
		"BRANCH CREDIT MANAGER": "BCM",
		"CUSTOMER SERVICE OFFICER": "CSO",
	}
	if known.get(upper):
		return known[upper]
	parts = [p for p in raw.replace("/", " ").replace("-", " ").split() if p]
	if len(parts) == 1:
		return parts[0][:3].upper()
	return "".join(p[0] for p in parts).upper()[:6]


def _check_manpower_budget_access():
	roles = frappe.get_roles(frappe.session.user) or []
	if frappe.session.user != "Administrator" and "System Manager" not in roles and "Drishti Manpower budget" not in roles:
		frappe.throw(frappe._("Not permitted. Drishti Manpower budget role is required."), frappe.PermissionError)


def _check_manpower_bulk_access():
	"""Template download / bulk upload: only hradmin@sahayog.com and Administrator."""
	user = frappe.session.user
	if user not in ("Administrator", "hradmin@sahayog.com"):
		frappe.throw(
			frappe._("Not permitted. Only hradmin@sahayog.com and Administrator can download or upload the manpower budget template."),
			frappe.PermissionError,
		)


def _clean_id_cell(value):
	if value is None:
		return ""
	if isinstance(value, float) and value.is_integer():
		return str(int(value))
	return str(value).strip()


@frappe.whitelist()
def download_manpower_budget_template():
	"""All branches with child-table designation columns (current staff_budget values)."""
	_check_manpower_bulk_access()

	import base64
	import io

	from openpyxl import Workbook
	from openpyxl.styles import Font
	from openpyxl.utils import get_column_letter

	branches = frappe.db.sql(
		f"""
		SELECT name, sol_id, branch, zone
		FROM `tabSahayog Branch`
		WHERE {_excluded_branch_sql("")}
		ORDER BY zone, sol_id
		""",
		as_dict=True,
	)
	names = [b.name for b in branches]
	child_rows = (
		frappe.get_all(
			"Budgeted Staff",
			filters={
				"parent": ["in", names],
				"parenttype": "Sahayog Branch",
				"parentfield": "budgeted_staff",
			},
			fields=["parent", "designation", "staff_budget", "idx"],
			order_by="idx asc",
		)
		if names
		else []
	)
	budget_by_parent = {}
	designations = []
	seen = set()
	for row in child_rows:
		parent = row.get("parent")
		designation = (row.get("designation") or "").strip()
		if not parent or not designation:
			continue
		budget_by_parent.setdefault(parent, {})[designation] = row.get("staff_budget")
	# Designation order: first appearance scanning branches in template order.
	per_parent_rows = {}
	for row in child_rows:
		per_parent_rows.setdefault(row.get("parent"), []).append(row)
	for branch in branches:
		for row in sorted(per_parent_rows.get(branch.name, []), key=lambda r: (r.get("idx") or 0)):
			designation = (row.get("designation") or "").strip()
			if designation and designation not in seen:
				seen.add(designation)
				designations.append(designation)

	wb = Workbook()
	ws = wb.active
	ws.title = "Manpower Budget"
	headers = ["SOL ID", "Branch", "Zone"] + designations
	ws.append(headers)
	for cell in ws[1]:
		cell.font = Font(bold=True)
	for branch in branches:
		values = budget_by_parent.get(branch.name, {})
		row = [branch.get("sol_id") or branch.get("name"), branch.get("branch"), branch.get("zone")]
		for designation in designations:
			value = values.get(designation)
			if value in (None, ""):
				row.append(None)
			else:
				try:
					row.append(int(float(value)))
				except (TypeError, ValueError):
					row.append(None)
		ws.append(row)
	ws.freeze_panes = "D2"
	for col_idx, _header in enumerate(headers, start=1):
		width = 14 if col_idx <= 3 else 18
		ws.column_dimensions[get_column_letter(col_idx)].width = width

	buffer = io.BytesIO()
	wb.save(buffer)
	return {
		"filename": "drishti_manpower_budget_template.xlsx",
		"content": base64.b64encode(buffer.getvalue()).decode(),
	}


def _parse_manpower_template(file_bytes, filename=""):
	import csv
	import io

	name = (filename or "").lower()
	if name.endswith(".csv"):
		text = file_bytes.decode("utf-8-sig", errors="ignore")
		return [row for row in csv.reader(io.StringIO(text))]

	from openpyxl import load_workbook

	wb = load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
	ws = wb.active
	return [list(row) for row in ws.iter_rows(values_only=True)]


@frappe.whitelist()
def import_manpower_budget_template(file_content=None, filename=""):
	"""Bulk insert/update Sahayog Branch.budgeted_staff from uploaded template.

	Columns: SOL ID (or Branch), then designation columns (full name or abbreviation).
	Blank cells are skipped (no overwrite). Invalid numbers are reported per cell.
	"""
	_check_manpower_bulk_access()

	import base64
	import re

	if not file_content:
		frappe.throw(frappe._("File is required"))

	if isinstance(file_content, str) and "," in file_content and file_content.strip().startswith("data:"):
		file_content = file_content.split(",", 1)[1]
	try:
		file_bytes = base64.b64decode(file_content)
	except Exception:
		frappe.throw(frappe._("Invalid file content"))

	rows = _parse_manpower_template(file_bytes, filename)
	if len(rows) < 2:
		frappe.throw(frappe._("Template has no data rows"))

	headers_raw = rows[0] or []
	headers = [str(h).strip() if h is not None else "" for h in headers_raw]

	def _norm_header(value):
		return re.sub(r"[^a-z0-9]", "", str(value or "").lower())

	sol_idx = None
	branch_idx = None
	zone_idx = None
	for idx, header in enumerate(headers):
		key = _norm_header(header)
		if key in ("solid", "sol"):
			sol_idx = idx
		elif key in ("branch", "branchname"):
			branch_idx = idx
		elif key == "name":
			# Sahayog Branch name is the SOL in this doctype; use as identifier fallback.
			if sol_idx is None:
				sol_idx = idx
		elif key == "zone":
			zone_idx = idx
	if sol_idx is None and branch_idx is None:
		frappe.throw(frappe._("Template must contain a SOL ID or Branch column"))

	# Canonical designations already in DB (for full-name / abbreviation matching).
	existing_designations = [
		r.designation
		for r in frappe.get_all("Budgeted Staff", fields=["designation"], group_by="designation", order_by="designation asc")
		if (r.designation or "").strip()
	]
	by_lower = {(d or "").strip().lower(): (d or "").strip() for d in existing_designations}
	by_abbr = {}
	for designation in existing_designations:
		abbr = _get_designation_abbr(designation).upper()
		if abbr and abbr not in by_abbr:
			by_abbr[abbr] = designation

	designation_columns = []  # (col_idx, canonical_designation)
	for idx, header in enumerate(headers):
		if idx in (sol_idx, branch_idx, zone_idx) or not header.strip():
			continue
		if header.strip().lower() in by_lower:
			canonical = by_lower[header.strip().lower()]
		elif header.strip().upper() in by_abbr:
			canonical = by_abbr[header.strip().upper()]
		else:
			canonical = header.strip()
		designation_columns.append((idx, canonical))
	if not designation_columns:
		frappe.throw(frappe._("Template has no designation columns"))

	summary = {
		"rows_processed": 0,
		"branches_updated": 0,
		"cells_updated": 0,
		"cells_inserted": 0,
		"cells_skipped_blank": 0,
		"errors": [],
	}

	for offset, raw_row in enumerate(rows[1:]):
		excel_row = offset + 2
		row = list(raw_row or [])
		if not any(cell not in (None, "") and str(cell).strip() != "" for cell in row):
			continue
		summary["rows_processed"] += 1

		sol_val = _clean_id_cell(row[sol_idx]) if sol_idx is not None and sol_idx < len(row) else ""
		branch_val = _clean_id_cell(row[branch_idx]) if branch_idx is not None and branch_idx < len(row) else ""

		branch_name = None
		if sol_val:
			if frappe.db.exists("Sahayog Branch", sol_val):
				branch_name = sol_val
			else:
				branch_name = frappe.db.get_value("Sahayog Branch", {"sol_id": sol_val}, "name")
				if not branch_name and sol_val.lstrip("0"):
					branch_name = frappe.db.get_value(
						"Sahayog Branch", {"sol_id": sol_val.lstrip("0")}, "name"
					)
		if not branch_name and branch_val:
			matches = frappe.db.sql(
				"SELECT name FROM `tabSahayog Branch` WHERE branch = %s",
				(branch_val,),
				as_dict=True,
			)
			if len(matches) == 1:
				branch_name = matches[0].name
			elif len(matches) > 1:
				summary["errors"].append(f"Row {excel_row}: Branch '{branch_val}' matches multiple branches")
				continue
		if not branch_name:
			summary["errors"].append(f"Row {excel_row}: Branch not found for SOL '{sol_val}' Branch '{branch_val}'")
			continue

		try:
			doc = frappe.get_doc("Sahayog Branch", branch_name)
		except Exception:
			summary["errors"].append(f"Row {excel_row}: Branch '{branch_name}' could not be loaded")
			continue

		existing = {(r.designation or "").strip(): r for r in (doc.get("budgeted_staff") or [])}
		pending = []  # (designation, value, is_insert)
		for col_idx, designation in designation_columns:
			raw_value = row[col_idx] if col_idx < len(row) else None
			if raw_value is None or (isinstance(raw_value, str) and raw_value.strip() == ""):
				summary["cells_skipped_blank"] += 1
				continue
			try:
				num = float(raw_value)
			except (TypeError, ValueError):
				summary["errors"].append(f"Row {excel_row} ({sol_val or branch_name}) {designation}: invalid number '{raw_value}'")
				continue
			if num < 0 or not float(num).is_integer():
				summary["errors"].append(f"Row {excel_row} ({sol_val or branch_name}) {designation}: must be a non-negative whole number, got '{raw_value}'")
				continue
			value = int(num)
			if designation in existing:
				try:
					current = int(float(existing[designation].staff_budget or 0))
				except (TypeError, ValueError):
					current = None
				if current != value:
					pending.append((designation, value, False))
			else:
				pending.append((designation, value, True))

		if not pending:
			continue

		try:
			for designation, value, is_insert in pending:
				if is_insert:
					new_row = doc.append("budgeted_staff", {"designation": designation, "staff_budget": value})
					existing[designation] = new_row
				else:
					existing[designation].staff_budget = value
			doc.save(ignore_permissions=False)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			summary["errors"].append(f"Row {excel_row} ({branch_name}): {frappe.get_traceback().splitlines()[-1] if frappe.get_traceback() else 'save failed'}")
			continue

		summary["branches_updated"] += 1
		for _designation, _value, is_insert in pending:
			if is_insert:
				summary["cells_inserted"] += 1
			else:
				summary["cells_updated"] += 1

	return summary
