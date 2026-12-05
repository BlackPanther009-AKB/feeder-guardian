// The home page: the hero, the split evening, and a short lead-in to the other pages.
import { LeadIn } from "../components/PagePieces";
import type { Layout, Manifest } from "../data/types";
import Evening from "../sections/Evening";
import Hero from "../sections/Hero";

export default function Home({ layout, manifest }: { layout?: Layout; manifest?: Manifest }) {
  return (
    <>
      <Hero layout={layout} manifest={manifest} />
      <Evening layout={layout} manifest={manifest} />
      <LeadIn />
    </>
  );
}
