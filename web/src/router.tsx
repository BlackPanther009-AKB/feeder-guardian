// A small client-side router: one address per page, the browser's back button, and links that carry
// the chosen shortfall (?gap=20). Vercel serves index.html for every path (web/vercel.json rewrites).
import { useSyncExternalStore, type AnchorHTMLAttributes, type MouseEvent, type ReactNode } from "react";

export type PageKey = "home" | "household" | "control-room" | "phase-map" | "results" | "how-it-works";

export interface Page {
  key: PageKey;
  path: string;
  nav: string; // menu words
  title: string; // document title
  blurb: string; // one line for the home page's lead-in
}

export const PAGES: Page[] = [
  {
    key: "home",
    path: "/",
    nav: "the evening",
    title: "Feeder Guardian: share the shortfall, not the dark",
    blurb: "The same short evening twice: today’s rotation beside Feeder Guardian, home by home.",
  },
  {
    key: "household",
    path: "/household",
    nav: "one home",
    title: "One home’s evening | Feeder Guardian",
    blurb: "Five example homes minute by minute: the meter’s display, the appliances, the messages and the receipt.",
  },
  {
    key: "control-room",
    path: "/control-room",
    nav: "control room",
    title: "Control room | Feeder Guardian",
    blurb: "The operator’s plan, the approval, the signed commands and the load held under the limit.",
  },
  {
    key: "phase-map",
    path: "/phase-map",
    nav: "phase map",
    title: "Phase map | Feeder Guardian",
    blurb: "One transformer’s homes by phase, before and after a few service wires are moved.",
  },
  {
    key: "results",
    path: "/results",
    nav: "results",
    title: "Results | Feeder Guardian",
    blurb: "A thousand simulated summers for all three methods, the targets, and what the results assume.",
  },
  {
    key: "how-it-works",
    path: "/how-it-works",
    nav: "how it works",
    title: "How it works | Feeder Guardian",
    blurb: "The four parts of Feeder Guardian as working machines: limit, watch, rebalance, prove.",
  },
];

export function pageForPath(pathname: string): Page | null {
  const p = pathname.replace(/\/+$/, "") || "/";
  return PAGES.find((x) => x.path === p) ?? null;
}

// ---------------------------------------------------------------------------
// location as a store
// ---------------------------------------------------------------------------
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

if (typeof window !== "undefined") window.addEventListener("popstate", emit);

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

/** The current path (without query or hash). */
export function usePath(): string {
  return useSyncExternalStore(
    subscribe,
    () => window.location.pathname,
    () => "/",
  );
}

/** Go to another address inside the site (adds a history entry). */
export function navigate(to: string): void {
  const url = new URL(to, window.location.href);
  if (url.pathname === window.location.pathname && url.search === window.location.search) {
    if (url.hash) {
      window.history.pushState(null, "", url.pathname + url.search + url.hash);
      document.getElementById(url.hash.slice(1))?.scrollIntoView();
    } else window.scrollTo(0, 0);
    return;
  }
  window.history.pushState(null, "", url.pathname + url.search + url.hash);
  emit();
}

/** Listen for any address change (used by the store to re-read ?gap= after back/forward). */
export function onLocation(l: () => void): () => void {
  return subscribe(l);
}

/** A link inside the site: a real <a href> (open in a new tab works), handled here on a plain click. */
export function Link({ to, children, onClick, ...rest }: { to: string; children: ReactNode } & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href">) {
  const handle = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(to);
  };
  return (
    <a href={to} onClick={handle} {...rest}>
      {children}
    </a>
  );
}
