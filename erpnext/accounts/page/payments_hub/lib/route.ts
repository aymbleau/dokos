export const PAGE_NAME = "payments-hub";

export type Lane = "pay" | "collect";
export type Screen = "overview" | "inbox" | "runs" | "track";

export interface HubRoute {
  lane: Lane;
  screen: Screen;
  /** a run's name, only on the `runs` screen */
  id: string | null;
}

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
  const id = screen === "runs" && segments[2] ? segments[2] : null;
  return { lane, screen, id };
}

export function routeSegments(route: HubRoute): string[] {
  const segments: string[] = [route.lane, route.screen];
  if (route.id) segments.push(route.id);
  return segments;
}

export function sameRoute(a: HubRoute, b: HubRoute): boolean {
  return a.lane === b.lane && a.screen === b.screen && a.id === b.id;
}
