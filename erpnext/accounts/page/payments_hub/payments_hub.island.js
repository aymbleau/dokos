// Copyright (c) 2026, Dokos SAS and Contributors
// For license information, please see license.txt

// @dokos: the Payments Hub is a Frappe UI page. Framework's page-island build compiles this
// folder, and desk mounts it in a shadow root with the route below the page as props
// (frappe/ui/island/decisions/0012-a-desk-page-can-be-an-island.md).
import { mountVueIsland } from "@framework/ui/island";

import { setLocale } from "./lib/format";
import Page from "./payments_hub.vue";
import "./payments_hub.css";

export const mount = (el, context) => {
	setLocale(window.frappe?.boot?.lang);
	return mountVueIsland(el, { ...context, component: Page });
};
