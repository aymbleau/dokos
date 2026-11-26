export const PAGE_NAME = "payments-hub";

export type Lane = "pay" | "collect";
export type Screen = "overview" | "inbox" | "runs" | "track";

export interface HubRoute {
  lane: Lane;
  screen: Screen;
  /** a run's name on the `runs` screen; the view of an `inbox` (see `COLLECT_VIEWS`, `PAY_VIEWS`) */
  id: string | null;
}

/** The views of the collect inbox: what needs a person, failed, pending, every open invoice. */
export type CollectView = "action" | "failed" | "risk" | "pending" | "open";
export const COLLECT_VIEWS: CollectView[] = ["action", "failed", "risk", "pending", "open"];

/** The views of the pay inbox ("To pay"), from what is left to pay to what the bank returned. */
export type PayView = "not_paid" | "blocked" | "in_file" | "sent" | "returned";
export const PAY_VIEWS: PayView[] = ["not_paid", "blocked", "in_file", "sent", "returned"];

export const LANES: Lane[] = ["pay", "collect"];
export const SCREENS: Screen[] = ["overview", "inbox", "runs", "track"];

export function parseRoute(route: string[] | string | null | undefined): HubRoute {
  const segments = (Array.isArray(route) ? route : (route || "").split("/"))
    .filter(Boolean)
    .map((segment) => decodeURIComponent(String(segment)));
  // the page hands over the whole desk route: drop the page's own name
  if (segments[0] === PAGE_NAME) segments.shift();
  const lane = (LANES as string[]).includes(segments[0]) ? (segments[0] as Lane) : "pay";
  const screen = (SCREENS as string[]).includes(segments[1]) ? (segments[1] as Screen) : "overview";
  const id = routeId(lane, screen, segments[2]);
  return { lane, screen, id };
}

function routeId(lane: Lane, screen: Screen, segment: string | undefined): string | null {
  if (!segment) return null;
  if (screen === "runs") return segment;
  if (screen === "inbox" && lane === "collect" && (COLLECT_VIEWS as string[]).includes(segment)) return segment;
  if (screen === "inbox" && lane === "pay" && (PAY_VIEWS as string[]).includes(segment)) return segment;
  return null;
}

/** The view the collect inbox opens on: what needs a person, unless the route names another. */
export function collectView(route: HubRoute): CollectView {
  return (COLLECT_VIEWS as string[]).includes(route.id || "") ? (route.id as CollectView) : "action";
}

/** The view the pay inbox opens on: what is left to pay, unless the route names another. */
export function payView(route: HubRoute): PayView {
  return route.lane === "pay" && (PAY_VIEWS as string[]).includes(route.id || "")
    ? (route.id as PayView)
    : "not_paid";
}

export function routeSegments(route: HubRoute): string[] {
  const segments: string[] = [route.lane, route.screen];
  if (route.id) segments.push(route.id);
  return segments;
}

export function sameRoute(a: HubRoute, b: HubRoute): boolean {
  return a.lane === b.lane && a.screen === b.screen && a.id === b.id;
}
