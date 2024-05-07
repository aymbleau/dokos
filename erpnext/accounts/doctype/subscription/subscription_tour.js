frappe.tour["Subscription"] = {
	fr: [
		{
			fieldname: "customer",
			description: "Client auquel s'applique cet abonnement",
			next_step_tab: "venue_management_tab",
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
			fieldname: "terms_and_conditions",
			description:
				"Vous pouvez créer un modèle de termes et conditions et le modifier en fonction des spécificités de la transaction.",
		},
		{
			fieldname: "booking_credits_allocation",
			description: `Vous pouvez définir des règles d'allocation de crédits.<br>
				Indiquez le type de crédits, la quantité, la récurrence et l'expiration de ceux-ci, ce qui veut dire que s'il ne sont pas consommés avant cette date, ils seront perdus.<br>
				En laissant cette case vide, ils n'auront pas de date d'expiration.`,
		},
	],
};

// frappe.tour["Subscription"] = [
// 	{
// 		fieldname: "customer",
// 		title: __("Customer"),
// 		description: __("Select the customer that will be associated with this subscription."),
// 	},
// 	{
// 		fieldname: "company",
// 		title: "Company",
// 		description: "Indicate the company assigned to the subscription. This field is important if your Dokos instance manages several companies.",
// 	},
// 	{
// 		fieldname: "start",
// 		title: "Start date of the subscription",
// 		description: "Set the start date of the subscription.",
// 	},
// 	{
// 		fieldname: "subscription_period",
// 		title: "Subscription Period",
// 		description: "In this section you can define several dates. The start date of the subscription, the start of the trial period, the start date of the current billing period and the start date of the current billing period.",
// 	},
// 	{
// 		fieldname: "generate_invoice_at_period_start",
// 		title: "Submit invoice automatically",
// 		description: "If the box is checked, then a sales invoice will be generated at the beginning of the period.",
// 	},
// 	{
// 		fieldname: "submit_invoice",
// 		title: "Submit invoice automatically",
// 		description: "If the box is checked, then the invoice will be automatically validated when it is edited.",
// 	},
// 	{
// 		fieldname: "billing_interval",
// 		title: "Billing Interval",
// 		description: "Set the billing interval for this subscription. Choose between billing by Day, Week, Month or Year.",
// 	},
// 	{
// 		fieldname: "billing_interval_count",
// 		title: "Billing Interval Count",
// 		description: "Define a billing frequency. By default this value is 1. This corresponds to one invoice per interval. For example, if you specify a frequency of 2 with a monthly interval then there will be 2 invoices per month.",
// 	},
// 	{
// 		fieldname: "subscription_plan",
// 		title: "Subscription Plan",
// 		description: "Define a subscription plan for your new subscription. This is to use a subscription format that you have already defined in 'Location > Subscription > Subscription plan'. The subscription plan allows you to edit subscriptions more quickly by using a plan that you have designed.",
// 	},
// 	{
// 		fieldname: "plans",
// 		title: "Plans",
// 		description: "In the Plans table, indicate the items and quantities that will be part of the subscription. Add the quantities. The price will be generated automatically if a price list has been created for the item. Note: You can change the price yourself. Go to 'Edit > Pricing > Fixed unit price.",
// 	},
// 	{
// 		fieldname: "tax_template",
// 		title: "Sales Taxes and Charges Template",
// 		description: "This is where you indicate the taxes and sales charges that will be applied to the items you sell. For example, the item will be taxed at 20% (VAT collected at 20%).",
// 	},
// 	{
// 		fieldname: "shipping_rule",
// 		title: "Shipping Rule",
// 		description: "Choose a shipping rule template. It allows you to define the cost of delivering the product to the customer.You can define different shipping rules or a fixed shipping amount for the same item in different territories.",
// 	},
// 	{
// 		fieldname: "apply_additional_discount",
// 		title: "Apply Additional Discount On",
// 		description: "Choose if you want to make a discount on the total TTC or the total HT of the subscription.",
// 	},
// 	{
// 		fieldname: "additional_discount_percentage",
// 		title: "Additional DIscount Percentage",
// 		description: "Indicate the additional discount percentage or a discount amount (in the next field).",
// 	},
// 	{
// 		fieldname: "additional_discount_amount",
// 		title: "Additional DIscount Amount",
// 		description: "Indicate the amount discount percentage or a discount percentage (in the previous field).",
// 	},
// 	{
// 		fieldname: "terms_and_conditions",
// 		title: "Terms and conditions",
// 		description: "Specify a Terms and Conditions template for this subscription",
// 	}
// ]
