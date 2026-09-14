/**
 * Desk links rendered by the widget.
 *
 * Routes are written against `/app/…`; the desk mounting the widget tells us its own
 * prefix (`desk` on Dodock, `app` on Frappe) so the `href` a middle or ctrl click opens
 * lands on the form directly instead of going through a redirect.
 */
export function deskHref(route: string, deskBase = "app"): string {
  return route.replace(/^\/app\//, `/${deskBase}/`);
}

type ClickModifiers = Pick<MouseEvent, "ctrlKey" | "metaKey" | "shiftKey" | "button">;

/** A click the browser should handle itself: new tab (ctrl, cmd, middle) or new window (shift). */
export function isNewTabClick(event: ClickModifiers): boolean {
  return event.ctrlKey || event.metaKey || event.shiftKey || event.button === 1;
}
