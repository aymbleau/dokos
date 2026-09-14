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
const OVERLAY_HOST_ID = "cash-flow-forecast-overlays";

export interface MountProps {
  company?: string;
  filters?: Partial<Filters>;
  /** first segment of desk urls: `desk` on Dodock, `app` on Frappe */
  deskBase?: string;
  /** called when the user navigates to a desk route from inside the widget */
  onNavigate?: (route: string) => void;
}

interface AppHandle {
  closeOverlays: () => void;
}

const instances = new WeakMap<
  HTMLElement,
  {
    app: VueApp;
    observer: MutationObserver;
    overlayHost: HTMLElement;
    handle: AppHandle;
  }
>();

/**
 * All of the widget's CSS is scoped to its root and overlay host, so the theme has to be
 * *on* those elements: mirror the desk's `data-theme` and keep following it.
 */
function mirrorTheme(elements: HTMLElement[]): MutationObserver {
  const apply = () => {
    const theme =
      document.documentElement.getAttribute("data-theme") || "light";
    elements.forEach((element) => element.setAttribute("data-theme", theme));
  };
  apply();
  const observer = new MutationObserver(apply);
  observer.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  return observer;
}

/**
 * Dialogs, menus and popovers teleport here, straight under <body>: inside the page they
 * are trapped in the desk layout's stacking context, under the sidebar and off-centre.
 * Above the desk's fixed bars (Bootstrap tops them out at 1030), below its own modals (1050).
 */
function createOverlayHost(): HTMLElement {
  document.getElementById(OVERLAY_HOST_ID)?.remove();
  const host = document.createElement("div");
  host.id = OVERLAY_HOST_ID;
  host.style.position = "relative";
  host.style.zIndex = "1040";
  document.body.appendChild(host);
  return host;
}

export function mount(target: HTMLElement, props: MountProps = {}): void {
  unmount(target);
  setLocale((window as unknown as DeskWindow).frappe?.boot?.lang);

  const root = document.createElement("div");
  root.id = ROOT_ID;
  root.className = "relative";
  target.appendChild(root);

  const overlayHost = createOverlayHost();
  const observer = mirrorTheme([root, overlayHost]);
  const app = createApp(App, props);
  app.provide(portalTargetKey, overlayHost);
  const handle = app.mount(root) as unknown as AppHandle;
  instances.set(target, { app, observer, overlayHost, handle });
}

/** Close every dialog: the desk calls it when its route leaves the page. */
export function closeOverlays(target: HTMLElement): void {
  instances.get(target)?.handle.closeOverlays();
}

export function unmount(target: HTMLElement): void {
  const instance = instances.get(target);
  if (!instance) return;
  instance.observer.disconnect();
  instance.app.unmount();
  instance.overlayHost.remove();
  instances.delete(target);
  target.querySelector(`#${ROOT_ID}`)?.remove();
}
