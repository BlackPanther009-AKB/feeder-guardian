// The nav (a slab) and the footer (a mast). Each menu item is its own page.
import { useEffect, useState } from "react";
import { Link, PAGES, type Page, type PageKey } from "../router";
import { usePageHref } from "../store";

function NavItem({ p, current, onGo }: { p: Page; current: PageKey | null; onGo: () => void }) {
  const href = usePageHref(p.path);
  return (
    <li>
      <Link to={href} aria-current={current === p.key ? "page" : undefined} onClick={onGo}>
        {p.nav}
      </Link>
    </li>
  );
}

export function Nav({ current }: { current: PageKey | null }) {
  const [open, setOpen] = useState(false);
  const home = usePageHref("/");
  const limits = usePageHref("/results#limits");
  // a new page closes the phone menu; so does Escape
  useEffect(() => setOpen(false), [current]);
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open]);
  return (
    <header className="nav">
      <div className="container nav__inner">
        <Link className="wordmark" to={home} aria-label="Feeder Guardian, the home page" onClick={() => setOpen(false)}>
          feeder guardian
        </Link>
        <button
          type="button"
          className="nav__toggle btn btn--ghost"
          aria-expanded={open}
          aria-controls="nav-links"
          onClick={() => setOpen((o) => !o)}
        >
          {open ? "close" : "menu"}
        </button>
        <nav id="nav-links" className={open ? "nav__links is-open" : "nav__links"} aria-label="pages">
          <ul>
            {PAGES.map((p) => (
              <NavItem key={p.key} p={p} current={current} onGo={() => setOpen(false)} />
            ))}
          </ul>
        </nav>
        <Link className="chip" to={limits}>
          simulated<span className="chip__more">{" "}district</span>
        </Link>
      </div>
    </header>
  );
}

// the public repository (the same name as before; change here if it moves)
const REPO = "https://github.com/BlackPanther009-AKB/feeder-guardian";

const LICENCES: [string, string][] = [
  ["React, React DOM", "MIT"],
  ["three.js", "MIT"],
  ["react-three-fiber, drei", "MIT"],
  ["Motion", "MIT"],
  ["Vite, Vitest", "MIT"],
  ["Instrument Serif, Geist Sans, Geist Mono, Noto Sans Devanagari (via Fontsource)", "SIL Open Font License 1.1"],
  ["NumPy, pandas, SciPy (HiGHS), scikit-learn, Matplotlib, pytest", "BSD or similar open licences"],
];

export function Footer() {
  return (
    <footer className="footer" aria-labelledby="footer-h">
      <div className="container">
        <p id="footer-h" className="footer__mast">
          feeder guardian
        </p>
        <div className="footer__grid">
          <div>
            <h2 className="footer__h">the project</h2>
            <p>
              Team Feeder Guardian, IIT Gandhinagar. Schneider Electric Yuva Yodha Energy Tech Hackathon 2026, Challenge 03, grid
              reliability.
            </p>
            <ul className="footer__links">
              <li>
                <a href={REPO}>Open-source code on GitHub</a>
              </li>
            </ul>
          </div>
          <div>
            <h2 className="footer__h">open-source licences</h2>
            <dl className="footer__licences">
              {LICENCES.map(([what, lic]) => (
                <div key={what}>
                  <dt>{what}</dt>
                  <dd>{lic}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </div>
    </footer>
  );
}
