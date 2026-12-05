// Section 1: the hero. The simulated district at night, every home lit, before the shortfall.
import { lazy, Suspense, useMemo } from "react";
import City2D from "../city/City2D";
import type { Layout, Manifest } from "../data/types";
import { canUse3D, int, useReducedMotion } from "../lib/util";
import { Link } from "../router";
import { jumpToEvening, usePageHref, useStore } from "../store";

const City3D = lazy(() => import("../city/City3D"));

export default function Hero({ layout, manifest }: { layout?: Layout; manifest?: Manifest }) {
  const reduced = useReducedMotion();
  const render = useStore((s) => s.render);
  const webgl = useMemo(() => typeof window !== "undefined" && canUse3D(), []);
  const City = webgl && render === "3d" ? City3D : City2D;
  const d = manifest?.district;
  const resultsHref = usePageHref("/results");
  return (
    <section className="hero" aria-labelledby="hero-h">
      <div className="hero__canvas">
        {layout && (
          <Suspense fallback={null}>
            <City
              layout={layout}
              side="lifeline"
              hero
              label={
                d
                  ? `A simulated district at night: ${int(d.connections)} connections on ${int(d.dts)} transformers in three neighbourhoods, every home lit before the shortfall.`
                  : "A simulated district at night, every home lit."
              }
            />
          </Suspense>
        )}
      </div>
      <div className="container hero__inner">
        <h1 id="hero-h">
          <span className="verb">share</span> the shortfall, not the dark
        </h1>
        <p className="lead hero__lead">
          Today a shortfall switches whole streets off, often the poorest first.
          <br />
          {d ? `In a simulated district of ${int(d.connections)} connections, Feeder Guardian` : "Feeder Guardian"} keeps every home lit with a fair limit on the meter it already has.
        </p>
        <div className="actions">
          <button type="button" className="btn btn--primary" onClick={() => jumpToEvening(reduced)}>
            watch the evening
          </button>
          <Link className="btn btn--secondary" to={resultsHref}>
            see the results
          </Link>
        </div>
      </div>
      {d && (
        <p className="hero__caption">
          {int(d.dts)} transformers in three neighbourhoods ({d.feeders.map((f) => f.name.toLowerCase()).join(", ")}). Every number on this page is read from the simulation’s output files.
        </p>
      )}
    </section>
  );
}
