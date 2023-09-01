from erpnext.regional.france.pappers.api import PappersAPI


class PappersEntreprise(PappersAPI):
	def __init__(self, settings, company, connection):
		super(PappersEntreprise, self).__init__(settings)
		self.url = f"{self.base_url.rstrip('/')}/entreprise"
