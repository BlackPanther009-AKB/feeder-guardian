// The Fix layer in 3D: one DT area from fix.json. Poles on four branches, R/Y/B/N conductors,
// every home's service drop on its phase. "Before" glows where a phase is overloaded and pulses the
// neutral current; "after" shows the lineman's moves. Wire glow and pulse speed come from the data.
import { HOME } from "../lib/colours";
import { Canvas, useFrame } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import { useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { Fix } from "../data/types";
import { tokenRGB, useInView, useMedia, useReducedMotion } from "../lib/util";

const SPAN = 7; // world units between poles
const POLE_H = 5.2;
const ARM = [-0.9, -0.3, 0.3, 0.9]; // crossarm offsets for R, Y, B, N
const PHASE_TOKENS = ["--phase-r", "--phase-y", "--phase-b"];
const col = (name: string) => new THREE.Color().setRGB(...tokenRGB(name), THREE.SRGBColorSpace);

interface Geo {
  poles: THREE.Vector3[];
  dirs: THREE.Vector3[]; // crossarm direction per pole (perpendicular to its branch)
  wires: { phase: number; curve: THREE.CatmullRomCurve3 }[];
  homes: { pos: THREE.Vector3; pole: number }[];
}

function useGeo(fix: Fix): Geo {
  return useMemo(() => {
    const P = fix.poles;
    const poles = P.x.map((x, i) => new THREE.Vector3(x * SPAN, 0, -P.y[i] * SPAN));
    const dirs = P.x.map((_, i) => {
      const ang = P.branch[i] * (Math.PI / 2) + Math.PI / 4;
      return new THREE.Vector3(-Math.sin(ang), 0, -Math.cos(ang));
    });
    const dt = new THREE.Vector3(0, 0, 0);
    const wires: Geo["wires"] = [];
    P.parent.forEach((parent, i) => {
      for (let ph = 0; ph < 4; ph++) {
        const a = (parent < 0 ? dt : poles[parent]).clone().add((parent < 0 ? dirs[i] : dirs[parent]).clone().multiplyScalar(ARM[ph]));
        a.y = POLE_H - (parent < 0 ? 0.6 : 0);
        const b = poles[i].clone().add(dirs[i].clone().multiplyScalar(ARM[ph]));
        b.y = POLE_H;
        const mid = a.clone().lerp(b, 0.5);
        mid.y -= 0.45; // sag
        wires.push({ phase: ph, curve: new THREE.CatmullRomCurve3([a, mid, b]) });
      }
    });
    const homes = fix.homes.x.map((x, i) => ({ pos: new THREE.Vector3(x * SPAN, 0, -fix.homes.y[i] * SPAN), pole: fix.homes.pole[i] }));
    return { poles, dirs, wires, homes };
  }, [fix]);
}

function Scene({ fix, after, reduced }: { fix: Fix; after: boolean; reduced: boolean }) {
  const g = useGeo(fix);
  const phaseCol = useMemo(() => PHASE_TOKENS.map(col), []);
  const hot = useMemo(() => col("--data-pulse"), []);
  const colours = useMemo(
    () => ({ ground: col("--data-ground"), pole: col("--color-muted"), arm: col("--color-ink-2"), neutral: col("--color-muted"), home: col("--color-ink-2"), tank: col("--color-ink-2"), lit: col(HOME.lit), rule: col("--color-rule") }),
    [],
  );
  const kw = fix.evening_kw_per_phase;
  const share = (k: "before" | "after") => {
    const m = kw[k].reduce((a, b) => a + b, 0) / 3;
    return kw[k].map((v) => v / m); // phase load against the average phase
  };
  const before = share("before");
  const afterS = share("after");
  const neutral = { before: fix.numbers.before.neutral_current_a_mean, after: fix.numbers.after.neutral_current_a_mean };
  const t = useRef(after ? 1 : 0);

  // wire meshes, one per phase (merged tubes)
  const wireGeos = useMemo(
    () =>
      [0, 1, 2, 3].map((ph) => {
        const parts = g.wires.filter((w) => w.phase === ph).map((w) => new THREE.TubeGeometry(w.curve, 10, ph === 3 ? 0.08 : 0.12, 6, false));
        const merged = mergeTubes(parts);
        parts.forEach((p) => p.dispose());
        return merged;
      }),
    [g],
  );
  const wireMats = useMemo(() => [0, 1, 2, 3].map((ph) => new THREE.MeshBasicMaterial({ color: ph === 3 ? colours.neutral : phaseCol[ph] })), [colours, phaseCol]);

  // service drops: one segment per home from its pole's crossarm to its roof, coloured by phase
  const dropGeo = useMemo(() => {
    const pos = new Float32Array(g.homes.length * 6);
    const colArr = new Float32Array(g.homes.length * 6);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(colArr, 3));
    return geo;
  }, [g]);
  const homeMesh = useRef<THREE.InstancedMesh>(null);
  const particles = useRef<THREE.InstancedMesh>(null);
  const neutralCurves = useMemo(() => g.wires.filter((w) => w.phase === 3).map((w) => w.curve), [g]);
  const N_PART = 90;
  const seeds = useMemo(() => Array.from({ length: N_PART }, (_, i) => [i % neutralCurves.length, (i * 0.618) % 1] as [number, number]), [neutralCurves]);

  const dropsFor = (k: number) => {
    const arr = dropGeo.getAttribute("position") as THREE.BufferAttribute;
    const ca = dropGeo.getAttribute("color") as THREE.BufferAttribute;
    g.homes.forEach((h, i) => {
      const ph = (k > 0.5 ? fix.homes.phase_after : fix.homes.phase_true)[i];
      const pole = g.poles[h.pole];
      const from = pole.clone().add(g.dirs[h.pole].clone().multiplyScalar(ARM[ph]));
      from.y = POLE_H;
      arr.setXYZ(i * 2, from.x, from.y, from.z);
      arr.setXYZ(i * 2 + 1, h.pos.x, 1.25, h.pos.z);
      const c = phaseCol[ph];
      ca.setXYZ(i * 2, c.r, c.g, c.b);
      ca.setXYZ(i * 2 + 1, c.r, c.g, c.b);
    });
    arr.needsUpdate = true;
    ca.needsUpdate = true;
  };

  const lastSide = useRef(-1);
  const o = useMemo(() => new THREE.Object3D(), []);
  useFrame((state, dt) => {
    const target = after ? 1 : 0;
    t.current = reduced ? target : t.current + (target - t.current) * (1 - Math.exp(-dt / 0.35));
    const k = t.current;
    const side = k > 0.5 ? 1 : 0;
    if (side !== lastSide.current) {
      dropsFor(k);
      lastSide.current = side;
      const m = homeMesh.current;
      if (m) {
        fix.homes.x.forEach((_, i) => {
          const moved = fix.homes.phase_true[i] !== fix.homes.phase_after[i];
          m.setColorAt(i, moved && side === 1 ? colours.lit : colours.home);
        });
        if (m.instanceColor) m.instanceColor.needsUpdate = true;
      }
    }
    // phase wires: overloaded phases run hot; brightness follows load against the average phase
    for (let ph = 0; ph < 3; ph++) {
      const load = before[ph] * (1 - k) + afterS[ph] * k;
      const over = Math.max(0, load - 1.05) / 0.4;
      const pulse = reduced ? 1 : 0.8 + 0.2 * Math.sin(state.clock.elapsedTime * 5);
      wireMats[ph].color.copy(phaseCol[ph]).lerp(hot, Math.min(1, over * pulse));
    }
    // neutral current: particles along the neutral, speed and count from the amps
    const amps = neutral.before * (1 - k) + neutral.after * k;
    const live = Math.round((amps / neutral.before) * N_PART);
    const p = particles.current;
    if (p) {
      seeds.forEach(([c, s0], i) => {
        if (i >= live) {
          o.scale.setScalar(0.0001);
        } else {
          const u = reduced ? s0 : (s0 + state.clock.elapsedTime * 0.25 * (amps / neutral.before + 0.2)) % 1;
          o.position.copy(neutralCurves[c].getPoint(u));
          o.scale.setScalar(1);
        }
        o.updateMatrix();
        p.setMatrixAt(i, o.matrix);
      });
      p.instanceMatrix.needsUpdate = true;
    }
  });

  const homeInit = useMemo(() => {
    const mats: THREE.Matrix4[] = [];
    g.homes.forEach((h, i) => {
      const s = 0.9 + Math.min(1.2, fix.homes.evening_kw[i] / 3);
      o.position.set(h.pos.x, 0.55, h.pos.z);
      o.rotation.set(0, (i % 7) * 0.2, 0);
      o.scale.set(1.3 * s, 1.1, 1.1 * s);
      o.updateMatrix();
      mats.push(o.matrix.clone());
    });
    return mats;
  }, [g, fix, o]);

  useLayoutEffect(() => {
    const m = homeMesh.current;
    if (!m) return;
    homeInit.forEach((mat, i) => m.setMatrixAt(i, mat));
    m.instanceMatrix.needsUpdate = true;
    lastSide.current = -1;
  }, [homeInit]);

  return (
    <>
      <ambientLight intensity={0.55} />
      <directionalLight position={[-40, 70, 30]} intensity={1.6} />
      <mesh rotation-x={-Math.PI / 2} position={[0, -0.01, 0]}>
        <planeGeometry args={[220, 220]} />
        <meshBasicMaterial color={colours.ground} />
      </mesh>
      <gridHelper args={[160, 32, colours.rule, colours.rule]} position={[0, 0.01, 0]} />
      {/* the transformer on its platform */}
      <group>
        <mesh position={[0, POLE_H / 2 - 0.4, 0]}>
          <cylinderGeometry args={[0.22, 0.26, POLE_H - 0.8, 8]} />
          <meshLambertMaterial color={colours.pole} />
        </mesh>
        <mesh position={[0, POLE_H - 1.6, 0]}>
          <boxGeometry args={[2.2, 1.8, 1.6]} />
          <meshLambertMaterial color={colours.tank} />
        </mesh>
        {[-0.6, 0, 0.6].map((x, i) => (
          <mesh key={x} position={[x, POLE_H - 0.5, 0]}>
            <cylinderGeometry args={[0.12, 0.12, 0.5, 8]} />
            <meshBasicMaterial color={phaseCol[i]} />
          </mesh>
        ))}
      </group>
      {g.poles.map((p, i) => (
        <group key={i} position={[p.x, 0, p.z]}>
          <mesh position={[0, POLE_H / 2, 0]}>
            <cylinderGeometry args={[0.14, 0.18, POLE_H, 8]} />
            <meshLambertMaterial color={colours.pole} />
          </mesh>
          <mesh position={[0, POLE_H - 0.1, 0]} rotation-y={Math.atan2(g.dirs[i].x, g.dirs[i].z)}>
            <boxGeometry args={[0.16, 0.16, 2.3]} />
            <meshLambertMaterial color={colours.arm} />
          </mesh>
        </group>
      ))}
      {wireGeos.map((geo, ph) => (
        <mesh key={ph} geometry={geo} material={wireMats[ph]} />
      ))}
      <lineSegments geometry={dropGeo}>
        <lineBasicMaterial vertexColors transparent opacity={0.75} />
      </lineSegments>
      <instancedMesh ref={homeMesh} args={[undefined, undefined, g.homes.length]}>
        <boxGeometry args={[1, 1, 1]} />
        <meshLambertMaterial />
      </instancedMesh>
      <instancedMesh ref={particles} args={[undefined, undefined, N_PART]}>
        <sphereGeometry args={[0.2, 8, 6]} />
        <meshBasicMaterial color={hot} />
      </instancedMesh>
    </>
  );
}

function mergeTubes(parts: THREE.BufferGeometry[]): THREE.BufferGeometry {
  let nPos = 0;
  let nIdx = 0;
  for (const p of parts) {
    nPos += p.getAttribute("position").count;
    nIdx += p.getIndex()?.count ?? 0;
  }
  const pos = new Float32Array(nPos * 3);
  const idx = new Uint32Array(nIdx);
  let po = 0;
  let io = 0;
  for (const p of parts) {
    const a = p.getAttribute("position").array as Float32Array;
    pos.set(a, po * 3);
    const ind = p.getIndex();
    if (ind) {
      for (let i = 0; i < ind.count; i++) idx[io + i] = (ind.array as ArrayLike<number>)[i] + po;
      io += ind.count;
    }
    po += a.length / 3;
  }
  const out = new THREE.BufferGeometry();
  out.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  out.setIndex(new THREE.BufferAttribute(idx, 1));
  return out;
}

export default function PoleLine3D({ fix, after, label }: { fix: Fix; after: boolean; label: string }) {
  const [ref, inView] = useInView<HTMLDivElement>("120px");
  const reduced = useReducedMotion();
  const coarse = useMedia("(pointer: coarse)");
  const sky = useMemo(() => col("--data-sky"), []);
  return (
    <div ref={ref} className="poles" role="img" aria-label={label}>
      <Canvas
        flat
        frameloop={inView ? "always" : "never"}
        dpr={coarse ? [1, 1.25] : [1, 1.75]}
        camera={{ fov: 34, near: 1, far: 600, position: [0, 78, 112] }}
        gl={{ antialias: true }}
        onCreated={({ scene }) => {
          scene.background = sky;
        }}
        style={{ touchAction: "pan-y" }}
      >
        <Scene fix={fix} after={after} reduced={reduced} />
        <OrbitControls enabled={!coarse} enablePan={false} enableDamping maxPolarAngle={1.25} minDistance={40} maxDistance={180} autoRotate={!reduced} autoRotateSpeed={0.35} target={[0, 2, 0]} />
      </Canvas>
    </div>
  );
}
