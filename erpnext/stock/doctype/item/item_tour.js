frappe.tour["Item"] = {
	en: [
		{
			fieldname: "item_code",
			title: "Item Code",
			description: __(
				"Enter an Item Code, the name will be auto-filled the same as Item Code on clicking inside the Item Name field."
			),
		},
		{
			fieldname: "item_group",
			title: "Item Group",
			description: __("Select an Item Group."),
		},
		{
			fieldname: "is_stock_item",
			title: "Maintain Stock",
			description: __(
				"If you are maintaining stock of this Item in your Inventory, ERPNext will make a stock ledger entry for each transaction of this item."
			),
		},
		{
			fieldname: "include_item_in_manufacturing",
			title: "Include Item in Manufacturing",
			description: __(
				"This is for raw material Items that'll be used to create finished goods. If the Item is an additional service like 'washing' that'll be used in the BOM, keep this unchecked."
			),
		},
		{
			fieldname: "opening_stock",
			title: "Opening Stock",
			description: __("Enter the opening stock units."),
		},
		{
			fieldname: "valuation_rate",
			title: "Valuation Rate",
			description: __(
				"There are two options to maintain valuation of stock. FIFO (first in - first out) and Moving Average. To understand this topic in detail please visit <a href='https://docs.erpnext.com/docs/v14/user/manual/en/stock/articles/calculation-of-valuation-rate-in-fifo-and-moving-average' target='_blank'>Item Valuation, FIFO and Moving Average.</a>"
			),
		},
		{
			fieldname: "standard_rate",
			title: "Standard Selling Rate",
			description: __(
				"When creating an Item, entering a value for this field will automatically create an Item Price at the backend."
			),
		},
		{
			fieldname: "item_defaults",
			title: "Item Defaults",
			description: __(
				"In this section, you can define Company-wide transaction-related defaults for this Item. Eg. Default Warehouse, Default Price List, Supplier, etc."
			),
		},
	],
	fr: [
		{
			fieldname: "item_code",
			description:
				"Vous pouvez associer chaque article à un code et leur donner un nom plus fonctionnel. Ex. code article :  ABC-I00001 / nom produit :  Produit A ou vous pouvez également mettre un libellé dans le champ code de l'article et dans le nom de l'article. Dans ce cas l'article aura un code identique à son libellé.",
		},
		{
			fieldname: "item_group",
			description:
				"Les groupes d'articles permettent de catégoriser vos articles. Il ont également l'avantage de permettre la simplification du paramétrage des comptes comptable et de la TVA applicables à vos articles. ",
		},
		{
			fieldname: "stock_uom",
			description:
				"Unité de mesure par défaut (UDM) : Il s'agit de l'unité de mesure par défaut que vous utiliserez pour votre produit (Kg, Mètres,Jour, Demi-journée, etc). Configurer > Données de base > Unité de mesure. ",
		},
		{
			fieldname: "disabled",
			description:
				"Cochez si vous voulez désactiver l'article. Il ne pourra plus être sélectionné dans aucune transaction.",
		},
		{
			fieldname: "brand",
			description:
				"Si vous avez plusieurs marques, enregistrez-les sous Vente > Marque et présélectionnez-les lors du remplissage d'un nouvel article.",
		},
		{
			fieldname: "purchase_uom",
			description: "Unité De Mesure par défaut qui sera utilisée dans les transactions d'achat.",
		},
		{
			fieldname: "is_sales_item",
			description:
				"Si cette option n'est pas cochée, vous ne pourrez pas utiliser cet article dans les transactions de vente.",
		},
		{
			fieldname: "max_discount",
			description:
				"Vous pouvez définir la remise maximale en % à appliquer à un article. Ex: si vous définissez 20%, vous ne pouvez pas vendre cet article avec une remise supérieure à 20%.",
		},
		{
			fieldname: "is_recurring_item",
			description:
				"Si cette option est cochée, vous allez pour choisir une ou des périodes de récurrence pour cet article.",
		},
	],
};
