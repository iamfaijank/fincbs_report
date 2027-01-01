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
