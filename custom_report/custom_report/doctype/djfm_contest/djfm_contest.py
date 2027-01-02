# Copyright (c) 2027, atul and contributors
# For license information, please see license.txt

import os

import frappe
from frappe.model.document import Document
from frappe.utils import nowdate


class DJFMContest(Document):
	def autoname(self):
		date = self.date or nowdate()
		file_name = os.path.basename(self.contest_file or "contest-file")
		self.name = f"{date} - {file_name}"


@frappe.whitelist(allow_guest=True)
def get_latest_djfm_contest_data():
	"""Return latest DJFM Contest file data as {sheet_name: {headers, rows}}."""
	name = frappe.db.get_value("DJFM Contest", {}, "name", order_by="date desc, creation desc")
	if not name:
		return {"name": None, "date": None, "file_url": None, "sheets": {}}

	doc = frappe.get_doc("DJFM Contest", name)
	file_url = doc.contest_file
	if not file_url:
		return {"name": doc.name, "date": doc.date, "file_url": None, "sheets": {}}

	file_doc = frappe.get_all(
		"File",
		filters={"file_url": file_url, "attached_to_doctype": "DJFM Contest", "attached_to_name": doc.name},
		fields=["name", "file_url", "is_private"],
		limit=1,
	)
	if not file_doc:
		file_doc = frappe.get_all("File", filters={"file_url": file_url}, fields=["name", "file_url", "is_private"], limit=1)
	if not file_doc:
		return {"name": doc.name, "date": doc.date, "file_url": file_url, "sheets": {}}

	f = frappe.get_doc("File", file_doc[0].name)
	file_path = f.get_full_path()

	from openpyxl import load_workbook

	wb = load_workbook(file_path, read_only=False, data_only=True)
	sheets = {}
	for sheet_name in wb.sheetnames:
		ws = wb[sheet_name]
		header = None
		header_row_idx = None
		for idx, row in enumerate(ws.iter_rows(min_row=1, max_row=15, values_only=True), start=1):
			vals = [str(v).strip() for v in row if v is not None and str(v).strip() != ""]
			if any(v in ("Zone", "District", "Branch Code") for v in vals):
				header = [str(v).strip() if v is not None else "" for v in row]
				# trim trailing empty headers
				while header and header[-1] == "":
					header.pop()
				header_row_idx = idx
				break
		if not header or header_row_idx is None:
			continue
		rows = []
		for row in ws.iter_rows(min_row=header_row_idx + 1, values_only=True):
			vals = list(row[: len(header)])
			# trim/pad
			if len(vals) < len(header):
				vals = vals + [None] * (len(header) - len(vals))
			# skip fully empty rows
			if all(v is None or str(v).strip() == "" for v in vals):
				continue
			clean = []
			for v in vals:
				if v is None:
					clean.append("")
				elif isinstance(v, float) and v.is_integer():
					clean.append(int(v))
				else:
					clean.append(v)
			rows.append(clean)
		sheets[sheet_name] = {"headers": header, "rows": rows}

	return {"name": doc.name, "date": str(doc.date) if doc.date else None, "file_url": file_url, "sheets": sheets}
