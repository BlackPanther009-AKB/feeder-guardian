// Shaders for the 3D city. Colours arrive as uniforms read from the theme tokens.

const COMMON = /* glsl */ `
  float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
  }
`;

/** Buildings: one instanced box per connection; windows drawn on the walls by status. */
export const buildingVertex = /* glsl */ `
  attribute float aStatus;
  attribute float aStatusB;
  attribute float aSeed;
  attribute float aFloors;
  varying vec3 vLocal;
  varying vec3 vNormalL;
  varying vec3 vWorld;
  varying vec3 vScale;
  varying float vStatus;
  varying float vStatusB;
  varying float vSeed;
  varying float vFloors;
  void main() {
    vLocal = position;
    vNormalL = normal;
    vScale = vec3(length(instanceMatrix[0].xyz), length(instanceMatrix[1].xyz), length(instanceMatrix[2].xyz));
    vStatus = aStatus;
    vStatusB = aStatusB;
    vSeed = aSeed;
    vFloors = aFloors;
    vec4 world = modelMatrix * instanceMatrix * vec4(position, 1.0);
    vWorld = world.xyz;
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;

export const buildingFragment = /* glsl */ `
  ${COMMON}
  uniform vec3 uWall;
  uniform vec3 uRoof;
  uniform vec3 uLit;
  uniform vec3 uLitGlow;
  uniform vec3 uTrim;
  uniform vec3 uTrip;
  uniform vec3 uDarkGlass;
  uniform vec3 uUnlit;
  uniform vec3 uSky;
  uniform float uTime;
  uniform float uBlink;
  uniform float uMode;
  uniform float uDivider;
  uniform vec2 uRes;
  uniform float uFogNear;
  uniform float uFogFar;
  varying vec3 vLocal;
  varying vec3 vNormalL;
  varying vec3 vWorld;
  varying vec3 vScale;
  varying float vStatus;
  varying float vStatusB;
  varying float vSeed;
  varying float vFloors;
  void main() {
    float st = (uMode > 0.5 && gl_FragCoord.x > uDivider * uRes.x) ? vStatusB : vStatus;
    vec3 n = normalize(vNormalL);
    vec3 col;
    // how many world units one pixel covers: far away, a building is a few pixels and its roof carries the status
    float far = clamp(length(fwidth(vWorld)) * 1.6 - 0.15, 0.0, 1.0);
    vec3 tint = st < 0.5 ? mix(uLit, uLitGlow, 0.45) : (st < 1.5 ? uTrim * 0.72 : (st < 2.5 ? uTrip * (uBlink > 0.5 ? 0.45 + 0.55 * step(0.5, fract(uTime * 1.8 + vSeed)) : 1.0) : uUnlit * 0.9));
    if (n.y > 0.5) {
      col = st > 2.5 ? uUnlit * 0.72 : mix(uRoof, tint, mix(0.14, 0.95, far));
    } else if (n.y < -0.5) {
      col = uRoof * 0.6;
    } else {
      float side = abs(n.x) > 0.5 ? 0.78 : 1.0;
      col = (st > 2.5 ? uUnlit * 0.62 : uWall) * side;
      float u = abs(n.x) > 0.5 ? (vLocal.z + 0.5) * vScale.z : (vLocal.x + 0.5) * vScale.x;
      float cols = max(1.0, floor(vScale.x * 2.6 + 0.5));
      vec2 cell = vec2(u * 2.6, vLocal.y * vFloors);
      vec2 f = fract(cell);
      vec2 id = floor(cell) + vec2(n.x * 7.0 + n.z * 13.0, 0.0);
      float win = step(0.22, f.x) * step(f.x, 0.78) * step(0.28, f.y) * step(f.y, 0.8);
      float r = hash12(id + vSeed * 91.0);
      float share = st < 0.5 ? 0.8 : (st < 1.5 ? 0.42 : (st < 2.5 ? 0.85 : 0.0));
      float on = win * step(r, share);
      vec3 wc;
      if (st < 0.5) {
        wc = mix(uLit, uLitGlow, hash12(id * 1.7 + vSeed * 13.0));
      } else if (st < 1.5) {
        wc = uTrim;
      } else if (st < 2.5) {
        float b = uBlink > 0.5 ? 0.35 + 0.65 * step(0.5, fract(uTime * 1.8 + vSeed)) : 1.0;
        wc = uTrip * b;
      } else {
        wc = uDarkGlass;
      }
      vec3 sharp = mix(col, wc, st > 2.5 ? win * 0.7 : on);
      vec3 avg = mix(col, wc, st > 2.5 ? 0.25 : share * 0.42);
      float aa = clamp(max(fwidth(cell.x), fwidth(cell.y)) * 1.4 - 0.25, 0.0, 1.0);
      col = mix(sharp, avg, max(aa, far));
      col = mix(col, tint * 0.85, far * 0.6);
      // light spills down the facade from lit windows
      col += (st < 0.5 ? uLit * 0.05 : vec3(0.0)) * (1.0 - vLocal.y);
    }
    float fog = smoothstep(uFogNear, uFogFar, length(vWorld - cameraPosition));
    gl_FragColor = vec4(mix(col, uSky, fog * 0.85), 1.0);
  }
`;

/** Transformer load rings: a flat instanced quad drawing an arc as long as the DT's loading. */
export const ringVertex = /* glsl */ `
  attribute float aLoad;
  attribute float aLoadB;
  varying vec2 vUv;
  varying float vLoad;
  varying float vLoadB;
  void main() {
    vUv = uv * 2.0 - 1.0;
    vLoad = aLoad;
    vLoadB = aLoadB;
    gl_Position = projectionMatrix * viewMatrix * modelMatrix * instanceMatrix * vec4(position, 1.0);
  }
`;

export const ringFragment = /* glsl */ `
  uniform vec3 uRing;
  uniform vec3 uOver;
  uniform vec3 uTrack;
  uniform float uMode;
  uniform float uDivider;
  uniform vec2 uRes;
  varying vec2 vUv;
  varying float vLoad;
  varying float vLoadB;
  void main() {
    float load = (uMode > 0.5 && gl_FragCoord.x > uDivider * uRes.x) ? vLoadB : vLoad;
    float r = length(vUv);
    if (r > 1.0 || r < 0.72) discard;
    float a = atan(vUv.x, vUv.y) / 6.2831853 + 0.5;
    float frac = clamp(load, 0.0, 1.0);
    vec3 c = load > 1.0 ? uOver : uRing;
    if (a > frac) { gl_FragColor = vec4(uTrack, 0.55); return; }
    gl_FragColor = vec4(c, 0.95);
  }
`;

/** Feeder lines: thin wires with a pulse travelling away from the substation while power flows. */
export const lineVertex = /* glsl */ `
  attribute float aDist;
  attribute float aFlow;
  attribute float aFlowB;
  varying float vDist;
  varying float vFlow;
  varying float vFlowB;
  void main() {
    vDist = aDist;
    vFlow = aFlow;
    vFlowB = aFlowB;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

export const lineFragment = /* glsl */ `
  uniform vec3 uLine;
  uniform vec3 uPulse;
  uniform float uTime;
  uniform float uAnimate;
  uniform float uMode;
  uniform float uDivider;
  uniform vec2 uRes;
  varying float vDist;
  varying float vFlow;
  varying float vFlowB;
  void main() {
    float flow = (uMode > 0.5 && gl_FragCoord.x > uDivider * uRes.x) ? vFlowB : vFlow;
    float p = fract(vDist * 0.045 - uTime * 0.5 * uAnimate);
    float pulse = smoothstep(0.82, 1.0, p) * step(0.01, flow);
    vec3 c = mix(uLine * (0.35 + 0.65 * step(0.01, flow)), uPulse, pulse * 0.9);
    gl_FragColor = vec4(c, 0.55 + 0.45 * pulse);
  }
`;
