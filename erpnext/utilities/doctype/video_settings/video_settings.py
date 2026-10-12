# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from pyyoutube import Api, PyYouTubeException


class VideoSettings(Document):
	def validate(self):
		self.validate_youtube_api_key()

	def validate_youtube_api_key(self):
		if self.enable_youtube_tracking and self.api_key:
			try:
				Api(api_key=self.api_key).get_i18n_languages(parts="snippet")
			except Exception:
				title = _("Failed to Authenticate the API key.")
				self.log_error(title)
				frappe.throw(title + " Please check the error logs.", title=_("Invalid Credentials"))
