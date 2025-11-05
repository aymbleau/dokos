frappe.tour["Subscription"] = {
	fr: [
		{
			fieldname: "customer",
			description: "Client auquel s'applique cet abonnement",
		},
		{
			fieldname: "recurrence_period",
			description:
				"Choisir une période de récurrence prédéfinie ou en créer une nouvelle.<br>Le lien → permet d’accéder aux détails de la facturation.",
		},
		{
			fieldname: "generate_invoice_at_period_start",
			description: `- Case cochée : Génère une facture au début de la période: Paiement à échoir<br>
				- Case décochée : Génère une facture à la fin de la période: Paiement à terme échu.<br>
				- Cette case est cochée par défaut, il faut se rendre sur le lien → période de récurrence pour faire cette modification`,
		},
		{
			fieldname: "plans",
			description:
				"Pour un article récurrent, aucune date n'est à renseigner. Ce champ est à remplir lorsque vous souhaitez facturer ponctuellement des articles. Pour facturer une fois, mettre une date de début et de fin identique, si vous souhaitez facturer votre article plusieurs mois, mettre une date de début puis une date fin qui corresponds à la période que vous souhaitez facturer.",
		},
		{
			fieldname: "no_automatic_payment",
			description: "Cette case permet de suspendre les paiement automatiques.",
		},
		{
			fieldname: "terms_and_conditions",
			description:
				"Vous pouvez créer un modèle de termes et conditions applicable aux factures générées par cet abonnement.",
		},
	],
};
