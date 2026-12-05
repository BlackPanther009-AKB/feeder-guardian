import { lazy, Suspense, useEffect, useRef } from "react";
import { useLayout, useManifest } from "./data/load";
import type { Layout, Manifest } from "./data/types";
import { Footer, Nav } from "./sections/Chrome";
import { getState, MAX_MINUTE, setState, useStore } from "./store";
import { useReducedMotion } from "./lib/util";
import { Link, pageForPath, usePath, type Page } from "./router";

// Every page is its own chunk: a phone opening /results never downloads the 3D city.
const Home = lazy(() => import("./pages/Home"));
const Household = lazy(() => import("./sections/Household"));
const ControlRoom = lazy(() => import("./sections/ControlRoom"));
const FixLayer = lazy(() => import("./sections/FixLayer"));
const Proof = lazy(() => import("./sections/Proof"));
const HowItWorks = lazy(() => import("./sections/HowItWorks"));
const Findings = lazy(() => import("./sections/Findings"));

/** Advances the evening clock while playing (one shared clock for every view). */
function usePlayback() {
  const playing = useStore((s) => s.playing);
  const reduced = useReducedMotion();
  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(0.25, (now - last) / 1000);
      last = now;
      const s = getState();
      const next = s.minute + dt * s.speed;
      if (next >= MAX_MINUTE) {
        setState({ minute: MAX_MINUTE, playing: false });
        return;
      }
      setState({ minute: next });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, reduced]);
}

/** After a page change: scroll to the top (or to #anchor once it exists), title, and move focus to the page. */
function usePageChange(page: Page | null) {
  const last = useRef<string | null>(null);
  const path = page?.path ?? "missing";
  useEffect(() => {
    document.title = page?.title ?? "Page not found | Feeder Guardian";
  }, [page]);
  // runs only when the page itself changes (not when its data arrives), so focus is never moved under the reader
  useEffect(() => {
    const changed = last.current !== null && last.current !== path;
    last.current = path;
    const id = window.location.hash.slice(1);
    if (!id) {
      if (changed) {
        window.scrollTo(0, 0);
        document.getElementById("main")?.focus({ preventScroll: true });
      }
      return;
    }
    // the anchor lives in a lazily loaded page: wait for it (up to 3 s)
    let tries = 0;
    const t = window.setInterval(() => {
      const el = document.getElementById(id);
      if (el || ++tries > 30) {
        window.clearInterval(t);
        el?.scrollIntoView();
      }
    }, 100);
    return () => window.clearInterval(t);
  }, [path]);
}

function PageBody({ page, layout, manifest }: { page: Page; layout?: Layout; manifest?: Manifest }) {
  switch (page.key) {
    case "home":
      return <Home layout={layout} manifest={manifest} />;
    case "household":
      return (
        <>
          <Household layout={layout} manifest={manifest} primary />
        </>
      );
    case "control-room":
      return (
        <>
          <ControlRoom layout={layout} manifest={manifest} primary />
        </>
      );
    case "phase-map":
      return (
        <>
          <FixLayer primary />
        </>
      );
    case "results":
      return (
        <>
          <Proof manifest={manifest} primary />
          <Findings manifest={manifest} />
        </>
      );
    case "how-it-works":
      return (
        <>
          <HowItWorks manifest={manifest} primary />
        </>
      );
  }
}

export default function App() {
  usePlayback();
  const path = usePath();
  const page = pageForPath(path);
  const needsLayout = page?.key === "home" || page?.key === "household" || page?.key === "control-room";
  const { data: manifest, error: mErr } = useManifest();
  const { data: layout, error: lErr } = useLayout(needsLayout);
  const error = mErr || (needsLayout ? lErr : undefined);
  usePageChange(page);

  return (
    <>
      <a className="skip" href="#main">
        skip to the content
      </a>
      <Nav current={page?.key ?? null} />
      <main id="main" tabIndex={-1}>
        {error && (
          <p className="container error" role="alert">
            The simulation data could not be loaded ({error.message}). Run <code>python -m fg web-export</code> and rebuild.
          </p>
        )}
        {page ? (
          <Suspense fallback={<div className="page-loading" aria-busy="true" />}>
            <PageBody page={page} layout={layout} manifest={manifest} />
          </Suspense>
        ) : (
          <section className="section" aria-labelledby="missing-h">
            <div className="container">
              <h1 id="missing-h" className="page-title">
                this page does not exist
              </h1>
              <p className="lead">
                <Link to="/">Back to the evening</Link>
              </p>
            </div>
          </section>
        )}
      </main>
      <Footer />
    </>
  );
}
