from frappe.utils import add_months, cint, date_diff, flt, get_last_day, getdate, month_diff

from erpnext.assets.doctype.asset_depreciation_schedule.deppreciation_schedule_controller import (
	DepreciationScheduleController,
)


def get_depreciation_amount(sch: DepreciationScheduleController, row_idx):
	if sch.fb_row.depreciation_method in ("Straight Line", "Manual"):
		# @dokos(begin)
		if not sch.asset_doc.flags.increase_in_asset_life:
			# if the Depreciation Schedule is being prepared for the first time
			depreciation_amount = (
				flt(sch.fb_row.value_after_depreciation) - flt(sch.fb_row.expected_value_after_useful_life)
			) / (_date_difference(sch.asset_doc.to_date, sch.asset_doc.available_for_use_date) / 365)
			return depreciation_amount, None
		# @dokos(end)
		return sch.get_straight_line_depr_amount(row_idx)
	else:
		return sch.get_wdv_or_dd_depr_amount(row_idx)


def get_pro_rata_amt(sch: DepreciationScheduleController, from_date, to_date, original_schedule_date=None):
	days = date_diff(to_date, from_date) + 1
	months = month_diff(to_date, from_date)
	total_days = sch.get_total_days(original_schedule_date or to_date)
	dokos_depreciation_days = _date_difference(to_date, from_date) + 1  # @dokos
	return (sch.depreciation_amount * flt(dokos_depreciation_days)) / flt(total_days), days, months


def get_total_days(date, frequency):
	period_start_date = add_months(date, cint(frequency) * -1)
	if _is_last_day_of_the_month(date):
		period_start_date = get_last_day(period_start_date)

	return min(date_diff(date, period_start_date), 360)


def _is_last_day_of_the_month(date):
	last_day_of_the_month = get_last_day(date)

	return getdate(last_day_of_the_month) == getdate(date)


def _date_difference(to_date, from_date):
	"""
	Calculate a difference based on a 30 days per months rule
	"""
	day = getdate(from_date).day
	month = getdate(from_date).month

	if (month == 2 and day >= 28) or day > 30:
		day = 30

	first_month_diff = 30 - day

	return 30 * (getdate(to_date).month - month) + first_month_diff
