// Must come first: frappe-ui resolves the fetcher on the first synchronous line of its
// resources; without it `createResource` skips the /api/method prefix and the CSRF header.
import { setConfig, frappeRequest, portalTargetKey } from "frappe-ui";
setConfig("resourceFetcher", frappeRequest);

/**
 * frappeRequest reads `window.csrf_token`; the desk only ever sets `frappe.csrf_token`.
 * A getter, not a copy: the desk rewrites its token when the session is refreshed.
 */
interface DeskWindow {
  csrf_token?: string;
  frappe?: { csrf_token?: string; boot?: { lang?: string } };
}
function bridgeCsrfToken(): void {
  const desk = window as unknown as DeskWindow;
  if (desk.csrf_token || !desk.frappe) return;
  Object.defineProperty(window, "csrf_token", {
    get: () => (window as unknown as DeskWindow).frappe?.csrf_token,
    set: (value: string) => {
      const frappe = (window as unknown as DeskWindow).frappe;
      if (frappe) frappe.csrf_token = value;
    },
    configurable: true,
  });
}
bridgeCsrfToken();

import { createApp, type App as VueApp } from "vue";
import App from "./App.vue";
import { setLocale } from "./lib/format";
import type { Filters } from "./types";
import "./style.css";

const ROOT_ID = "cash-flow-forecast";

export interface MountProps {
  company?: string;
  filters?: Partial<Filters>;
  /** called when the user navigates to a desk route from inside the widget */
  onNavigate?: (route: string) => void;
}

const instances = new WeakMap<
  HTMLElement,
  { app: VueApp; observer: MutationObserver }
>();

/**
 * All of the widget's CSS is scoped to #cash-flow-forecast, so the theme has to be *on*
 * that element: mirror the desk's `data-theme` and keep following it.
 */
function mirrorTheme(root: HTMLElement): MutationObserver {
  const apply = () => {
    const theme =
      document.documentElement.getAttribute("data-theme") || "light";
    root.setAttribute("data-theme", theme);
  };
  apply();
  const observer = new MutationObserver(apply);
  observer.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  return observer;
}

export function mount(target: HTMLElement, props: MountProps = {}): void {
  unmount(target);
  setLocale((window as unknown as DeskWindow).frappe?.boot?.lang);

  const root = document.createElement("div");
  root.id = ROOT_ID;
  root.className = "relative";
  target.appendChild(root);

  const observer = mirrorTheme(root);
  const app = createApp(App, props);
  // every frappe-ui overlay (dialogs, popovers, menus) teleports inside the widget
  // root, where the prefixed stylesheet applies
  app.provide(portalTargetKey, root);
  app.mount(root);
  instances.set(target, { app, observer });
}

export function unmount(target: HTMLElement): void {
  const instance = instances.get(target);
  if (!instance) return;
  instance.observer.disconnect();
  instance.app.unmount();
  instances.delete(target);
  target.querySelector(`#${ROOT_ID}`)?.remove();
}
