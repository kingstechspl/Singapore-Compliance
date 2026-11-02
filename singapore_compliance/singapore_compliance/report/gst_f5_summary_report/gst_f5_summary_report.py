import frappe
from erpnext.accounts.report.financial_statements import get_data as financial_state_data
from erpnext.accounts.report.financial_statements import get_period_list
from erpnext.accounts.utils import get_fiscal_year
from frappe import _
from frappe.utils import flt


def execute(filters=None):
	columns = get_columns(filters)
	data = get_data(filters)
	return columns, data


def get_columns(filters=None):
	columns = [
		{"fieldname": "transaction_type", "label": _("Transaction Type"), "fieldtype": "Data", "width": 1000},
		{"fieldname": "amount", "label": _("AMOUNT"), "fieldtype": "Currency", "width": 200},
	]
	return columns


def get_data(filters=None):
	if not filters:
		filters = {}
	out_data = []
	acc_diff = 0
	from_date = filters.get("from_date")
	to_date = filters.get("to_date")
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
			"other_income",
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
	if not sgst_details:
		return []
	
	acc_diff = get_account_data(filters, sgst_details)
	if sgst_details and (
		sgst_details[0].get("box_1")
		or sgst_details[0].get("box_2")
		or sgst_details[0].get("box_3")
		or sgst_details[0].get("bank_interest_income")
		or sgst_details[0].get("realised_exchange_gainloss")
	):
		jv_query = """
			SELECT
				je.name AS name,
				jea.account AS account,
				sum(jea.debit_in_account_currency) AS debit,
				sum(jea.credit_in_account_currency) AS credit
			FROM
				`tabJournal Entry` AS je 
			LEFT JOIN
				`tabJournal Entry Account` AS jea on jea.parent=je.name

			WHERE
				jea.parent = je.name
				AND (jea.account = %s OR jea.account = %s)
				AND je.docstatus = 1
			"""
		
		jv_filters = [
			sgst_details[0].get("bank_interest_income"),
			sgst_details[0].get("realised_exchange_gainloss"),
		]

		if filters.company:
			jv_query += " AND je.company = %s"
			jv_filters.append(filters.company)

		if from_date:
			jv_query += " AND je.posting_date >= %s"
			jv_filters.append(from_date)

		if to_date:
			jv_query += " AND je.posting_date <= %s"
			jv_filters.append(to_date)

		jv_query += " GROUP BY jea.account, je.name"
		jv_data = frappe.db.sql(jv_query, tuple(jv_filters), as_dict=True)
		total_jv = 0
		for data in jv_data:
			data["amount"] = flt(data.get("debit") or data.get("credit"), 2)
			k = data.get("debit") - data.get("credit")
			total_jv = total_jv + k
		py_query = """
			SELECT
				pe.name AS name,
				pe.party_name AS party_name,
				ped.amount AS amount,
				ped.account AS account

			FROM
				`tabPayment Entry` AS pe 
			LEFT JOIN
				`tabPayment Entry Deduction` AS ped on ped.parent=pe.name
			WHERE
				ped.parent = pe.name
				AND (ped.account = %s OR ped.account = %s)
				AND pe.docstatus = 1
			"""
		
		py_filters = [
			sgst_details[0].get("bank_interest_income"),
			sgst_details[0].get("realised_exchange_gainloss"),
		]
		
		if filters.company:
			py_query += " AND pe.company = %s"
			py_filters.append(filters.company)

		if from_date:
			py_query += " AND pe.posting_date >= %s"
			py_filters.append(from_date)

		if to_date:
			py_query += " AND pe.posting_date <= %s"
			py_filters.append(to_date)

		py_query += " GROUP BY ped.account, pe.name"
		py_data = frappe.db.sql(py_query, tuple(py_filters), as_dict=True)
		total_py = 0
		for data in py_data:
			data["amount"] = flt(data.get("amount"), 2)
			k = data.get("amount")
			total_py = total_py + k
		query = """
		SELECT
			st.account_head AS gst_code,
			st.base_tax_amount as amount,
			IF(st.included_in_print_rate, si.net_total, si.base_total) as taxless_total
		FROM
			`tabSales Invoice` AS si,
			`tabSales Taxes and Charges` AS st
		WHERE
			st.parent=si.name AND si.docstatus = 1 AND st.parenttype = "Sales Invoice"
			"""
		si_filters = []

		if filters.company:
			query += " AND si.company = %s"
			si_filters.append(filters.company)

		if from_date:
			query += " AND si.posting_date >= %s"
			si_filters.append(from_date)

		if to_date:
			query += " AND si.posting_date <= %s"
			si_filters.append(to_date)

		sql_data = frappe.db.sql(query, tuple(si_filters), as_dict=True)
		out_data = []
		sales_invoice_with_tax = []
		sales_invoice_with_tax_total = 0
		box_1_total = 0
		box_2_total = 0
		box_3_total = 0
		total = 0
		if sql_data:
			cp_sqldata = sql_data.copy()
			for data in cp_sqldata:
				if data.get("gst_code") in [
					sgst_details[0].get("box_1"),
					sgst_details[0].get("box_2"),
					sgst_details[0].get("box_3"),
				]:
					data["amount"] = flt(data["amount"], 2)
					sales_invoice_with_tax_total = sales_invoice_with_tax_total + data["amount"]
					sales_invoice_with_tax.append(data)
				cp_dict = data.copy()
				cp_dict["amount"] = flt(cp_dict["taxless_total"], 2)
				if data.get("gst_code") == sgst_details[0].get("box_1"):
					total = total + cp_dict.get("amount")
					box_1_total = box_1_total + cp_dict.get("amount")
				elif data.get("gst_code") == sgst_details[0].get("box_2"):
					total = total + cp_dict.get("amount")
					box_2_total = box_2_total + cp_dict.get("amount")
				elif data.get("gst_code") == sgst_details[0].get("box_3"):
					total = total + cp_dict.get("amount")
					box_3_total = box_3_total + cp_dict.get("amount")
		box_1_total = flt(box_1_total, 2)
		box_2_total = flt(box_2_total, 2)
		sales_invoice_with_tax_total = flt(sales_invoice_with_tax_total, 2)
		box_1_total_line = [
			{
				"transaction_type": "Box 1 Total value of standard-rated supplies (excluding GST)",
				"heading": 1,
				"amount": box_1_total,
			}
		]
		box_2_total_line = [
			{
				"transaction_type": "Box 2 Total value of zero-rated supplies (excluding GST)",
				"heading": 1,
				"amount": box_2_total,
			}
		]
		box_3_display_amount = abs(box_3_total + total_jv + total_py)
		box_3_total_line = [
			{
				"transaction_type": "Box 3 Total value of exempt supplies (excluding GST)",
				"heading": 1,
				"amount": box_3_display_amount,
			}
		]
		total = box_1_total + box_2_total + box_3_display_amount
		out_data = box_1_total_line + box_2_total_line + box_3_total_line
		out_data.append(
			{"transaction_type": "Box 4 Total (Box 1, Box 2, Box 3)", "heading": 1, "amount": total}
		)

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
					ittd.tax_type AS gst_code,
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
					pt.account_head AS gst_code,
					IFNULL((pi.base_net_amount / NULLIF(p.base_net_total, 0)) * pt.base_tax_amount, 0) AS amount,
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
					pt.account_head AS gst_code,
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
					pt.account_head AS gst_code,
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
				""",
				date_params,
				as_dict=True,
			)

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
					lct.expense_account AS gst_code,
					lct.base_amount AS amount,
					0 AS taxless_total
				FROM
					`tabLanded Cost Voucher` AS lcv
					JOIN `tabLanded Cost Taxes and Charges` AS lct ON lct.parent = lcv.name
				WHERE
					lcv.docstatus = 1
					AND lct.expense_account IN %(accounts)s
					{lc_conditions}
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
					etc.account_head AS gst_code,
					etc.tax_amount AS amount,
					ec.total_claimed_amount AS taxless_total
				FROM
					`tabExpense Claim` AS ec
					JOIN `tabExpense Taxes and Charges` AS etc ON etc.parent = ec.name
				WHERE
					ec.docstatus = 1
					AND etc.account_head IN %(accounts)s
					{ec_conditions}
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
					atc.account_head AS gst_code,
					atc.base_tax_amount AS amount,
					(atc.base_total - atc.base_tax_amount) AS taxless_total
				FROM
					`tabPayment Entry` AS pe
					JOIN `tabAdvance Taxes and Charges` AS atc ON atc.parent = pe.name
				WHERE
					pe.docstatus = 1
					AND atc.account_head IN %(accounts)s
					{adv_conditions}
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
					jea.account AS gst_code,
					IFNULL(jea.debit_in_account_currency, 0) - IFNULL(jea.credit_in_account_currency, 0) AS amount,
					0 AS taxless_total
				FROM
					`tabJournal Entry` AS je
					JOIN `tabJournal Entry Account` AS jea ON jea.parent = je.name
				WHERE
					je.docstatus = 1
					AND jea.account IN %(accounts)s
					{je_gst_conditions}
				""",
				je_gst_params,
				as_dict=True,
			)
			p_sql_data = p_sql_data + je_gst_data

		box_5_balance_total = 0
		box_7_balance_total = 0
		box_5 = [
			{
				"transaction_type": "Total for Box 5 Total value of taxable purchases (excluding GST)",
				"heading": 1,
				"amount": 0,
			}
		]
		p_total = 0
		purchase_invoice_with_tax = []
		purchase_invoice_with_tax_total = 0
		if p_sql_data:
			# out_data = out_data + [{'transaction_type':'Box 5 Total value of taxable purchases (excluding GST)', 'heading':1}]
			cp_sqldata = p_sql_data.copy()
			for data in cp_sqldata:
				# if data.get('gst_code') in [sgst_details[0].get('box_1'), sgst_details[0].get('box_2'), sgst_details[0].get('box_3')]:
				data["amount"] = flt(data["amount"], 2)
				purchase_invoice_with_tax_total = purchase_invoice_with_tax_total + data["amount"]
				box_7_balance_total = box_7_balance_total + data.get("amount")
				data["balance"] = box_7_balance_total
				purchase_invoice_with_tax.append(data)
				cp_dict = data.copy()
				cp_dict["amount"] = flt(cp_dict["taxless_total"], 2)
				box_5_balance_total = box_5_balance_total + cp_dict.get("amount")
				cp_dict["balance"] = box_5_balance_total
				p_total = p_total + cp_dict.get("amount")
			box_5[0]["amount"] = flt(p_total, 2)
			purchase_invoice_with_tax_total = flt(purchase_invoice_with_tax_total, 2)
		out_data = out_data + box_5
		box_6 = [{"transaction_type": "Total for Box 6 Output tax due", "heading": 1, "amount": 0}]
		if sales_invoice_with_tax:
			box_6[0]["amount"] = sales_invoice_with_tax_total
			# out_data = out_data + [{'transaction_type':'Total for Box 6 Output tax due', 'heading':1, 'amount':sales_invoice_with_tax_total}]
		box_7 = [
			{"transaction_type": "Total for Box 7 Input tax and refunds claimed", "heading": 1, "amount": 0}
		]
		if purchase_invoice_with_tax:
			box_7[0]["amount"] = purchase_invoice_with_tax_total
			# out_data = out_data + [{'transaction_type':'Total for Box 7 Input tax and refunds claimed', 'heading':1, 'amount':purchase_invoice_with_tax_total}]
		out_data = out_data + box_6 + box_7
		box_8 = [{"transaction_type": "Box 8 Tax", "heading": 1, "amount": 0}]
		if purchase_invoice_with_tax or sales_invoice_with_tax:
			if sales_invoice_with_tax_total > purchase_invoice_with_tax_total:
				box_8[0]["transaction_type"] = "Box 8 Tax To Be Paid"
				box_8[0]["amount"] = sales_invoice_with_tax_total - purchase_invoice_with_tax_total
				# box_8 = [{'transaction_type':'Box 8 Tax To Be Paid', 'heading':1, 'amount': sales_invoice_with_tax_total-purchase_invoice_with_tax_total}]
			elif sales_invoice_with_tax_total < purchase_invoice_with_tax_total:
				box_8[0]["transaction_type"] = "Box 8 Tax To Be Claimed"
				box_8[0]["amount"] = purchase_invoice_with_tax_total - sales_invoice_with_tax_total
				# box_8 = [{'transaction_type':'Box 8 Tax To Be Claimed', 'heading':1, 'amount': purchase_invoice_with_tax_total-sales_invoice_with_tax_total}]
			elif sales_invoice_with_tax_total == purchase_invoice_with_tax_total:
				box_8 = [
					{"transaction_type": "Box 8 Tax", "heading": 1, "amount": purchase_invoice_with_tax_total}
				]
		box_9 = [
			{"transaction_type": "Total value of goods imported under this scheme", "heading": 1, "amount": 0}
		]
		box_10 = [{"transaction_type": "Total value of tourist refund claimed", "heading": 1, "amount": 0}]
		box_11 = [{"transaction_type": "Total value of bad debts relief", "heading": 1, "amount": 0}]
		box_12 = [{"transaction_type": "Pre-registration claims", "heading": 1, "amount": 0}]
		box_13 = [{"transaction_type": "Revenue", "heading": 1, "amount": acc_diff}]
		out_data = out_data + box_8 + box_9 + box_10 + box_11 + box_12 + box_13
	return out_data


def get_account_data(filters, sgst_details):
	total = 0
	other_income_total = 0
	acc_diff = 0

	if not filters.from_date or not filters.to_date:
		return 0

	if sgst_details and not sgst_details[0].get("other_income"):
		return 0

	from_fiscal_year = get_fiscal_year(filters.from_date, company=filters.company)[0]
	to_fiscal_year = get_fiscal_year(filters.to_date, company=filters.company)[0]

	period_list = get_period_list(
		from_fiscal_year,
		to_fiscal_year,
		filters.from_date,
		filters.to_date,
		"Date Range",
		"Yearly",
		company=filters.company,
	)

	period_list_filter = frappe._dict(
		{
			"from_fiscal_year": from_fiscal_year,
			"to_fiscal_year": to_fiscal_year,
			"period_start_date": filters.from_date,
			"period_end_date": filters.to_date,
			"periodicity": "Yearly",
			"filter_based_on": "Fiscal Year",
			"company": filters.company,
			"accumulated_values": 1,
			"cost_center": [],
			"include_default_book_entries": 1,
			"division": [],
			"project": [],
			"presentation_currency": frappe.db.get_single_value("Global Defaults", "default_currency"),
		}
	)

	income = financial_state_data(
		filters.company,
		"Income",
		"Credit",
		period_list,
		filters=period_list_filter,
		accumulated_values=0,
		ignore_closing_entries=True,
		ignore_accumulated_values_for_fy=True,
	)

	for inc in income:
		account_name = clean_name(inc.get("account_name", ""))
		if account_name == "Total Income (Credit)":
			total = inc.get("total")
		if inc.get("account") == sgst_details[0].get("other_income"):
			other_income_total = inc.get("total")
	acc_diff = float(total) - float(other_income_total)

	return acc_diff


def clean_name(val):
	if not val:
		return ""
	return val.replace('"', "").replace("'", "").strip()
