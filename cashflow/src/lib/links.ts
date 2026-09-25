/**
 * Links rendered by the widget.
 *
 * A link names what it points at, not a url: a document or a list opens in the widget's
 * own dialog, and only full desk pages (reports, the category tree, the banking app, a
 * new-document form) leave the page. Every target still has a real `href`, so a ctrl,
 * cmd, shift or middle click opens it in a new tab like any link.
 *
 * Routes are written against `/app/…`; the desk mounting the widget tells us its own
 * prefix (`desk` on Dodock, `app` on Frappe) so the `href` lands on the page directly
 * instead of going through a redirect.
 */
export type LinkTarget =
  | { kind: "doc"; doctype: string; name: string }
  | { kind: "single"; doctype: string }
  | { kind: "list"; doctype: string; filters?: Record<string, unknown> }
  | { kind: "route"; route: string };

export const doc = (doctype: string, name: string): LinkTarget => ({
  kind: "doc",
  doctype,
  name,
});
export const single = (doctype: string): LinkTarget => ({
  kind: "single",
  doctype,
});
export const list = (
  doctype: string,
  filters?: Record<string, unknown>,
): LinkTarget => ({ kind: "list", doctype, filters });
export const route = (path: string): LinkTarget => ({
  kind: "route",
  route: path,
});

/** `Bank Transaction` → `bank-transaction`, as the desk router slugs doctypes. */
export function slug(doctype: string): string {
  return doctype.toLowerCase().replace(/ /g, "-");
}

/** The desk route a target lives at, written against `/app/…`. */
export function targetRoute(target: LinkTarget): string {
  switch (target.kind) {
    case "doc":
      return `/app/${slug(target.doctype)}/${encodeURIComponent(target.name)}`;
    case "single":
      return `/app/${slug(target.doctype)}`;
    case "list": {
      const query = new URLSearchParams();
      for (const [key, value] of Object.entries(target.filters || {})) {
        if (value !== null && value !== undefined) query.set(key, String(value));
      }
      const search = query.toString();
      return `/app/${slug(target.doctype)}${search ? `?${search}` : ""}`;
    }
    case "route":
      return target.route;
  }
}

/** Whether the target opens in the widget's dialog rather than leaving the page. */
export function opensInDialog(target: LinkTarget): boolean {
  return target.kind !== "route";
}

export function deskHref(route: string, deskBase = "app"): string {
  return route.replace(/^\/app\//, `/${deskBase}/`);
}

export function targetHref(target: LinkTarget, deskBase = "app"): string {
  return deskHref(targetRoute(target), deskBase);
}

type ClickModifiers = Pick<
  MouseEvent,
  "ctrlKey" | "metaKey" | "shiftKey" | "button"
>;

/** A click the browser should handle itself: new tab (ctrl, cmd, middle) or new window (shift). */
export function isNewTabClick(event: ClickModifiers): boolean {
  return event.ctrlKey || event.metaKey || event.shiftKey || event.button === 1;
}
