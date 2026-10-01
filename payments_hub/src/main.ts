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
import "./style.css";

const ROOT_ID = "payments-hub";
const OVERLAY_HOST_ID = "payments-hub-overlays";

export interface MountProps {
  company?: string;
  /**
   * The desk route below the page: `["pay", "run", "PMO-0001"]`, or the same joined with
   * slashes. Empty opens the Pay overview.
   */
  route?: string[] | string;
  /** first segment of desk urls: `desk` on Dodock, `app` on Frappe */
  deskBase?: string;
  /** accepted for parity with the cash flow loader; the widget routes through frappe.set_route */
  onNavigate?: (route: string) => void;
}

interface AppHandle {
  closeOverlays: () => void;
}

interface Instance {
  app: VueApp;
  root: HTMLElement;
  mountPoint: HTMLElement;
  observer: MutationObserver;
  overlayHost: HTMLElement;
  handle: AppHandle;
}

const instances = new Map<HTMLElement, Instance>();

/**
 * All of the widget's CSS is scoped to its root and overlay host, so the theme has to be
 * *on* those elements: mirror the desk's `data-theme` and keep following it.
 */
function mirrorTheme(elements: HTMLElement[]): MutationObserver {
  const apply = () => {
    const theme = document.documentElement.getAttribute("data-theme") || "light";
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

  // the page may already hand over the scoped element (`<div id="payments-hub">`): reuse it
  // rather than nesting a second element with the same id
  let root = target;
  if (target.id !== ROOT_ID) {
    root = document.createElement("div");
    root.id = ROOT_ID;
    target.appendChild(root);
  }
  root.classList.add("relative");
  const mountPoint = document.createElement("div");
  root.appendChild(mountPoint);

  const overlayHost = createOverlayHost();
  const observer = mirrorTheme([root, overlayHost]);
  const app = createApp(App, { ...props });
  app.provide(portalTargetKey, overlayHost);
  const handle = app.mount(mountPoint) as unknown as AppHandle;
  instances.set(target, { app, root, mountPoint, observer, overlayHost, handle });
}

function targets(target?: HTMLElement): HTMLElement[] {
  return target ? [target] : [...instances.keys()];
}

/** Close every dialog: the desk calls it when its route leaves the page. */
export function closeOverlays(target?: HTMLElement): void {
  targets(target).forEach((element) => instances.get(element)?.handle.closeOverlays());
}

/** Unmount the widget from `target`, or every mounted instance when called without one. */
export function unmount(target?: HTMLElement): void {
  for (const element of targets(target)) {
    const instance = instances.get(element);
    if (!instance) continue;
    instance.observer.disconnect();
    instance.app.unmount();
    instance.overlayHost.remove();
    instances.delete(element);
    instance.mountPoint.remove();
    if (instance.root === element) instance.root.removeAttribute("data-theme");
    else instance.root.remove();
  }
}
