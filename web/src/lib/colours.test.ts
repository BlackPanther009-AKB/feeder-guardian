// One place for the home, method and stage colours: styles/tokens.css. These checks fail if any other
// file sets one, uses one that is not defined there, or still uses an old name, so the 3D scenes,
// the flat map, the legend, the tooltips and the charts cannot drift apart.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { ALL_COLOUR_VARS, STATUS_VARS } from "./colours";

const SRC = fileURLToPath(new URL("..", import.meta.url));
const TOKENS = join(SRC, "styles", "tokens.css");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return files(p);
    return /\.(css|ts|tsx)$/.test(n) && !/\.test\.ts$/.test(n) ? [p] : [];
  });
}

const tokens = readFileSync(TOKENS, "utf8");
const others = files(SRC).filter((p) => p !== TOKENS);
const FAMILY = /--(home|method|stage)-[a-z0-9-]+/g;

describe("home, method and stage colours", () => {
  it("are each defined exactly once, in tokens.css", () => {
    for (const v of ALL_COLOUR_VARS) {
      const defs = tokens.match(new RegExp(`${v}\\s*:`, "g")) ?? [];
      expect(defs.length, v).toBe(1);
    }
    expect(STATUS_VARS).toHaveLength(4);
  });

  it("are not set anywhere else", () => {
    for (const p of others) {
      const s = readFileSync(p, "utf8");
      expect(s.match(/--(home|method|stage)-[a-z0-9-]+\s*:/g) ?? [], p).toEqual([]);
    }
  });

  it("are only used by names that tokens.css defines", () => {
    const defined = new Set(tokens.match(/--(home|method|stage)-[a-z0-9-]+(?=\s*:)/g) ?? []);
    for (const p of others) {
      for (const used of readFileSync(p, "utf8").match(FAMILY) ?? []) expect(defined.has(used), `${p} uses ${used}`).toBe(true);
    }
  });

  it("leave no old name behind", () => {
    for (const p of [TOKENS, ...others]) {
      const s = readFileSync(p, "utf8");
      expect(s.match(/--data-(lit|lit-glow|trimmed|tripped|dark|over)\b(?!-)/g) ?? [], p).toEqual([]);
    }
  });
});
