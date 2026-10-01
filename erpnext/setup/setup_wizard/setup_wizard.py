# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import frappe
from frappe import _

from .operations import install_fixtures as fixtures


def get_setup_stages(args=None):
	stages = [
		{
			"status": _("Setting up the basics"),
			"fail_msg": _("We couldn't set up the basics"),
			"tasks": [{"fn": stage_fixtures, "args": args, "fail_msg": _("We couldn't set up the basics")}],
		},
		{
			"status": _("Creating your company"),
			"fail_msg": _("We couldn't create your company"),
			"tasks": [{"fn": setup_company, "args": args, "fail_msg": _("We couldn't create your company")}],
		},
		{
			"status": _("Applying recommended settings"),
			"fail_msg": _("We couldn't apply the recommended settings"),
			"tasks": [
				{
					"fn": setup_defaults,
					"args": args,
					"fail_msg": _("We couldn't apply the recommended settings"),
				},
			],
		},
		{
			"status": _("Personalizing your setup"),
			"fail_msg": _("We couldn't personalize your setup"),
			"tasks": [
				{
					"fn": capture_user_persona,
					"args": args,
					"fail_msg": _("We couldn't personalize your setup"),
				}
			],
		},
	]

	if args.get("setup_demo"):
		stages.append(
			{
				"status": _("Adding demo data"),
				"fail_msg": _("We couldn't add the demo data"),
				"tasks": [{"fn": setup_demo, "args": args, "fail_msg": _("We couldn't add the demo data")}],
			}
		)

	return stages


def stage_fixtures(args):
	fixtures.install(args.get("country"))


def setup_company(args):
	fixtures.install_company(args)


def setup_defaults(args):
	fixtures.install_defaults(frappe._dict(args))


# def setup_demo(args):  # nosemgrep @dokos
# 	setup_demo_data(args.get("company_name"))


# Only for programmatical use
def setup_complete(args=None):
	stage_fixtures(args)
	setup_company(args)
	setup_defaults(args)
