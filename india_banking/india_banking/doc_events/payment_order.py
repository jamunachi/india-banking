import ast

import frappe
from frappe import _, parse_json


@frappe.whitelist()
def cancel_pending_payments(data):
	if isinstance(data, str) or isinstance(data, dict):
		data = parse_json(data)

	success_count = 0
	for d in data:
		d = parse_json(d)
		if d.row_name:
			if d.status == "Failed":
				frappe.db.set_value(
					"Payment Order Summary",
					d.row_name,
					{"payment_status": "Failed", "payment_initiated": 1},
				)

				if d.payment_entry:
					payment_entry_doc = frappe.get_doc("Payment Entry", d.payment_entry)
					if payment_entry_doc.docstatus == 1:
						payment_entry_doc.cancel()

				process_payment_requests(d.row_name)

				success_count += 1
	if success_count:
		frappe.msgprint(_(f"{success_count} payment(s) updated"))


def process_payment_requests(payment_order_summary):
	pos = frappe.get_doc("Payment Order Summary", payment_order_summary)

	summary_references = ast.literal_eval(pos.summary_references)
	for reference in summary_references:
		payment_request = frappe.get_value(
			"Payment Order Reference", reference, "payment_request"
		)
		if payment_request:
			pr_doc = frappe.get_doc("Payment Request", payment_request)
			pr_doc.check_if_payment_entry_exists()
			pr_doc.set_as_cancelled()
			pr_doc.db_set("docstatus", 2)


@frappe.whitelist()
def make_payment_entries(payment_order, summary_name=None):
	payment_order_doc = frappe.get_doc("Payment Order", payment_order)
	"""create entry"""
	for row in payment_order_doc.summary:
		if summary_name and summary_name != row.name:
			continue
		try:
			create_outward_payment_entry(
				payment_order_doc.name, payment_order_doc.company_bank_account, row.name
			)
		except Exception as e:
			log_id = frappe.log_error(
				f"Payment Entry Creation Failed for {row.name} in Payment Order {payment_order}",
				frappe.get_traceback(),
			)
			frappe.db.set_value(
				"Payment Order Summary",
				row.name,
				"payment_entry_creation_failed_reason",
				f"Error Log({log_id}: {e})",
			)


def create_outward_payment_entry(payment_order, company_bank_account, summary_name):
	summary_references = frappe.get_value(
		"Payment Order Summary", summary_name, "summary_references"
	)
	if not summary_references:
		frappe.throw(
			_("No references found for Payment Order Summary {0}").format(summary_name)
		)

	summary_references = ast.literal_eval(summary_references)

	success_payment_entries = []
	existing_payment_entries = []

	for reference in summary_references:
		payment_request, payment_entry = frappe.get_value(
			"Payment Order Reference", reference, ["payment_request", "payment_entry"]
		)
		if payment_entry:
			existing_payment_entries.append(payment_entry)
			frappe.msgprint(
				_(
					"Payment Entry already exists for Payment Order Reference {0}"
				).format(reference)
			)
			continue

		if not payment_request:
			# ignore payment entry creation if payment request is not found
			frappe.msgprint(
				_("Payment Request not found for Payment Order Reference {0}").format(
					reference
				)
			)
			continue

		payment_request = frappe.get_doc("Payment Request", payment_request)
		payment_entry = payment_request.create_payment_entry(
			submit=True, payment_order=payment_order, bank_account=company_bank_account
		)
		if payment_entry:
			success_payment_entries.append(payment_entry)
			frappe.db.set_value(
				"Payment Order Reference",
				reference,
				"payment_entry",
				payment_entry.name,
			)

	if success_payment_entries:
		success_payment_entries.extend(existing_payment_entries)
		frappe.db.set_value(
			"Payment Order Summary",
			summary_name,
			"payment_entry",
			", ".join(set(success_payment_entries)),
		)
		frappe.msgprint(
			_(
				"Payment Entries created successfully for Payment Order Summary {0}"
			).format(summary_name)
		)
	else:
		frappe.msgprint(
			_("No Payment Entries were created for Payment Order Summary {0}").format(
				summary_name
			)
		)
