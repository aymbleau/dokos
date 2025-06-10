from erpnext.regional.france.pappers.api import PappersAPI


class PappersJetons(PappersAPI):
	def __init__(self):
		super().__init__()
		self.url = f"{self.base_url.rstrip('/')}/suivi-jetons"

	def get_jetons(self):
		return self.get()
