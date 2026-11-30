// The island entry for this page. Desk imports this module and calls `mount`.
import { mountVueIsland } from "@framework/ui/island";

import Page from "./accounting_integrations.vue";
import "./accounting_integrations.css";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
