// Section 7: how it works, as four isometric machines (built by figures/build.mjs from the data files).
import { Title } from "../components/PagePieces";
import { useJSON } from "../data/load";
import type { Manifest } from "../data/types";

interface FigureInfo {
  slug: string;
  fig: string;
  title: string;
  hint: string;
  readout: string;
  keys: { mark: string; label: string }[];
  caption: string;
  label: string;
}

function useFigures() {
  // figures.json sits next to the SVGs in public/figures, not in public/data
  return useJSON<{ figures: FigureInfo[] }>("../figures/figures.json");
}

export default function HowItWorks({ manifest, primary }: { manifest?: Manifest; primary?: boolean }) {
  const { data } = useFigures();
  void manifest;
  return (
    <section id="how" className="section section--how" aria-labelledby="how-h">
      <div className="container">
        <header className="head head--split">
          <Title id="how-h" primary={primary}>limit, watch, rebalance, prove</Title>
          <p className="lead">The optimiser sets each transformer’s stage, the loop keeps the load under the limit, the lineman balances the phases, and the proof engine tests it all over many summers.</p>
        </header>
        <div className="how">
          {data?.figures.map((f) => (
            <figure key={f.slug} className="how__fig">
              <div className="how__card">
                <div className="how__top">
                  <span>{f.fig.toLowerCase()}</span>
                  <strong>{f.title.toLowerCase()}</strong>
                </div>
                <img className="how__img" src={`${import.meta.env.BASE_URL}figures/${f.slug}.svg`} alt={f.label} width={640} height={380} loading="lazy" decoding="async" />
                <div className="how__foot">
                  <span>{f.hint}</span>
                  <span className="num">{f.readout}</span>
                </div>
              </div>
              <figcaption className="how__caption">{f.caption}</figcaption>
            </figure>
          ))}
        </div>
      </div>
    </section>
  );
}
