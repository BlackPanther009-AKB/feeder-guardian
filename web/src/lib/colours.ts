// The names of the CSS variables that hold the home, method and stage colours. The values live in one
// place, styles/tokens.css; CSS reads them with var(), and the 3D scenes and the flat map read them
// through these names, so every part of the site shows the same colours. colours.test.ts checks that
// nothing else defines or invents one.

export const HOME = {
  lit: "--home-lit",
  litGlow: "--home-lit-glow",
  limited: "--home-limited",
  paused: "--home-paused",
  cut: "--home-cut",
  over: "--home-over",
} as const;

/** By status code: 0 lit, 1 limited, 2 paused by its own meter, 3 cut off by the utility. */
export const STATUS_VARS: string[] = [HOME.lit, HOME.limited, HOME.paused, HOME.cut];

export const METHOD = {
  fg: "--method-fg",
  rotation: "--method-rotation",
  poorest: "--method-poorest",
} as const;

export const STAGE = ["--stage-none", "--stage-1", "--stage-2", "--stage-3", "--stage-4"] as const;

/** Every colour variable this file names (the test checks each is defined once, in tokens.css). */
export const ALL_COLOUR_VARS: string[] = [...Object.values(HOME), ...Object.values(METHOD), ...STAGE];
