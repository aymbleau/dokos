frappe.tour["Contract"] = {
	fr: [
		{
			fieldname: "party_type",
			description: "Sélectionnez le type de tiers auquel le contrat est destiné.",
		},
		{
			fieldname: "party_name",
			description: "Choisissez le tiers auquel le contrat est destiné.",
		},
		{
			fieldname: "party_user",
			description:
				"Indiquez la personne (utilisateur) avec laquelle vous signez ce contrat, si vous lui avez créé un compte sur Dokos.",
		},
		{
			fieldname: "is_signed",
			description:
				"<ul><li>Non signé : le contrat n'a pas encore été signé par le client.</li><li>Actif : Le contrat a été signé et est actif pendant la période du contrat.</li><li>Inactif : Le contrat est hors de la période du contrat et n'est plus valide.</li></ul>",
		},
		{
			fieldname: "start_date",
			description: "Précisez la date de début et de fin de validité du contrat.",
		},
		{
			fieldname: "contract_template",
			description:
				"Sélectionnez un modèle de contrat pour récupérer ses conditions. Vous pouvez créer plusieurs modèles selon vos besoins.",
		},
		{
			fieldname: "contract_terms",
			description: "Saisissez ou modifiez les termes du contrat.",
		},
		{
			fieldname: "requires_fulfilment",
			description:
				"Si le contrat nécessite une exécution de la part du fournisseur, vous pouvez enregistrer les détails dans le tableau des conditions d'exécution.",
		},
		{
			fieldname: "document_type",
			description:
				"Le contrat peut être lié à une transaction dans Dokos. Sélectionnez le type de transaction (Type de document) et le document spécifique (Nom du document).",
		},
	],
};
