// The simulated district in 3D: 9,450 instanced buildings whose windows show each home's status,
// transformers with a load ring, feeder lines that pulse while power flows, and a shared camera.
import { HOME } from "../lib/colours";
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { OrbitControls, PerformanceMonitor } from "@react-three/drei";
import { useId, useLayoutEffect, useMemo, useRef, type ComponentRef } from "react";
import * as THREE from "three";
import type { Layout } from "../data/types";
import { tokenRGB, useInView, useMedia, useReducedMotion } from "../lib/util";
import { getState, setState } from "../store";
import type { CityProps } from "./City2D";
import { camSync, heroPose, presetPose } from "./cameraSync";
import { buildingFragment, buildingVertex, lineFragment, lineVertex, ringFragment, ringVertex } from "./shaders";

const LINE_Y = 2.0;
const RING_Y = 2.05;
const perfOff = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("perf") === "off";

const col = (name: string) => new THREE.Color().setRGB(...tokenRGB(name), THREE.SRGBColorSpace);
const vec = (name: string) => new THREE.Vector3(...tokenRGB(name));

// ---------------------------------------------------------------------------
// Static geometry built once per layout
// ---------------------------------------------------------------------------
function useCityGeometry(layout: Layout) {
  return useMemo(() => {
    const n = layout.n_homes;
    const h = layout.homes;
    const box = new THREE.BoxGeometry(1, 1, 1);
    box.translate(0, 0.5, 0);
    const seed = new Float32Array(n);
    const floors = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      seed[i] = ((i * 2654435761) % 1000) / 1000;
      floors[i] = h.floors[i];
    }
    box.setAttribute("aSeed", new THREE.InstancedBufferAttribute(seed, 1));
    box.setAttribute("aFloors", new THREE.InstancedBufferAttribute(floors, 1));
    box.setAttribute("aStatus", new THREE.InstancedBufferAttribute(new Float32Array(n), 1));
    box.setAttribute("aStatusB", new THREE.InstancedBufferAttribute(new Float32Array(n), 1));

    // feeder lines: trunk polylines and taps, with distance along the line from the substation
    const pos: number[] = [];
    const dist: number[] = [];
    const lineFeeder: number[] = [];
    const lineDt: number[] = [];
    let dtCursor = 0;
    for (const f of layout.feeders) {
      let acc = 0;
      const cum = [0];
      for (let k = 1; k < f.trunk.length; k++) {
        const [x0, z0] = f.trunk[k - 1];
        const [x1, z1] = f.trunk[k];
        const len = Math.hypot(x1 - x0, z1 - z0);
        pos.push(x0, LINE_Y, z0, x1, LINE_Y, z1);
        dist.push(acc, acc + len);
        acc += len;
        cum.push(acc);
        lineFeeder.push(f.index, f.index);
        lineDt.push(-1, -1);
      }
      const knee = f.trunk[f.trunk.length - 2];
      f.taps.forEach(([x1, z1, x2, z2], k) => {
        // distance along the trunk where the tap leaves it (the trunk's last leg runs north along x = const)
        const along = cum[cum.length - 2] + Math.abs(knee[1] - z1);
        const len = Math.hypot(x2 - x1, z2 - z1);
        pos.push(x1, LINE_Y, z1, x2, LINE_Y, z2);
        dist.push(along, along + len);
        lineFeeder.push(f.index, f.index);
        const dt = dtCursor + k;
        lineDt.push(dt, dt);
      });
      dtCursor += f.taps.length;
    }
    const lines = new THREE.BufferGeometry();
    lines.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    lines.setAttribute("aDist", new THREE.Float32BufferAttribute(dist, 1));
    lines.setAttribute("aFlow", new THREE.Float32BufferAttribute(new Float32Array(dist.length).fill(1), 1));
    lines.setAttribute("aFlowB", new THREE.Float32BufferAttribute(new Float32Array(dist.length).fill(1), 1));

    const ring = new THREE.PlaneGeometry(1, 1);
    ring.setAttribute("aLoad", new THREE.InstancedBufferAttribute(new Float32Array(layout.n_dts), 1));
    ring.setAttribute("aLoadB", new THREE.InstancedBufferAttribute(new Float32Array(layout.n_dts), 1));
    return { box, lines, ring, lineFeeder, lineDt };
  }, [layout]);
}

// ---------------------------------------------------------------------------
// Scene
// ---------------------------------------------------------------------------
type SceneProps = CityProps & { syncCam: boolean; controlsOn: boolean; reduced: boolean; labelRefs?: React.RefObject<(HTMLSpanElement | null)[]> };

/** Neighbourhood names as DOM labels, moved every frame to where their 3D anchor lands on screen. */
function LabelProjector({ layout, refs }: { layout: Layout; refs: React.RefObject<(HTMLSpanElement | null)[]> }) {
  const { camera, size } = useThree();
  const v = useMemo(() => new THREE.Vector3(), []);
  useFrame(() => {
    layout.feeders.forEach((f, k) => {
      const el = refs.current?.[k];
      if (!el) return;
      v.set(f.label[0], 0, f.label[1] + 2).project(camera);
      const visible = v.z < 1 && Math.abs(v.x) < 1.05 && Math.abs(v.y) < 1.05;
      const half = el.offsetWidth / 2 + 6;
      const x = Math.min(size.width - half, Math.max(half, ((v.x + 1) / 2) * size.width));
      el.style.opacity = visible ? "1" : "0";
      el.style.transform = `translate(-50%, -50%) translate(${x}px, ${((1 - v.y) / 2) * size.height}px)`;
    });
  });
  return null;
}

function Scene({ layout, decoded, side, rightSide, divider = 0.5, highlight, onHover, onPick, hero, syncCam, controlsOn, reduced, labelRefs }: SceneProps) {
  const g = useCityGeometry(layout);
  const meshRef = useRef<THREE.InstancedMesh>(null);
  const kioskRef = useRef<THREE.InstancedMesh>(null);
  const ringRef = useRef<THREE.InstancedMesh>(null);
  const { gl } = useThree();
  const compare = !!rightSide && !hero;

  const mats = useMemo(() => {
    const res = { value: new THREE.Vector2(1, 1) };
    const shared = { uMode: { value: 0 }, uDivider: { value: 0.5 }, uRes: res };
    const building = new THREE.ShaderMaterial({
      vertexShader: buildingVertex,
      fragmentShader: buildingFragment,
      uniforms: {
        ...shared,
        uWall: { value: vec("--data-wall") },
        uRoof: { value: vec("--data-roof") },
        uLit: { value: vec(HOME.lit) },
        uLitGlow: { value: vec(HOME.litGlow) },
        uTrim: { value: vec(HOME.limited) },
        uTrip: { value: vec(HOME.paused) },
        uDarkGlass: { value: vec("--data-dark-glass") },
        uUnlit: { value: vec(HOME.cut) },
        uSky: { value: vec("--data-sky") },
        uTime: { value: 0 },
        uBlink: { value: 0 },
        uFogNear: { value: 160 },
        uFogFar: { value: 420 },
      },
    });
    const ring = new THREE.ShaderMaterial({
      vertexShader: ringVertex,
      fragmentShader: ringFragment,
      transparent: true,
      depthWrite: false,
      side: THREE.DoubleSide,
      uniforms: { ...shared, uRing: { value: vec("--color-ink-2") }, uOver: { value: vec(HOME.over) }, uTrack: { value: vec("--color-rule-2") } },
    });
    const line = new THREE.ShaderMaterial({
      vertexShader: lineVertex,
      fragmentShader: lineFragment,
      transparent: true,
      depthWrite: false,
      uniforms: { ...shared, uLine: { value: vec("--data-line") }, uPulse: { value: vec("--data-pulse") }, uTime: { value: 0 }, uAnimate: { value: 1 } },
    });
    return { building, ring, line, shared };
  }, []);

  // instance transforms
  useLayoutEffect(() => {
    const m = meshRef.current;
    if (!m) return;
    const h = layout.homes;
    const o = new THREE.Object3D();
    for (let i = 0; i < layout.n_homes; i++) {
      o.position.set(h.x[i], 0, h.z[i]);
      o.rotation.set(0, h.rot[i], 0);
      o.scale.set(h.w[i], h.floors[i] * layout.floor_height, h.d[i]);
      o.updateMatrix();
      m.setMatrixAt(i, o.matrix);
    }
    m.instanceMatrix.needsUpdate = true;
    m.computeBoundingSphere();
    const k = kioskRef.current;
    const r = ringRef.current;
    for (let j = 0; j < layout.n_dts; j++) {
      if (k) {
        o.position.set(layout.dts.x[j], 0, layout.dts.z[j]);
        o.rotation.set(0, 0, 0);
        o.scale.set(0.7, 1.1, 0.7);
        o.updateMatrix();
        k.setMatrixAt(j, o.matrix);
      }
      if (r) {
        o.position.set(layout.dts.x[j], RING_Y, layout.dts.z[j]);
        o.rotation.set(-Math.PI / 2, 0, 0);
        o.scale.setScalar(3.0);
        o.updateMatrix();
        r.setMatrixAt(j, o.matrix);
      }
    }
    if (k) k.instanceMatrix.needsUpdate = true;
    if (r) r.instanceMatrix.needsUpdate = true;
  }, [layout]);

  // per-frame: the evening's state at the current minute
  const last = useRef("");
  const bufA = useRef(new Uint8Array(layout.n_homes));
  const bufB = useRef(new Uint8Array(layout.n_homes));
  const size = useRef(new THREE.Vector2());
  useFrame(({ clock }) => {
    const s = getState();
    const t = Math.floor(s.minute);
    gl.getDrawingBufferSize(size.current);
    mats.shared.uRes.value.copy(size.current);
    mats.shared.uMode.value = compare ? 1 : 0;
    mats.shared.uDivider.value = divider;
    mats.building.uniforms.uTime.value = clock.elapsedTime;
    mats.building.uniforms.uBlink.value = !reduced ? 1 : 0;
    mats.line.uniforms.uTime.value = clock.elapsedTime;
    mats.line.uniforms.uAnimate.value = reduced ? 0 : 1;
    const key = `${t}|${decoded?.sc.pct ?? "-"}|${side}|${rightSide ?? "-"}|${hero ? 1 : 0}`;
    if (key === last.current) return;
    last.current = key;
    const aS = g.box.getAttribute("aStatus") as THREE.InstancedBufferAttribute;
    const aB = g.box.getAttribute("aStatusB") as THREE.InstancedBufferAttribute;
    const live = decoded && !hero;
    const fa = live ? decoded.frame(side, t, bufA.current) : null;
    const fb = live && rightSide ? decoded.frame(rightSide, t, bufB.current) : null;
    const A = aS.array as Float32Array;
    const B = aB.array as Float32Array;
    for (let i = 0; i < layout.n_homes; i++) {
      A[i] = fa ? fa[i] : 0;
      B[i] = fb ? fb[i] : A[i];
    }
    aS.needsUpdate = true;
    aB.needsUpdate = true;
    const la = live ? decoded.loadingRow(side, t) : null;
    const lb = live && rightSide ? decoded.loadingRow(rightSide, t) : null;
    const rl = g.ring.getAttribute("aLoad") as THREE.InstancedBufferAttribute;
    const rlb = g.ring.getAttribute("aLoadB") as THREE.InstancedBufferAttribute;
    for (let j = 0; j < layout.n_dts; j++) {
      (rl.array as Float32Array)[j] = la ? la[j] / 100 : 0.55;
      (rlb.array as Float32Array)[j] = lb ? lb[j] / 100 : (rl.array as Float32Array)[j];
    }
    rl.needsUpdate = true;
    rlb.needsUpdate = true;
    const fl = g.lines.getAttribute("aFlow") as THREE.BufferAttribute;
    const flb = g.lines.getAttribute("aFlowB") as THREE.BufferAttribute;
    const feederOn = (row: Uint8Array | null, f: number) => {
      if (!row) return 1;
      for (let j = 0; j < layout.n_dts; j++) if (layout.dts.feeder[j] === f && row[j] > 0) return 1;
      return 0;
    };
    for (let v = 0; v < g.lineDt.length; v++) {
      const dt = g.lineDt[v];
      const f = g.lineFeeder[v];
      (fl.array as Float32Array)[v] = dt < 0 ? feederOn(la, f) : la ? Math.min(1, la[dt] / 100) : 1;
      (flb.array as Float32Array)[v] = dt < 0 ? feederOn(lb ?? la, f) : lb ? Math.min(1, lb[dt] / 100) : (fl.array as Float32Array)[v];
    }
    fl.needsUpdate = true;
    flb.needsUpdate = true;
  });

  const ground = useMemo(() => {
    let minX = Infinity;
    let maxX = -Infinity;
    let minZ = Infinity;
    for (const f of layout.feeders) {
      minX = Math.min(minX, f.bounds.min_x);
      maxX = Math.max(maxX, f.bounds.max_x);
      minZ = Math.min(minZ, f.bounds.min_z);
    }
    return { cx: (minX + maxX) / 2, cz: (minZ + layout.substation.z) / 2, w: maxX - minX + 600, d: layout.substation.z - minZ + 600 };
  }, [layout]);
  const colours = useMemo(
    () => ({ ground: col("--data-ground"), pad: col("--data-street"), kiosk: col("--color-paper-3"), sub: col("--color-ink-2"), marker: col("--color-ink") }),
    [],
  );
  const h = layout.homes;

  return (
    <>
      <mesh rotation-x={-Math.PI / 2} position={[ground.cx, -0.02, ground.cz]}>
        <planeGeometry args={[ground.w, ground.d]} />
        <meshBasicMaterial color={colours.ground} />
      </mesh>
      {layout.feeders.map((f) => (
        <mesh key={f.id} rotation-x={-Math.PI / 2} position={[(f.bounds.min_x + f.bounds.max_x) / 2, 0, (f.bounds.min_z + f.bounds.max_z) / 2]}>
          <planeGeometry args={[f.bounds.max_x - f.bounds.min_x + 2, f.bounds.max_z - f.bounds.min_z + 2]} />
          <meshBasicMaterial color={colours.pad} />
        </mesh>
      ))}
      <instancedMesh
        ref={meshRef}
        args={[g.box, mats.building, layout.n_homes]}
        frustumCulled={false}
        onPointerMove={(e: ThreeEvent<PointerEvent>) => {
          if (!onHover) return;
          e.stopPropagation();
          onHover(e.instanceId ?? null, e.nativeEvent.clientX, e.nativeEvent.clientY);
        }}
        onPointerOut={() => onHover?.(null, 0, 0)}
        onClick={(e: ThreeEvent<MouseEvent>) => {
          if (!onPick || e.instanceId === undefined) return;
          e.stopPropagation();
          onPick(e.instanceId, e.nativeEvent.clientX, e.nativeEvent.clientY);
        }}
      />
      <instancedMesh ref={kioskRef} args={[undefined, undefined, layout.n_dts]} frustumCulled={false}>
        <boxGeometry args={[1, 1, 1]} />
        <meshBasicMaterial color={colours.kiosk} />
      </instancedMesh>
      <instancedMesh ref={ringRef} args={[g.ring, mats.ring, layout.n_dts]} frustumCulled={false} renderOrder={2} />
      <lineSegments geometry={g.lines} material={mats.line} renderOrder={1} />
      <group position={[layout.substation.x, 0, layout.substation.z]}>
        <mesh rotation-x={-Math.PI / 2} position={[0, 0.01, 0]}>
          <planeGeometry args={[12, 7]} />
          <meshBasicMaterial color={colours.kiosk} />
        </mesh>
        {[-3.5, 0, 3.5].map((x) => (
          <mesh key={x} position={[x, 1, 0]}>
            <boxGeometry args={[2, 2, 2.4]} />
            <meshBasicMaterial color={colours.sub} />
          </mesh>
        ))}
      </group>
      {highlight?.map((i) => (
        <mesh
          key={i}
          position={[h.x[i], h.floors[i] * layout.floor_height + 1.6, h.z[i]]}
          onClick={(e: ThreeEvent<MouseEvent>) => {
            e.stopPropagation();
            onPick?.(i, e.nativeEvent.clientX, e.nativeEvent.clientY);
          }}
          onPointerMove={(e: ThreeEvent<PointerEvent>) => {
            e.stopPropagation();
            onHover?.(i, e.nativeEvent.clientX, e.nativeEvent.clientY);
          }}
          onPointerOut={() => onHover?.(null, 0, 0)}
        >
          <octahedronGeometry args={[0.55, 0]} />
          <meshBasicMaterial color={colours.marker} />
        </mesh>
      ))}
      {labelRefs && <LabelProjector layout={layout} refs={labelRefs} />}
      <CameraRig layout={layout} hero={!!hero} sync={syncCam} enabled={controlsOn} reduced={reduced} />
    </>
  );
}

// ---------------------------------------------------------------------------
// Camera: orbit, presets, and sync between the two panels
// ---------------------------------------------------------------------------
function CameraRig({ layout, hero, sync, enabled, reduced }: { layout: Layout; hero: boolean; sync: boolean; enabled: boolean; reduced: boolean }) {
  const controls = useRef<ComponentRef<typeof OrbitControls>>(null);
  const { camera, size } = useThree();
  const id = useId();
  const st = useRef({ rev: -1, reqRev: 0, lastUser: -1e9, anim: null as null | { p0: THREE.Vector3; t0: THREE.Vector3; p1: THREE.Vector3; t1: THREE.Vector3; start: number } });

  useLayoutEffect(() => {
    const c = controls.current;
    const pose = hero
      ? heroPose(layout)
      : sync && camSync.rev > 0
        ? { pos: camSync.pos.clone(), target: camSync.target.clone() }
        : presetPose(layout, "district", size.width / Math.max(1, size.height));
    camera.position.copy(pose.pos);
    if (c) {
      c.target.copy(pose.target);
      c.update();
    }
    st.current.reqRev = camSync.requestRev;
    st.current.rev = camSync.rev;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout, hero]);

  useFrame(() => {
    const c = controls.current;
    if (!c) return;
    const now = performance.now();
    const s = st.current;
    if (sync && camSync.request && camSync.request.rev > s.reqRev) {
      s.reqRev = camSync.request.rev;
      if (reduced) {
        camera.position.copy(camSync.request.pos);
        c.target.copy(camSync.request.target);
      } else {
        s.anim = { p0: camera.position.clone(), t0: c.target.clone(), p1: camSync.request.pos.clone(), t1: camSync.request.target.clone(), start: now };
      }
    }
    if (s.anim) {
      const k = Math.min(1, (now - s.anim.start) / 900);
      const e = 1 - Math.pow(1 - k, 3);
      camera.position.lerpVectors(s.anim.p0, s.anim.p1, e);
      c.target.lerpVectors(s.anim.t0, s.anim.t1, e);
      if (k >= 1) s.anim = null;
    } else if (sync && now - s.lastUser > 1200 && camSync.rev > s.rev && camSync.owner !== id) {
      camera.position.copy(camSync.pos);
      c.target.copy(camSync.target);
      s.rev = camSync.rev;
    }
    c.update();
    if (sync && now - s.lastUser < 1200) {
      camSync.pos.copy(camera.position);
      camSync.target.copy(c.target);
      camSync.rev += 1;
      camSync.owner = id;
      s.rev = camSync.rev;
    }
  });

  return (
    <OrbitControls
      ref={controls}
      enabled={enabled}
      enableDamping
      dampingFactor={0.08}
      autoRotate={hero && !reduced}
      autoRotateSpeed={0.16}
      maxPolarAngle={1.32}
      minDistance={20}
      maxDistance={460}
      onStart={() => (st.current.lastUser = performance.now())}
      onChange={() => {
        if (st.current.lastUser > 0 && performance.now() - st.current.lastUser < 1200) st.current.lastUser = performance.now();
      }}
    />
  );
}

// ---------------------------------------------------------------------------
// The component
// ---------------------------------------------------------------------------
export default function City3D(props: CityProps) {
  const { layout, hero, label } = props;
  const [viewRef, inView] = useInView<HTMLDivElement>("120px");
  const reduced = useReducedMotion();
  const coarse = useMedia("(pointer: coarse)");
  // touch: a vertical swipe scrolls the page (touch-action: pan-y), a sideways drag turns the camera
  const controlsOn = !hero;
  const sky = useMemo(() => (typeof window !== "undefined" ? col("--data-sky") : undefined), []);
  const labelRefs = useRef<(HTMLSpanElement | null)[]>([]);

  return (
    <div ref={viewRef} className={`city city--3d${hero ? " city--hero" : ""}`}>
      <div className="city__frame" role="img" aria-label={label}>
        <Canvas
          flat
          frameloop={inView ? "always" : "never"}
          dpr={coarse ? [1, 1.25] : [1, 1.75]}
          camera={{ fov: 36, near: 1, far: 1400, position: [0, 160, 160] }}
          gl={{ antialias: true, alpha: false, powerPreference: "high-performance" }}
          onCreated={({ scene }) => {
            if (sky) scene.background = sky;
          }}
          style={{ touchAction: "pan-y" }}
        >
          {!perfOff && !hero && <PerformanceMonitor bounds={(r) => [Math.min(24, r * 0.4), r]} flipflops={3} onFallback={() => setState({ render: "2d" })} />}
          <Scene {...props} syncCam={!hero} controlsOn={controlsOn} reduced={reduced} labelRefs={hero ? undefined : labelRefs} />
        </Canvas>
      </div>
      {!hero && (
        <div className="city__labels" aria-hidden="true">
          {layout.feeders.map((f, k) => (
            <span
              key={f.id}
              className="city-label"
              ref={(el) => {
                labelRefs.current[k] = el;
              }}
            >
              {f.name.toLowerCase()}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
