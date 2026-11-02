import json

import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
	columns = get_columns(filters)
	data = get_data(filters)
	return columns, data


def round_invoice_tax_shares(rows):
	"""Round each line's tax share to 2 decimals so the lines of an invoice add up to the
	rounded invoice tax; the rounding difference goes on the line with the largest share."""
	groups = {}
	for row in rows:
		groups.setdefault((row.get("name"), row.get("gst_code")), []).append(row)

	for group in groups.values():
		target = flt(sum(flt(r.get("amount")) for r in group), 2)
		for r in group:
			r["amount"] = flt(r.get("amount"), 2)
		diff = flt(target - sum(r["amount"] for r in group), 2)
		if diff:
			largest = max(group, key=lambda r: abs(r["amount"]))
			largest["amount"] = flt(largest["amount"] + diff, 2)


def get_columns(filters=None):
	columns = [
		{"fieldname": "transaction_type", "label": _("TRANSACTION TYPE"), "fieldtype": "Data", "width": 420},
		{"fieldname": "date", "label": _("DATE"), "fieldtype": "Date", "width": 100},
		{"fieldname": "name", "label": _("NO"), "fieldtype": "Data", "width": 180},
		{"fieldname": "party_name", "label": _("NAME"), "fieldtype": "Data", "width": 150},
		{
			"fieldname": "gst_code",
			"label": _("GST CODE"),
			"fieldtype": "Link",
			"options": "Account",
			"width": 100,
		},
		{"fieldname": "gst_rate", "label": _("GST RATE"), "fieldtype": "Data", "width": 100},
		{"fieldname": "net_amount", "label": _("NET AMOUNT"), "fieldtype": "Currency", "width": 100},
		{"fieldname": "amount", "label": _("AMOUNT"), "fieldtype": "Currency", "width": 100},
		{"fieldname": "balance", "label": _("BALANCE"), "fieldtype": "Currency", "width": 100},
	]
	return columns


def sort_rows(rows, order_by_date="", order_by_supplier=""):
	# Supplier is the tie-breaker within a date, so sort by it first (stable sort),
	# then sort by date as the primary key. Blank means leave that key unsorted.
	if order_by_supplier:
		rows = sorted(rows, key=lambda d: (d.get("party_name") or ""), reverse=order_by_supplier == "Descending")
	if order_by_date:
		rows = sorted(rows, key=lambda d: d.get("date"), reverse=order_by_date == "Descending")
	return rows


def get_data(filters=None):
	out_data = []
	from_date = filters.get("from_date")
	to_date = filters.get("to_date")
	order_by_date = filters.get("order_by_date") or ""
	order_by_supplier = filters.get("order_by_supplier") or ""
	sgst_details = frappe.db.get_all(
		"SGST Detail",
		{"parent": "Singapore GST Settings", "company": filters.company},
		[
			"box_1",
			"box_2",
			"box_3",
			"box_5",
			"box_5_1",
			"box_5_2",
			"box_5_3",
			"bank_interest_income",
			"realised_exchange_gainloss",
			"landed_cost_gst_account",
			"landed_cost_gst_account_1",
			"landed_cost_gst_account_2",
			"landed_cost_gst_account_3",
			"expense_claim_gst_account",
			"expense_claim_gst_account_1",
			"expense_claim_gst_account_2",
			"expense_claim_gst_account_3",
			"advance_gst_account",
			"advance_gst_account_1",
			"advance_gst_account_2",
			"advance_gst_account_3",
			"journal_entry_gst_account",
			"journal_entry_gst_account_1",
			"journal_entry_gst_account_2",
			"journal_entry_gst_account_3",
		],
	)
	if sgst_details and (
		sgst_details[0].get("box_1")
		or sgst_details[0].get("box_2")
		or sgst_details[0].get("box_3")
		or sgst_details[0].get("bank_interest_income")
		or sgst_details[0].get("realised_exchange_gainloss")
	):
		jv_query = """
		SELECT
			je.posting_date AS date,
			'Journal Entry' AS transaction_type,
			je.name AS name,
			jea.account AS account,
			sum(jea.debit_in_account_currency) AS debit,
			sum(jea.credit_in_account_currency) AS credit
		FROM
			`tabJournal Entry` AS je LEFT JOIN
			`tabJournal Entry Account` AS jea on jea.parent=je.name

		WHERE
			je.docstatus = 1
			AND (jea.account = %(bank_interest)s
				OR jea.account = %(exchange_gain)s)
		"""

		params = {
			"bank_interest": sgst_details[0].get("bank_interest_income"),
			"exchange_gain": sgst_details[0].get("realised_exchange_gainloss"),
		}
		
		if filters.company:
			jv_query += " AND je.company = %(company)s"
			params["company"] = filters.company

		if from_date:
			jv_query += " AND je.posting_date >= %(from_date)s"
			params["from_date"] = from_date

		if to_date:
			jv_query += " AND je.posting_date <= %(to_date)s"
			params["to_date"] = to_date

		jv_query += " GROUP BY jea.account, je.name"
		jv_data = frappe.db.sql(jv_query, params, as_dict=True)
		total_jv = 0
		for data in jv_data:
			data["amount"] = flt(-data.get("credit") or data.get("debit"), 2)
			k = data.get("debit") - data.get("credit")
			total_jv = total_jv + k
		py_query = """
			SELECT
				pe.posting_date AS date,
				'Payment Entry' AS transaction_type,
				pe.name AS name,
				pe.party_name AS party_name,
				ped.amount AS amount,
				ped.account AS account

			FROM
				`tabPayment Entry` AS pe LEFT JOIN
				`tabPayment Entry Deduction` AS ped on ped.parent=pe.name

			WHERE
				pe.docstatus = 1
				AND (ped.account = %(bank_interest)s
					OR ped.account = %(exchange_gain)s)
		"""
		params_py = {
			"bank_interest": sgst_details[0].get("bank_interest_income"),
			"exchange_gain": sgst_details[0].get("realised_exchange_gainloss"),
		}

		if filters.company:
			py_query += " AND pe.company = %(company)s"
			params_py["company"] = filters.company

		if from_date:
			py_query += " AND pe.posting_date >= %(from_date)s"
			params_py["from_date"] = from_date

		if to_date:
			py_query += " AND pe.posting_date <= %(to_date)s"
			params_py["to_date"] = to_date

		py_query += " GROUP BY ped.account, pe.name"

		py_data = frappe.db.sql(py_query, params_py, as_dict=True)
		total_py = 0
		for data in py_data:
			data["amount"] = flt(data.get("amount"), 2)
			k = data.get("amount")
			total_py = total_py + k
		query = """
		SELECT
			si.posting_date AS date,
			'Sales Invoice' AS transaction_type,
			si.name AS name,
			si.customer_name AS party_name,
			st.account_head AS gst_code,
			st.rate as gst_rate,
			IF(st.included_in_print_rate, si.net_total, si.base_total) as net_amount,
			st.base_tax_amount as amount,
			IF(st.included_in_print_rate, si.net_total, si.base_total) as taxless_total
		FROM
			`tabSales Invoice` AS si,
			`tabSales Taxes and Charges` AS st
		WHERE
			st.parent=si.name AND si.docstatus = 1
			"""
		params_si = {}

		if filters.company:
			query += " AND si.company = %(company)s"
			params_si["company"] = filters.company

		if from_date:
			query += " AND si.posting_date >= %(from_date)s"
			params_si["from_date"] = from_date

		if to_date:
			query += " AND si.posting_date <= %(to_date)s"
			params_si["to_date"] = to_date

		sql_data = frappe.db.sql(query, params_si, as_dict=True)
		box_1 = [
			{"transaction_type": "Box 1 Total value of standard-rated supplies (excluding GST)", "heading": 1}
		]
		box_2 = [
			{"transaction_type": "Box 2 Total value of zero rated supplies", "heading": 1}
		]
		box_3 = [
			{"transaction_type": "Box 3 Total value of exempt supplies", "heading": 1}
		]
		out_data = []
		sales_invoice_with_tax = []
		sales_invoice_with_tax_total = 0
		box_1_total = 0
		box_2_total = 0
		box_3_total = 0
		box_1_balance_total = 0
		box_2_balance_total = 0
		box_3_balance_total = 0
		box_6_balance_total = 0
		total = 0
		if sql_data:
			cp_sqldata = sort_rows(sql_data, order_by_date, order_by_supplier)
			for data in cp_sqldata:
				if data.get("gst_code") in [
					sgst_details[0].get("box_1"),
					sgst_details[0].get("box_2"),
					sgst_details[0].get("box_3"),
				]:
					data["amount"] = flt(data["amount"], 2)
					sales_invoice_with_tax_total = sales_invoice_with_tax_total + data["amount"]
					box_6_balance_total = box_6_balance_total + data.get("amount")
					data["balance"] = box_6_balance_total
					sales_invoice_with_tax.append(data)
				cp_dict = data.copy()
				cp_dict["gst_rate"] = 0
				cp_dict["net_amount"] = 0
				cp_dict["amount"] = flt(cp_dict["taxless_total"], 2)
				if data.get("gst_code") == sgst_details[0].get("box_1"):
					total = total + cp_dict.get("amount")
					box_1_total = box_1_total + cp_dict.get("amount")
					box_1_balance_total = box_1_balance_total + cp_dict.get("amount")
					cp_dict["balance"] = box_1_balance_total
					box_1.append(cp_dict)
				elif data.get("gst_code") == sgst_details[0].get("box_2"):
					total = total + cp_dict.get("amount")
					box_2_balance_total = box_2_balance_total + cp_dict.get("amount")
					cp_dict["balance"] = box_2_balance_total
					box_2.append(cp_dict)
					box_2_total = box_2_total + cp_dict.get("amount")
				elif data.get("gst_code") == sgst_details[0].get("box_3"):
					total = total + cp_dict.get("amount")
					box_3_balance_total = box_3_balance_total + cp_dict.get("amount")
					cp_dict["balance"] = box_3_balance_total
					box_3.append(cp_dict)
					box_3_total = box_3_total + cp_dict.get("amount")
		# added jvtotal
		if jv_data:
			box_3.extend(jv_data)

		if py_data:
			box_3.extend(py_data)
		box_3_total = flt(box_3_total + total_jv + total_py, 2)
		box_1_total = flt(box_1_total, 2)
		box_2_total = flt(box_2_total, 2)
		total = flt(total, 2)
		sales_invoice_with_tax_total = flt(sales_invoice_with_tax_total, 2)
		box_1_total_line = [
			{
				"transaction_type": "<b>Box 1 Total value of standard-rated supplies (excluding GST)</b>",
				"heading": 1,
				"amount": box_1_total,
			}
		]
		box_2_total_line = [
			{
				"transaction_type": "<b>Box 2 Total value of zero rated supplies</b>",
				"heading": 1,
				"amount": box_2_total,
			}
		]
		box_3_total_line = [
			{
				"transaction_type": "<b>Box 3 Total value of exempt supplies</b>",
				"heading": 1,
				"amount": box_3_total,
			}
		]
		out_data = box_1 + box_1_total_line + box_2 + box_2_total_line + box_3 + box_3_total_line
		out_data = [
			*out_data,
			{"transaction_type": "<b>Box 4 Total (Box 1, Box 2, Box 3)</b>", "heading": 1, "amount": total},
		]

		box_5_accounts = [
			acc for acc in [
				sgst_details[0].get("box_5"),
				sgst_details[0].get("box_5_1"),
				sgst_details[0].get("box_5_2"),
				sgst_details[0].get("box_5_3"),
			]
			if acc
		]

		p_sql_data = []
		if box_5_accounts:
			# Embed box_5 accounts directly as escaped literals so they appear once in SQL,
			# not repeated per-branch — avoids positional %s misalignment across UNION branches.
			escaped_accounts = ", ".join(frappe.db.escape(a) for a in box_5_accounts)

			date_conditions = ""
			date_params = {}
			if filters.company:
				date_conditions += " AND p.company = %(company)s"
				date_params["company"] = filters.company
			if from_date:
				date_conditions += " AND DATE(p.posting_date) >= %(from_date)s"
				date_params["from_date"] = from_date
			if to_date:
				date_conditions += " AND DATE(p.posting_date) <= %(to_date)s"
				date_params["to_date"] = to_date

			p_sql_data = frappe.db.sql(
				f"""
				SELECT
					p.posting_date AS date,
					'Purchase Invoice' AS transaction_type,
					p.name AS name,
					p.supplier_name AS party_name,
					ittd.tax_type AS gst_code,
					ittd.tax_rate AS gst_rate,
					pi.base_net_amount AS net_amount,
					IFNULL(
						pi.base_net_amount
						/ NULLIF((
							SELECT SUM(pi2.base_net_amount)
							FROM `tabPurchase Invoice Item` pi2
							JOIN `tabItem Tax Template Detail` ittd2 ON ittd2.parent = pi2.item_tax_template
							WHERE pi2.parent = p.name AND ittd2.tax_type = ittd.tax_type
						), 0)
						* IFNULL((
							SELECT pt.base_tax_amount
							FROM `tabPurchase Taxes and Charges` pt
							WHERE pt.parent = p.name AND pt.account_head = ittd.tax_type
							LIMIT 1
						), pi.base_net_amount * ittd.tax_rate / 100),
					0) AS amount,
					pi.base_net_amount AS taxless_total
				FROM
					`tabPurchase Invoice` AS p
					JOIN `tabPurchase Invoice Item` AS pi ON pi.parent = p.name
					JOIN `tabItem Tax Template Detail` AS ittd ON ittd.parent = pi.item_tax_template
				WHERE
					p.docstatus = 1
					AND pi.item_tax_template IS NOT NULL AND pi.item_tax_template != ''
					AND ittd.tax_type IN ({escaped_accounts})
					{date_conditions}

				UNION ALL

				-- Items with no item_tax_template on invoices where NO other item has a box_5 template:
				-- use proportional share of invoice-level tax
				SELECT
					p.posting_date AS date,
					'Purchase Invoice' AS transaction_type,
					p.name AS name,
					p.supplier_name AS party_name,
					pt.account_head AS gst_code,
					pt.rate AS gst_rate,
					pi.base_net_amount AS net_amount,
					(pi.base_net_amount / NULLIF(p.base_net_total, 0)) * pt.base_tax_amount AS amount,
					pi.base_net_amount AS taxless_total
				FROM
					`tabPurchase Invoice` AS p
					JOIN `tabPurchase Invoice Item` AS pi ON pi.parent = p.name
					JOIN `tabPurchase Taxes and Charges` AS pt ON pt.parent = p.name
				WHERE
					p.docstatus = 1
					AND (pi.item_tax_template IS NULL OR pi.item_tax_template = '')
					AND NOT EXISTS (
						SELECT 1 FROM `tabPurchase Invoice Item` pi2
						JOIN `tabItem Tax Template Detail` ittd2 ON ittd2.parent = pi2.item_tax_template
						WHERE pi2.parent = p.name
						AND ittd2.tax_type IN ({escaped_accounts})
					)
					AND pt.parenttype = 'Purchase Invoice'
					AND pt.account_head IN ({escaped_accounts})
					{date_conditions}

				UNION ALL

				-- Items with no item_tax_template on mixed invoices (other items have box_5 templates):
				-- show with zero tax under the zero-tax box_5 invoice-level account
				SELECT
					p.posting_date AS date,
					'Purchase Invoice' AS transaction_type,
					p.name AS name,
					p.supplier_name AS party_name,
					pt.account_head AS gst_code,
					pt.rate AS gst_rate,
					pi.base_net_amount AS net_amount,
					0 AS amount,
					pi.base_net_amount AS taxless_total
				FROM
					`tabPurchase Invoice` AS p
					JOIN `tabPurchase Invoice Item` AS pi ON pi.parent = p.name
					JOIN `tabPurchase Taxes and Charges` AS pt ON pt.parent = p.name
				WHERE
					p.docstatus = 1
					AND (pi.item_tax_template IS NULL OR pi.item_tax_template = '')
					AND EXISTS (
						SELECT 1 FROM `tabPurchase Invoice Item` pi2
						JOIN `tabItem Tax Template Detail` ittd2 ON ittd2.parent = pi2.item_tax_template
						WHERE pi2.parent = p.name
						AND ittd2.tax_type IN ({escaped_accounts})
					)
					AND pt.parenttype = 'Purchase Invoice'
					AND pt.base_tax_amount = 0
					AND pt.account_head IN ({escaped_accounts})
					AND NOT EXISTS (
						SELECT 1 FROM `tabItem Tax Template Detail` ittd3
						WHERE ittd3.tax_type = pt.account_head
						AND ittd3.tax_rate > 0
					)
					{date_conditions}

				UNION ALL

				-- Items whose item_tax_template has no matching box_5 account: show with zero tax
				SELECT
					p.posting_date AS date,
					'Purchase Invoice' AS transaction_type,
					p.name AS name,
					p.supplier_name AS party_name,
					pt.account_head AS gst_code,
					pt.rate AS gst_rate,
					pi.base_net_amount AS net_amount,
					0 AS amount,
					pi.base_net_amount AS taxless_total
				FROM
					`tabPurchase Invoice` AS p
					JOIN `tabPurchase Invoice Item` AS pi ON pi.parent = p.name
					JOIN `tabPurchase Taxes and Charges` AS pt ON pt.parent = p.name
				WHERE
					p.docstatus = 1
					AND pi.item_tax_template IS NOT NULL AND pi.item_tax_template != ''
					AND NOT EXISTS (
						SELECT 1 FROM `tabItem Tax Template Detail` ittd2
						WHERE ittd2.parent = pi.item_tax_template
						AND ittd2.tax_type IN ({escaped_accounts})
					)
					AND pt.parenttype = 'Purchase Invoice'
					AND pt.base_tax_amount = 0
					AND pt.account_head IN ({escaped_accounts})
					{date_conditions}

				ORDER BY name, date
				""",
				date_params,
				as_dict=True,
			)
			round_invoice_tax_shares(p_sql_data)

		landed_cost_accounts = [
			acc for acc in [
				sgst_details[0].get("landed_cost_gst_account"),
				sgst_details[0].get("landed_cost_gst_account_1"),
				sgst_details[0].get("landed_cost_gst_account_2"),
				sgst_details[0].get("landed_cost_gst_account_3"),
			]
			if acc
		]
		expense_claim_accounts = [
			acc for acc in [
				sgst_details[0].get("expense_claim_gst_account"),
				sgst_details[0].get("expense_claim_gst_account_1"),
				sgst_details[0].get("expense_claim_gst_account_2"),
				sgst_details[0].get("expense_claim_gst_account_3"),
			]
			if acc
		]
		advance_accounts = [
			acc for acc in [
				sgst_details[0].get("advance_gst_account"),
				sgst_details[0].get("advance_gst_account_1"),
				sgst_details[0].get("advance_gst_account_2"),
				sgst_details[0].get("advance_gst_account_3"),
			]
			if acc
		]
		journal_entry_accounts = [
			acc for acc in [
				sgst_details[0].get("journal_entry_gst_account"),
				sgst_details[0].get("journal_entry_gst_account_1"),
				sgst_details[0].get("journal_entry_gst_account_2"),
				sgst_details[0].get("journal_entry_gst_account_3"),
			]
			if acc
		]

		if landed_cost_accounts:
			lc_conditions = ""
			lc_params = {"accounts": tuple(landed_cost_accounts)}
			if filters.company:
				lc_conditions += " AND lcv.company = %(company)s"
				lc_params["company"] = filters.company
			if from_date:
				lc_conditions += " AND lcv.posting_date >= %(from_date)s"
				lc_params["from_date"] = from_date
			if to_date:
				lc_conditions += " AND lcv.posting_date <= %(to_date)s"
				lc_params["to_date"] = to_date

			landed_cost_data = frappe.db.sql(
				f"""
				SELECT
					lcv.posting_date AS date,
					'Landed Cost Voucher' AS transaction_type,
					lcv.name AS name,
					(
						SELECT lcpr.supplier
						FROM `tabLanded Cost Purchase Receipt` lcpr
						WHERE lcpr.parent = lcv.name
						LIMIT 1
					) AS party_name,
					lct.expense_account AS gst_code,
					0 AS gst_rate,
					lct.base_amount AS net_amount,
					lct.base_amount AS amount,
					0 AS taxless_total
				FROM
					`tabLanded Cost Voucher` AS lcv
					JOIN `tabLanded Cost Taxes and Charges` AS lct ON lct.parent = lcv.name
				WHERE
					lcv.docstatus = 1
					AND lct.expense_account IN %(accounts)s
					{lc_conditions}
				ORDER BY lcv.name, lcv.posting_date
				""",
				lc_params,
				as_dict=True,
			)
			p_sql_data = p_sql_data + landed_cost_data

		if expense_claim_accounts:
			ec_conditions = ""
			ec_params = {"accounts": tuple(expense_claim_accounts)}
			if filters.company:
				ec_conditions += " AND ec.company = %(company)s"
				ec_params["company"] = filters.company
			if from_date:
				ec_conditions += " AND ec.posting_date >= %(from_date)s"
				ec_params["from_date"] = from_date
			if to_date:
				ec_conditions += " AND ec.posting_date <= %(to_date)s"
				ec_params["to_date"] = to_date

			expense_claim_data = frappe.db.sql(
				f"""
				SELECT
					ec.posting_date AS date,
					'Expense Claim' AS transaction_type,
					ec.name AS name,
					ec.employee_name AS party_name,
					etc.account_head AS gst_code,
					etc.rate AS gst_rate,
					ec.total_claimed_amount AS net_amount,
					etc.tax_amount AS amount,
					ec.total_claimed_amount AS taxless_total
				FROM
					`tabExpense Claim` AS ec
					JOIN `tabExpense Taxes and Charges` AS etc ON etc.parent = ec.name
				WHERE
					ec.docstatus = 1
					AND etc.account_head IN %(accounts)s
					{ec_conditions}
				ORDER BY ec.name, ec.posting_date
				""",
				ec_params,
				as_dict=True,
			)
			p_sql_data = p_sql_data + expense_claim_data

		if advance_accounts:
			adv_conditions = ""
			adv_params = {"accounts": tuple(advance_accounts)}
			if filters.company:
				adv_conditions += " AND pe.company = %(company)s"
				adv_params["company"] = filters.company
			if from_date:
				adv_conditions += " AND pe.posting_date >= %(from_date)s"
				adv_params["from_date"] = from_date
			if to_date:
				adv_conditions += " AND pe.posting_date <= %(to_date)s"
				adv_params["to_date"] = to_date

			advance_data = frappe.db.sql(
				f"""
				SELECT
					pe.posting_date AS date,
					'Payment Entry (Advance)' AS transaction_type,
					pe.name AS name,
					pe.party_name AS party_name,
					atc.account_head AS gst_code,
					atc.rate AS gst_rate,
					(atc.base_total - atc.base_tax_amount) AS net_amount,
					atc.base_tax_amount AS amount,
					(atc.base_total - atc.base_tax_amount) AS taxless_total
				FROM
					`tabPayment Entry` AS pe
					JOIN `tabAdvance Taxes and Charges` AS atc ON atc.parent = pe.name
				WHERE
					pe.docstatus = 1
					AND atc.account_head IN %(accounts)s
					{adv_conditions}
				ORDER BY pe.name, pe.posting_date
				""",
				adv_params,
				as_dict=True,
			)
			p_sql_data = p_sql_data + advance_data

		if journal_entry_accounts:
			je_gst_conditions = ""
			je_gst_params = {"accounts": tuple(journal_entry_accounts)}
			if filters.company:
				je_gst_conditions += " AND je.company = %(company)s"
				je_gst_params["company"] = filters.company
			if from_date:
				je_gst_conditions += " AND je.posting_date >= %(from_date)s"
				je_gst_params["from_date"] = from_date
			if to_date:
				je_gst_conditions += " AND je.posting_date <= %(to_date)s"
				je_gst_params["to_date"] = to_date

			je_gst_data = frappe.db.sql(
				f"""
				SELECT
					je.posting_date AS date,
					'Journal Entry' AS transaction_type,
					je.name AS name,
					jea.party AS party_name,
					jea.account AS gst_code,
					0 AS gst_rate,
					0 AS net_amount,
					IFNULL(jea.debit_in_account_currency, 0) - IFNULL(jea.credit_in_account_currency, 0) AS amount,
					0 AS taxless_total
				FROM
					`tabJournal Entry` AS je
					JOIN `tabJournal Entry Account` AS jea ON jea.parent = je.name
				WHERE
					je.docstatus = 1
					AND jea.account IN %(accounts)s
					{je_gst_conditions}
				ORDER BY je.name, je.posting_date
				""",
				je_gst_params,
				as_dict=True,
			)
			p_sql_data = p_sql_data + je_gst_data

		box_5_balance_total = 0
		box_7_balance_total = 0
		box_5 = [
			{
				"transaction_type": "<b>Total for Box 5 Total value of taxable purchases (excluding GST)</b>",
				"heading": 1,
			}
		]
		p_total = 0
		purchase_row_without_gst = []
		purchase_invoice_with_tax = []
		purchase_invoice_with_tax_total = 0
		if p_sql_data:
			out_data.append(
				{"transaction_type": "Box 5 Total value of taxable purchases (excluding GST)", "heading": 1}
			)

			cp_sqldata = sort_rows(p_sql_data, order_by_date, order_by_supplier)
			for data in cp_sqldata:
				# if data.get('gst_code') in [sgst_details[0].get('box_1'), sgst_details[0].get('box_2'), sgst_details[0].get('box_3')]:
				data["amount"] = flt(data["amount"], 2)
				purchase_invoice_with_tax_total = purchase_invoice_with_tax_total + data["amount"]
				box_7_balance_total = box_7_balance_total + data.get("amount")
				data["balance"] = box_7_balance_total
				purchase_invoice_with_tax.append(data)
				cp_dict = data.copy()
				cp_dict["net_amount"] = 0
				cp_dict["amount"] = flt(cp_dict["taxless_total"], 2)
				box_5_balance_total = box_5_balance_total + cp_dict.get("amount")
				cp_dict["balance"] = box_5_balance_total
				purchase_row_without_gst.append(cp_dict)
				p_total = p_total + cp_dict.get("amount")
			box_5[0]["amount"] = flt(p_total, 2)
			purchase_invoice_with_tax_total = flt(purchase_invoice_with_tax_total, 2)
			out_data = out_data + purchase_row_without_gst + box_5
		if sales_invoice_with_tax:
			out_data.append(
				{
					"transaction_type": "Box 6 Output tax due",
					"heading": 1,
				}
			)

			out_data.extend(sales_invoice_with_tax)

			out_data.append(
				{
					"transaction_type": "<b>Total for Box 6 Output tax due</b>",
					"heading": 1,
					"amount": sales_invoice_with_tax_total,
				}
			)

		if purchase_invoice_with_tax:
			out_data.append(
				{
					"transaction_type": "Box 7 Input tax and refunds claimed",
					"heading": 1,
				}
			)

			out_data.extend(purchase_invoice_with_tax)

			out_data.append(
				{
					"transaction_type": "<b>Total for Box 7 Input tax and refunds claimed</b>",
					"heading": 1,
					"amount": purchase_invoice_with_tax_total,
				}
			)
		box_8 = []
		if purchase_invoice_with_tax or sales_invoice_with_tax:
			if sales_invoice_with_tax_total > purchase_invoice_with_tax_total:
				box_8 = [
					{
						"transaction_type": "<b>Box 8 Tax To Be Paid</b>",
						"heading": 1,
						"amount": sales_invoice_with_tax_total - purchase_invoice_with_tax_total,
					}
				]
			elif sales_invoice_with_tax_total < purchase_invoice_with_tax_total:
				box_8 = [
					{
						"transaction_type": "<b>Box 8 Tax To Be Claimed</b>",
						"heading": 1,
						"amount": purchase_invoice_with_tax_total - sales_invoice_with_tax_total,
					}
				]
			elif sales_invoice_with_tax_total == purchase_invoice_with_tax_total:
				box_8 = [
					{
						"transaction_type": "<b>Box 8 Tax</b>",
						"heading": 1,
						"amount": purchase_invoice_with_tax_total,
					}
				]
			out_data = out_data + box_8

		# for val in out_data:
		# 	frappe.msgprint(json.dumps(val['heading'], default=str))
		# 	if val['transaction_type'] == 'Box 3 Total value of standard-rated supplies (excluding GST)' and val['heading'] == 2:
		# 		val['amount'] = val['amount'] + total_jv
		# 		frappe.msgprint(json.dumps(val['amount'], default=str))

	return out_data