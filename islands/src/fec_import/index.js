import { mountVueIsland } from "@framework/ui/island";

import FecImport from "./FecImport.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: FecImport });
