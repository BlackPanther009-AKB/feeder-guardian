// Small pieces the pages share: the home page's lead-in to the others, and a section title.
import type { ReactNode } from "react";
import { Link, PAGES, type PageKey } from "../router";
import { usePageHref } from "../store";

function LeadInRow({ k }: { k: PageKey }) {
  const p = PAGES.find((x) => x.key === k)!;
  const href = usePageHref(p.path);
  return (
    <li className="leadin__row">
      <Link to={href} className="leadin__link">
        {p.nav}
      </Link>
      <p className="leadin__blurb">{p.blurb}</p>
    </li>
  );
}

/** The home page's short lead-in to the other pages. */
export function LeadIn() {
  return (
    <section className="section section--leadin" aria-labelledby="leadin-h">
      <div className="container">
        <header className="head head--stack">
          <h2 id="leadin-h">the rest of the story</h2>
          <p className="lead">The same simulated district, looked at five more ways. The shortfall you chose comes with you.</p>
        </header>
        <ol className="leadin">
          {PAGES.filter((p) => p.key !== "home").map((p) => (
            <LeadInRow key={p.key} k={p.key} />
          ))}
        </ol>
      </div>
    </section>
  );
}

/** A section's heading: the page's h1 when the section opens its page, else an h2 (same look). */
export function Title({ id, primary, children }: { id: string; primary?: boolean; children: ReactNode }) {
  const H = primary ? "h1" : "h2";
  return (
    <H id={id} className={primary ? "page-title" : undefined}>
      {children}
    </H>
  );
}
