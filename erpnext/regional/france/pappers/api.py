import json

import frappe
import requests


class PappersAPI:
	def __init__(self):
		global_settings = frappe.get_single("Global Defaults")
		self.token = global_settings.get_password("api_token")

		self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"}
		self.base_url = "https://api.pappers.fr/v2/"
		self.session = requests.Session()

	def get(self, **kwargs):
		return self.session.get(self.url, headers=self.headers, params=kwargs.get("params")).json()

	def post(self, **kwargs):
		res = self.session.post(
			self.url, headers=self.headers, data=json.dumps(kwargs.get("data")), params=kwargs.get("params")
		)

		try:
			return res.json()
		except Exception:
			frappe.log_error(res.text, "POST Response error")
			return res

	def patch(self, **kwargs):
		return self.session.put(
			self.url, headers=self.headers, data=json.dumps(kwargs.get("data")), params=kwargs.get("params")
		).json()

	def delete(self):
		return self.session.delete(self.url, headers=self.headers)
