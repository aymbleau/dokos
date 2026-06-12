# Copyright (c) 2022, Dokos SAS and contributors
# For license information, please see license.txt

from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast


def execute(filters=None):
	forecast = CashFlowForecast(filters).run()
	return forecast.columns, forecast.rows, None, forecast.chart
