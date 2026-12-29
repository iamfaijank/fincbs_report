import os
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import openpyxl
from tqdm import tqdm
import frappe
from frappe.utils import now_datetime
from custom_report.api.calculator import get_account_details, get_branch_code


def parse_date(str_val):
	if not str_val:
		return None
	if isinstance(str_val, datetime):
		return str_val
	s = str(str_val).strip()
	if "/" in s:
		p = s.split("/")
		if len(p) == 3:
			try:
				return datetime(int(p[2]), int(p[1]), int(p[0]))
			except Exception:
				pass
	if "-" in s:
		p = s.split("-")
		if len(p) == 3:
			try:
				if len(p[0]) == 4:
					return datetime(int(p[0]), int(p[1]), int(p[2]))
				return datetime(int(p[2]), int(p[1]), int(p[0]))
			except Exception:
				pass
	return None


def to_iso_date(dt):
	if not dt:
		return None
	return dt.strftime("%Y-%m-%d")


def calculate_maturity_date(opn_date_str, period_mths):
	start = parse_date(opn_date_str)
	try:
		mths = int(period_mths or 0)
	except Exception:
		mths = 0
	if not start or mths <= 0:
		return None
	target_month = start.month + mths
	target_year = start.year + (target_month - 1) // 12
	target_month = ((target_month - 1) % 12) + 1
	target_day = start.day

	if target_month == 12:
		next_month = datetime(target_year + 1, 1, 1)
	else:
		next_month = datetime(target_year, target_month + 1, 1)
	from dateutil.relativedelta import relativedelta
	last_day = (next_month - relativedelta(days=1)).day
	if target_day > last_day:
		target_day = last_day
	return datetime(target_year, target_month, target_day)


def get_canonical_scheme_code(c):
	c = str(c or "").strip().upper()
	if c in ["0010", "SMBG"]:
		return "2005"
	if c == "0040":
		return "2015"
	return c


SCHEME_RULES = {
	"2005": {"name": "SMBG (66M)", "tenure_m": 66, "base_rate": 8.0, "slabs": [[36, 66, 6.0]]},
	"2010": {"name": "RD 12M", "tenure_m": 12, "base_rate": 8.0, "slabs": [[6, 9, 4.0], [9, 12, 6.0]]},
	"2011": {"name": "RD 24M", "tenure_m": 24, "base_rate": 8.0, "slabs": [[12, 18, 4.0], [18, 24, 6.0]]},
	"2012": {"name": "RD 36M", "tenure_m": 36, "base_rate": 8.0, "slabs": [[18, 27, 4.0], [27, 36, 6.0]]},
	"2013": {"name": "RD 48M", "tenure_m": 48, "base_rate": 8.0, "slabs": [[24, 36, 4.0], [36, 48, 6.0]]},
	"2014": {"name": "RD 60M", "tenure_m": 60, "base_rate": 8.0, "slabs": [[30, 45, 4.0], [45, 60, 6.0]]},
	"2015": {"name": "RD 84M", "tenure_m": 84, "base_rate": 8.0, "slabs": [[42, 63, 4.0], [63, 84, 6.0]]},
	"2016": {"name": "RD 120M", "tenure_m": 120, "base_rate": 8.0, "slabs": [[60, 90, 4.0], [90, 120, 6.0]]}
}


def get_applicable_rules(sc, m, is_premature):
	sc = get_canonical_scheme_code(sc)
	r = SCHEME_RULES.get(sc)
	if not r:
		return 0.0
	if not is_premature:
		return r["base_rate"]
	ar = 0.0
	for s in r["slabs"]:
		if s[0] <= m < s[1]:
			ar = s[2]
			break
	if ar == 0.0 and m >= r["tenure_m"] and r["slabs"]:
		ar = r["slabs"][-1][2]
	return ar


def get_service_charge_percent(schm_code, months_held, is_premature=True):
	sc = get_canonical_scheme_code(schm_code)
	if sc == "2005":
		return 18.0 if is_premature else 0.0
	if sc == "2010":
		if months_held < 3:
			return 6.0
		if months_held < 6:
			return 4.0
		return 0.0
	return 0.0


def run_calculation(details, imported_transactions):
	opn_dt_obj = parse_date(details.get("acct_opn_date"))
	period_mths = details.get("deposit_period_mths") or 0
	mat_dt_obj = calculate_maturity_date(details.get("acct_opn_date"), period_mths)
	if not mat_dt_obj or not opn_dt_obj:
		return None

	today = datetime.now()
	exit_dt_obj = mat_dt_obj if today > mat_dt_obj else today
	is_premature = exit_dt_obj < mat_dt_obj

	db_txns = details.get("transactions") or []
	valid_csv = [t for t in imported_transactions if parse_date(t.get("date"))]
	csv_split_dt = parse_date("06/12/2024")
	valid_db = [t for t in db_txns if not (parse_date(t.get("date")) and csv_split_dt and parse_date(t.get("date")) <= csv_split_dt)]

	combined = list(valid_csv)
	for dt in valid_db:
		d_dt = parse_date(dt.get("date"))
		d_str = d_dt.strftime("%d/%m/%Y") if d_dt else ""
		d_amt = float(dt.get("amount") or 0)
		is_dup = any(
			(parse_date(c.get("date")).strftime("%d/%m/%Y") if parse_date(c.get("date")) else "") == d_str
			and abs(float(c.get("amount") or 0) - d_amt) < 0.01
			for c in valid_csv
		)
		if not is_dup:
			combined.append(dt)

	combined.sort(key=lambda x: parse_date(x.get("date")) or datetime.min)

	effective_txns = []
	for t in combined:
		if not t.get("is_exceptional_reversal"):
			amt = float(t.get("amount") or 0)
			t_type = str(t.get("type") or "").strip().upper()
			if amt < 0 or t_type == "D":
				break
		effective_txns.append(t)

	def get_cycle_offset(d):
		offset = (d.year - opn_dt_obj.year) * 12 + (d.month - opn_dt_obj.month)
		if offset > 0 and d.day <= opn_dt_obj.day:
			offset -= 1
		return max(offset, 0)

	raw_credits_by_month = {}
	actual_credits_total = 0.0
	max_txn_month = 0

	for t in effective_txns:
		d_val = parse_date(t.get("date"))
		if not d_val:
			continue
		amt = float(t.get("amount") or 0)
		t_type = str(t.get("type") or "").strip().upper()

		if t_type == "C":
			if d_val < mat_dt_obj and d_val <= exit_dt_obj:
				m_off = get_cycle_offset(d_val)
				if not t.get("is_exceptional_reversal"):
					actual_credits_total += amt
					raw_credits_by_month[m_off] = raw_credits_by_month.get(m_off, 0.0) + amt
					if amt > 0 and m_off > max_txn_month:
						max_txn_month = m_off
		elif t_type == "D" and t.get("is_exceptional_reversal"):
			if d_val <= exit_dt_obj:
				m_off = get_cycle_offset(d_val)
				debit_amt = abs(amt)
				reverses = not t.get("is_partial_withdrawal") and any(
					ot.get("type") == "C" and ot.get("is_exceptional_reversal")
					and abs(float(ot.get("amount") or 0) - debit_amt) < 0.01
					and parse_date(ot.get("date")) < d_val
					for ot in effective_txns
				)
				if not reverses:
					actual_credits_total -= debit_amt
					raw_credits_by_month[m_off] = raw_credits_by_month.get(m_off, 0.0) - debit_amt

	sett_m_offset = get_cycle_offset(exit_dt_obj)
	tenure_months = int(period_mths or 0)
	planned_installment = float(details.get("planned_installment") or details.get("deposit_amount") or 0)
	cycle_count = max(tenure_months, sett_m_offset + 1, max_txn_month + 1, 1)

	allocated = {}
	if planned_installment <= 0:
		for m in range(cycle_count):
			allocated[m] = raw_credits_by_month.get(m, 0.0)
	else:
		carry = 0.0
		for m in range(cycle_count):
			carry += raw_credits_by_month.get(m, 0.0)
			if carry + 0.0001 >= planned_installment:
				allocated[m] = planned_installment
				carry -= planned_installment
			else:
				allocated[m] = carry
				carry = 0.0

	m_rel = (exit_dt_obj.year - opn_dt_obj.year) * 12 + (exit_dt_obj.month - opn_dt_obj.month)
	if exit_dt_obj.day < opn_dt_obj.day:
		m_rel -= 1
	months_held_total = m_rel
	effective_interest_months = sett_m_offset + 1

	app_rate = get_applicable_rules(details.get("schm_code"), months_held_total, is_premature)

	principal_sum = 0.0
	compounded_int = 0.0
	accrued_curr_qtr = 0.0
	total_interest_accrued = 0.0

	max_allocated_month = 0
	for k, v in allocated.items():
		if v > 0 and k > max_allocated_month:
			max_allocated_month = k

	display_limit = (effective_interest_months - 1) if is_premature else max(max_allocated_month, tenure_months - 1)

	for m in range(display_limit + 1):
		inst = allocated.get(m, 0.0)
		if m < effective_interest_months:
			principal_sum += inst

		m_int = 0.0
		should_accrue = (m < effective_interest_months) and (m < tenure_months)
		interest_bearing_bal = (principal_sum if is_premature else (principal_sum + compounded_int)) > 0

		if should_accrue and interest_bearing_bal and (not is_premature or m < sett_m_offset):
			base_bal = principal_sum if is_premature else (principal_sum + compounded_int)
			m_int = base_bal * (app_rate / 1200.0)
			total_interest_accrued += m_int
			accrued_curr_qtr += m_int

		if not is_premature and (m + 1) % 3 == 0:
			compounded_int += accrued_curr_qtr
			accrued_curr_qtr = 0.0

	final_principal = round(actual_credits_total, 2)
	final_interest = round(total_interest_accrued)
	sc_percent = get_service_charge_percent(details.get("schm_code"), months_held_total, is_premature)
	penalty = round(((actual_credits_total * sc_percent) / 100.0) * 1.18)
	passbook = 0
	if get_canonical_scheme_code(details.get("schm_code")) == "2005" and months_held_total < 36:
		passbook = 60

	final_net = round(final_principal + final_interest - penalty - passbook)

	return {
		"opening_date": to_iso_date(opn_dt_obj),
		"closing_date": to_iso_date(mat_dt_obj),
		"installment_amount": planned_installment,
		"applied_rate": app_rate,
		"interest": final_interest,
		"principal": final_principal,
		"finacle_maturity_amount": float(details.get("maturity_amount") or 0),
		"final_net_settlement": final_net
	}


def process_single_account(acc):
	try:
		prefix = acc[:4]
		scheme_code = acc[4:8]
		netwin_ac = acc[8:]

		details = get_account_details(foracid=acc)
		if not details or not details.get("success"):
			err = details.get("error") if details else "Failed to fetch Finacle details"
			return {
				"name": f"IL-{acc}",
				"account_number": acc,
				"status": "Failed",
				"opening_date": None,
				"closing_date": None,
				"principle_amount": 0.0,
				"ineterest_calculated": 0.0,
				"maturity_amount": 0.0,
				"final_net_settlement": 0.0,
				"error_message": str(err)[:500]
			}

		imported_txns = []
		if scheme_code in ["0010", "1540", "0040"]:
			b_res = get_branch_code(branch_prefix=prefix)
			branch_code = b_res.get("branch_code") if b_res.get("success") else ""
			gl_code = "B101" if scheme_code == "0010" else ("RD" if scheme_code == "1540" else ("B104" if scheme_code == "0040" else ""))
			if branch_code and gl_code and netwin_ac:
				try:
					opn_val = (details.get("acct_opn_date") or "01/01/1990").split("/")
					start_iso = f"{opn_val[2]}-{opn_val[1]}-{opn_val[0]}" if len(opn_val) == 3 else "1990-01-01"
					frappe.call("custom_report.api.netwin_statement.download_netwin_statement",
								branch_code=branch_code, ac_code=gl_code, ac_no=netwin_ac,
								start_date=start_iso, end_date="2099-12-31", export_format="csv")
					csv_content = frappe.local.response.get("filecontent", "")
					if csv_content:
						lines = [l.strip() for l in csv_content.splitlines() if l.strip()]
						hdr_idx = -1
						for li, l in enumerate(lines):
							if l.lower().startswith("date"):
								hdr_idx = li
								break
						if hdr_idx != -1:
							h_line = [h.strip().lower() for h in lines[hdr_idx].split(",")]
							d_idx = next((i for i, h in enumerate(h_line) if "date" in h), -1)
							cr_idx = next((i for i, h in enumerate(h_line) if "credit" in h or h == "cr"), -1)
							dr_idx = next((i for i, h in enumerate(h_line) if "debit" in h or h == "dr"), -1)
							desc_idx = next((i for i, h in enumerate(h_line) if "desc" in h or "particular" in h), -1)
							for line in lines[hdr_idx + 1:]:
								cols = [c.strip() for c in line.split(",")]
								if len(cols) > max(d_idx, cr_idx, dr_idx):
									cr_val = float(cols[cr_idx].replace(",", "") or 0) if cr_idx != -1 and cols[cr_idx] else 0
									dr_val = float(cols[dr_idx].replace(",", "") or 0) if dr_idx != -1 and cols[dr_idx] else 0
									p_desc = cols[desc_idx] if desc_idx != -1 else "Netwin Import"
									if cr_val > 0:
										imported_txns.append({"date": cols[d_idx], "amount": cr_val, "type": "C", "particular": p_desc, "imported_from_csv": True, "is_exceptional_reversal": False})
									elif dr_val > 0:
										imported_txns.append({"date": cols[d_idx], "amount": dr_val, "type": "D", "particular": p_desc, "imported_from_csv": True, "is_exceptional_reversal": True})
				except Exception:
					pass

		calc = run_calculation(details, imported_txns)
		if calc:
			return {
				"name": f"IL-{acc}",
				"account_number": acc,
				"status": "Success",
				"opening_date": calc.get("opening_date"),
				"closing_date": calc.get("closing_date"),
				"installment_amount": calc.get("installment_amount", 0.0),
				"applied_rate": calc.get("applied_rate", 0.0),
				"principle_amount": calc.get("principal", 0.0),
				"ineterest_calculated": calc.get("interest", 0.0),
				"maturity_amount": calc.get("finacle_maturity_amount", 0.0),
				"final_net_settlement": calc.get("final_net_settlement", 0.0),
				"error_message": None
			}
		return {
			"name": f"IL-{acc}",
			"account_number": acc,
			"status": "Failed",
			"opening_date": None,
			"closing_date": None,
			"principle_amount": 0.0,
			"ineterest_calculated": 0.0,
			"maturity_amount": 0.0,
			"final_net_settlement": 0.0,
			"error_message": "Calculation returned empty result"
		}
	except Exception as e:
		return {
			"name": f"IL-{acc}",
			"account_number": acc,
			"status": "Failed",
			"opening_date": None,
			"closing_date": None,
			"principle_amount": 0.0,
			"ineterest_calculated": 0.0,
			"maturity_amount": 0.0,
			"final_net_settlement": 0.0,
			"error_message": str(e)[:500]
		}


def bulk_insert_logs(records):
	if not records:
		return
	now = now_datetime()
	row_placeholders = []
	flat_values = []
	for r in records:
		row_placeholders.append("(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)")
		flat_values.extend([
			r["name"],
			now,
			now,
			"Administrator",
			"Administrator",
			0,
			0,
			r["account_number"],
			r["status"],
			r["opening_date"],
			r["closing_date"],
			r["principle_amount"],
			r["ineterest_calculated"],
			r["maturity_amount"],
			r["final_net_settlement"],
			r["error_message"]
		])

	sql = f"""
		INSERT INTO `tabInterest Log`
		(`name`, `creation`, `modified`, `modified_by`, `owner`, `docstatus`, `idx`,
		 `account_number`, `status`, `opening_date`, `closing_date`, `principle_amount`,
		 `ineterest_calculated`, `maturity_amount`, `final_net_settlement`, `error_message`)
		VALUES {', '.join(row_placeholders)}
		ON DUPLICATE KEY UPDATE
		`modified`=VALUES(`modified`),
		`status`=VALUES(`status`),
		`opening_date`=VALUES(`opening_date`),
		`closing_date`=VALUES(`closing_date`),
		`principle_amount`=VALUES(`principle_amount`),
		`ineterest_calculated`=VALUES(`ineterest_calculated`),
		`maturity_amount`=VALUES(`maturity_amount`),
		`final_net_settlement`=VALUES(`final_net_settlement`),
		`error_message`=VALUES(`error_message`)
	"""
	frappe.db.sql(sql, tuple(flat_values))
	frappe.db.commit()


def resolve_file_path(file_path=None):
	if file_path and os.path.exists(file_path):
		return file_path

	attached_file = frappe.db.get_single_value("Interest Settings", "interest_log_file")
	if not attached_file:
		for default_path in ("/home/talib/Documents/TD_Migrated.xlsx", "/home/talib/Downloads/TD_Migrated.xlsx"):
			if os.path.exists(default_path):
				return default_path
		raise ValueError("No file found! Please upload file in Interest Settings or provide file_path.")

	if attached_file.startswith("/"):
		full_path = frappe.get_site_path("public" if attached_file.startswith("/files/") else "", attached_file.lstrip("/"))
		if os.path.exists(full_path):
			return full_path

	file_doc = frappe.get_doc("File", {"file_url": attached_file})
	full_path = file_doc.get_full_path()
	if os.path.exists(full_path):
		return full_path

	raise FileNotFoundError(f"File not found on system: {attached_file}")


def _init_thread_worker(site_name="sahayog.com"):
	frappe.init(site=site_name)
	frappe.connect()
	frappe.set_user("Administrator")


def sync_interest_logs(file_path=None, batch_size=50, workers=8, limit=None):
	"""
	Reads accounts from the Excel file and atomically writes calculated results
	back into the same Excel file (without using the Interest Log DocType).
	Execute with:
	bench --site sahayog.com execute custom_report.services.interest_sync.sync_interest_logs
	Optional:
	bench --site sahayog.com execute custom_report.services.interest_sync.sync_interest_logs --kwargs "{'file_path': '/home/talib/Documents/TD_Migrated.xlsx', 'workers': 8, 'batch_size': 50}"
	"""
	site_name = frappe.local.site if getattr(frappe, "local", None) and getattr(frappe.local, "site", None) else "sahayog.com"
	actual_file = resolve_file_path(file_path)
	tmp_file = f"{actual_file}.tmp.xlsx"
	print(f"\n[INFO] Starting Fast Multithreaded Interest Sync (same-file write): {actual_file} (Workers: {workers})")

	wb_in = openpyxl.load_workbook(actual_file, read_only=True, data_only=True)
	sheet_in = wb_in.active

	rows = sheet_in.iter_rows(values_only=True)
	headers = list(next(rows, None) or [])
	if not headers:
		wb_in.close()
		print("[ERROR] Excel file is empty.")
		return

	wb_out = openpyxl.Workbook(write_only=True)
	sheet_out = wb_out.create_sheet(title=sheet_in.title or "Sheet1")
	sheet_out.append(headers)

	header_map = {str(h).strip().lower(): idx for idx, h in enumerate(headers) if h is not None}
	num_cols = len(headers)

	def col_idx(*names, default=None):
		for n in names:
			if n in header_map:
				return header_map[n]
		return default

	acc_idx = col_idx("account_number", default=0)
	opn_idx = col_idx("opening date")
	mat_idx = col_idx("maturity date date", "maturity date")
	inst_idx = col_idx("installment amount")
	roi_idx = col_idx("interest roi(in %)", "interest roi")
	int_idx = col_idx("ineterest calculated", "interest calculated")
	prin_idx = col_idx("principle amount", "principal amount")
	mat_amt_idx = col_idx("maturity amount(upto 5/12/2024)", "maturity amount")

	def apply_result(row_list, res):
		if len(row_list) < num_cols:
			row_list.extend([None] * (num_cols - len(row_list)))
		if res and res.get("status") == "Success":
			if opn_idx is not None:
				row_list[opn_idx] = res.get("opening_date")
			if mat_idx is not None:
				row_list[mat_idx] = res.get("closing_date")
			if inst_idx is not None:
				row_list[inst_idx] = res.get("installment_amount", 0.0)
			if roi_idx is not None:
				row_list[roi_idx] = res.get("applied_rate", 0.0)
			if int_idx is not None:
				row_list[int_idx] = res.get("ineterest_calculated", 0.0)
			if prin_idx is not None:
				row_list[prin_idx] = res.get("principle_amount", 0.0)
			if mat_amt_idx is not None:
				row_list[mat_amt_idx] = res.get("final_net_settlement", 0.0)
		return row_list

	total_rows = int(limit) if limit else ((sheet_in.max_row - 1) if sheet_in.max_row else None)
	pbar = tqdm(total=total_rows, desc="Calculating Interest", unit="rec", dynamic_ncols=True)

	total_processed = 0
	success_count = 0
	failed_count = 0
	skipped_count = 0
	pending_batch = []
	interrupted = False

	def flush_batch(executor):
		nonlocal pending_batch, total_processed, success_count, failed_count
		if not pending_batch:
			return
		# Map account -> future so output preserves exact row order
		futures = {executor.submit(process_single_account, acc): acc for acc, _ in pending_batch if acc}
		results = {}
		for fut in as_completed(futures):
			acc = futures[fut]
			res = fut.result()
			results[acc] = res
			if res["status"] == "Success":
				success_count += 1
			else:
				failed_count += 1
			total_processed += 1
			pbar.update(1)
			pbar.set_postfix({"ok": success_count, "fail": failed_count, "skip": skipped_count})

		for acc, row_list in pending_batch:
			sheet_out.append(apply_result(row_list, results.get(acc)) if acc else row_list)
		pending_batch = []

	try:
		with ThreadPoolExecutor(max_workers=int(workers), initializer=_init_thread_worker, initargs=(site_name,)) as executor:
			for raw_row in rows:
				row_list = list(raw_row)
				if limit and (total_processed + len([a for a, _ in pending_batch if a])) >= int(limit):
					flush_batch(executor)
					sheet_out.append(row_list)
					continue

				raw_acc = row_list[acc_idx] if len(row_list) > acc_idx else None
				acc = str(raw_acc).split(".")[0].strip() if raw_acc else ""
				already_done = opn_idx is not None and len(row_list) > opn_idx and bool(row_list[opn_idx])

				if not acc or already_done:
					if already_done:
						skipped_count += 1
						pbar.update(1)
						pbar.set_postfix({"ok": success_count, "fail": failed_count, "skip": skipped_count})
					pending_batch.append((None, row_list))
					if len(pending_batch) >= int(batch_size) and not any(a for a, _ in pending_batch):
						for _, rl in pending_batch:
							sheet_out.append(rl)
						pending_batch = []
					continue

				pending_batch.append((acc, row_list))
				if sum(1 for a, _ in pending_batch if a) >= int(batch_size):
					flush_batch(executor)

			flush_batch(executor)
	except (KeyboardInterrupt, SystemExit):
		interrupted = True
		print("\n[STOP] Gracefully stopping by user. Copying remaining rows safely...")
		for _, row_list in pending_batch:
			sheet_out.append(row_list)
		for raw_row in rows:
			sheet_out.append(list(raw_row))
	finally:
		pbar.close()
		wb_in.close()
		wb_out.save(tmp_file)
		wb_out.close()
		os.replace(tmp_file, actual_file)
		status_note = "Partial save" if interrupted else "Finished"
		print(f"\n[DONE] {status_note} -> {actual_file} | Total Processed: {total_processed} | Success: {success_count} | Failed: {failed_count} | Skipped: {skipped_count}")
