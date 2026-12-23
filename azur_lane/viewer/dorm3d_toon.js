/* ============================================================
   Dorm3D 卡通渲染（近似游戏内 blhx/character/toon_lit_char_dormitory）
   - 二值化半兰伯特明暗 + 材质自带的阴影色（_DepthDiffShadowTint）
   - ILM 贴图 G 通道作为固有阴影 / AO
   - 屏幕空间边缘光（_ActualRimLightTint）
   - 反向外壳描边（颜色 = 贴图 × _OutlineTintPreLight，宽度参考 _OutlineWidth）
   光源固定在相机空间（对应 Unity 材质里的 _UseCustomLightDir），
   旋转查看时角色始终保持游戏内那种正面受光的观感。
   ============================================================ */
import * as THREE from 'three';

const globals = {
  uResolution: { value: new THREE.Vector2(1280, 720) },
  uLightDir: { value: new THREE.Vector3(-0.42, 0.62, 0.66).normalize() },
};

export function setToonResolution(w, h) {
  globals.uResolution.value.set(Math.max(1, w), Math.max(1, h));
}

const VERT_COMMON = /* glsl */ `
#include <common>
#include <morphtarget_pars_vertex>
#include <skinning_pars_vertex>
varying vec2 vUv;
`;

const TOON_VERT = /* glsl */ `
${VERT_COMMON}
varying vec3 vN;
varying vec3 vViewPos;
void main() {
  vUv = uv;
  #include <beginnormal_vertex>
  #include <morphnormal_vertex>
  #include <skinbase_vertex>
  #include <skinnormal_vertex>
  #include <defaultnormal_vertex>
  vN = normalize(transformedNormal);
  #include <begin_vertex>
  #include <morphtarget_vertex>
  #include <skinning_vertex>
  #include <project_vertex>
  vViewPos = -mvPosition.xyz;
}
`;

const TOON_FRAG = /* glsl */ `
uniform sampler2D uMap;
#ifdef USE_ILM
uniform sampler2D uIlm;
#endif
uniform vec3 uBaseColor;
uniform vec3 uShadowTint;
uniform vec3 uRimTint;
uniform vec3 uLightDir;
uniform float uThreshold;
uniform float uFeather;
uniform float uFaceMode;
uniform float uAlphaCut;
varying vec2 vUv;
varying vec3 vN;
varying vec3 vViewPos;
void main() {
  vec4 tex = texture2D(uMap, vUv);
  if (tex.a < uAlphaCut) discard;
  vec3 base = tex.rgb * uBaseColor;

  vec3 N = normalize(vN);
  if (!gl_FrontFacing) N = -N;
  float hl = dot(N, uLightDir) * 0.5 + 0.5;
  float ao = 1.0;
  #ifdef USE_ILM
    ao = texture2D(uIlm, vUv).g;
  #endif
  float s = hl * mix(1.0, ao, 0.7);
  float lit = smoothstep(uThreshold - uFeather, uThreshold + uFeather, s);
  lit = mix(lit, max(lit, 0.82), uFaceMode);
  vec3 col = base * mix(uShadowTint, vec3(1.0), lit);

  vec3 V = normalize(vViewPos);
  float fr = 1.0 - clamp(dot(N, V), 0.0, 1.0);
  float rim = smoothstep(0.58, 0.86, fr) * (0.55 + 0.45 * lit);
  col += (base * 0.6 + 0.4) * uRimTint * rim;

  gl_FragColor = vec4(col, 1.0);
  #include <colorspace_fragment>
}
`;

const OUTLINE_VERT = /* glsl */ `
${VERT_COMMON}
attribute vec3 smoothNormal;
uniform vec2 uResolution;
uniform float uWidth;
void main() {
  vUv = uv;
  // 描边用“按位置平均”的平滑法线：头发等硬边网格的分裂法线会让外壳裂开，
  // 在发束之间露出一块块黑色。
  vec3 objectNormal = smoothNormal;
  #include <skinbase_vertex>
  #include <skinnormal_vertex>
  vec3 nView = normalize(normalMatrix * objectNormal);
  #include <begin_vertex>
  #include <morphtarget_vertex>
  #include <skinning_vertex>
  #include <project_vertex>
  // 正对 / 背对相机的面外扩只会在内部形成黑块，按视线夹角衰减，只保留轮廓
  float edge = smoothstep(0.08, 0.55, 1.0 - abs(nView.z));
  vec4 clipN = projectionMatrix * vec4(nView, 0.0);
  vec2 dir = clipN.xy;
  float len = length(dir);
  if (len > 1e-5) {
    // 远近自适应：拉远时线变细
    float distScale = clamp(1.6 / max(gl_Position.w, 0.2), 0.35, 1.0);
    gl_Position.xy += (dir / len) * uWidth * edge * distScale * gl_Position.w * 2.0 / uResolution;
  }
  gl_Position.z += 0.0002 * gl_Position.w;
}
`;

const OUTLINE_FRAG = /* glsl */ `
uniform sampler2D uMap;
uniform vec3 uBaseColor;
uniform vec3 uOutlineTint;
uniform float uAlphaCut;
varying vec2 vUv;
void main() {
  vec4 tex = texture2D(uMap, vUv);
  if (tex.a < uAlphaCut) discard;
  gl_FragColor = vec4(tex.rgb * uBaseColor * uOutlineTint, 1.0);
  #include <colorspace_fragment>
}
`;

const vec3Of = (arr, fallback) =>
  Array.isArray(arr) && arr.length >= 3
    ? new THREE.Vector3(+arr[0] || 0, +arr[1] || 0, +arr[2] || 0)
    : fallback.clone();

/** 把阴影色加深一些：材质里的值是配合游戏内多层光照用的，单层近似时偏浅 */
function deepenShadow(tint, k) {
  return new THREE.Vector3(
    THREE.MathUtils.clamp(1 - (1 - tint.x) * k, 0.45, 1),
    THREE.MathUtils.clamp(1 - (1 - tint.y) * k, 0.45, 1),
    THREE.MathUtils.clamp(1 - (1 - tint.z) * k, 0.45, 1)
  );
}

function isToonShader(ud) {
  return /toon_lit_char/i.test(String(ud?.shader || ''));
}

async function loadTex(parser, index) {
  if (!parser || !Number.isInteger(index)) return null;
  try {
    const tex = await parser.getDependency('texture', index);
    return tex || null;
  } catch {
    return null;
  }
}

function makeToonMaterial(src, ud, ilm) {
  const p = ud.p || {};
  const c = ud.c || {};
  const isFace = Number(p._FaceShadingEnable) === 1;
  const isHair = /_BLHX_KAJIYA_KAY/.test(JSON.stringify(ud.kw || [])) || /hair/i.test(src.name);
  const alphaClip = Number(p._EnableAlphaClip) === 1;

  const shadowRaw = vec3Of(c._DepthDiffShadowTint, new THREE.Vector3(0.93, 0.86, 0.88));
  const shadow = deepenShadow(shadowRaw, isHair ? 1.6 : 2.2);

  const rimRaw = vec3Of(c._ActualRimLightTint, new THREE.Vector3(0.15, 0.2, 0.3));
  const rim = new THREE.Vector3(
    Math.min(rimRaw.x, 0.32),
    Math.min(rimRaw.y, 0.34),
    Math.min(rimRaw.z, 0.4)
  ).multiplyScalar(isFace ? 0.55 : 1);

  const base = vec3Of(c._BaseColor, new THREE.Vector3(1, 1, 1));

  const mat = new THREE.ShaderMaterial({
    name: `${src.name}#toon`,
    uniforms: {
      uMap: { value: src.map || null },
      uIlm: { value: ilm },
      uBaseColor: { value: base },
      uShadowTint: { value: shadow },
      uRimTint: { value: rim },
      uLightDir: globals.uLightDir,
      uThreshold: { value: isHair ? 0.46 : 0.5 },
      uFeather: { value: isFace ? 0.12 : 0.035 },
      uFaceMode: { value: isFace ? 1 : 0 },
      uAlphaCut: { value: alphaClip ? (Number(p._Cutoff) || 0.5) : -1 },
    },
    defines: ilm ? { USE_ILM: '' } : {},
    vertexShader: TOON_VERT,
    fragmentShader: TOON_FRAG,
    side: src.side,
  });
  mat.userData = { ...ud, toon: true };
  return mat;
}

function makeOutlineMaterial(src, ud) {
  const p = ud.p || {};
  const c = ud.c || {};
  const isFace = Number(p._FaceShadingEnable) === 1;
  const isHair = /_BLHX_KAJIYA_KAY/.test(JSON.stringify(ud.kw || [])) || /hair/i.test(src.name);
  const alphaClip = Number(p._EnableAlphaClip) === 1;
  const widthParam = Number(p._OutlineWidth);
  const kind = isHair ? 0.55 : isFace ? 0.7 : 1.0;
  const widthPx = THREE.MathUtils.clamp((Number.isFinite(widthParam) ? widthParam : 20) / 20, 0.4, 1.4) * kind;
  // 游戏里描边颜色还会再乘一次光照；这里单层近似，头发描边用更浅的同色系，避免发丝发黑
  const raw = vec3Of(c._OutlineTintPreLight, new THREE.Vector3(0.35, 0.3, 0.3));
  const lift = isHair ? 0.45 : 0.15;
  const tint = new THREE.Vector3(
    raw.x + (1 - raw.x) * lift,
    raw.y + (1 - raw.y) * lift,
    raw.z + (1 - raw.z) * lift
  );

  const mat = new THREE.ShaderMaterial({
    name: `${src.name}#outline`,
    uniforms: {
      uMap: { value: src.map || null },
      uBaseColor: { value: vec3Of(c._BaseColor, new THREE.Vector3(1, 1, 1)) },
      uOutlineTint: { value: tint },
      uAlphaCut: { value: alphaClip ? (Number(p._Cutoff) || 0.5) : -1 },
      uWidth: { value: widthPx * Math.min(window.devicePixelRatio || 1, 2) },
      uResolution: globals.uResolution,
    },
    vertexShader: OUTLINE_VERT,
    fragmentShader: OUTLINE_FRAG,
    side: THREE.BackSide,
  });
  mat.userData = { outline: true };
  return mat;
}

/** 为描边生成平滑法线：同一位置的顶点（UV/硬边拆分出来的）取平均法线 */
function ensureSmoothNormal(geometry) {
  if (geometry.getAttribute('smoothNormal')) return;
  const pos = geometry.getAttribute('position');
  const nor = geometry.getAttribute('normal');
  if (!pos || !nor) return;
  const n = pos.count;
  const out = new Float32Array(n * 3);
  const map = new Map();
  const q = 1e4;
  const keys = new Array(n);
  for (let i = 0; i < n; i++) {
    const k = `${Math.round(pos.getX(i) * q)},${Math.round(pos.getY(i) * q)},${Math.round(pos.getZ(i) * q)}`;
    keys[i] = k;
    let acc = map.get(k);
    if (!acc) {
      acc = [0, 0, 0];
      map.set(k, acc);
    }
    acc[0] += nor.getX(i);
    acc[1] += nor.getY(i);
    acc[2] += nor.getZ(i);
  }
  for (let i = 0; i < n; i++) {
    const a = map.get(keys[i]);
    let x = a[0], y = a[1], z = a[2];
    const l = Math.hypot(x, y, z);
    if (l < 1e-6) {
      x = nor.getX(i); y = nor.getY(i); z = nor.getZ(i);
    } else {
      x /= l; y /= l; z /= l;
    }
    out[i * 3] = x;
    out[i * 3 + 1] = y;
    out[i * 3 + 2] = z;
  }
  geometry.setAttribute('smoothNormal', new THREE.BufferAttribute(out, 3));
}

function addOutline(mesh, mat) {
  ensureSmoothNormal(mesh.geometry);
  let outline;
  if (mesh.isSkinnedMesh) {
    outline = new THREE.SkinnedMesh(mesh.geometry, mat);
    outline.bindMode = mesh.bindMode;
    outline.bind(mesh.skeleton, mesh.bindMatrix);
  } else {
    outline = new THREE.Mesh(mesh.geometry, mat);
  }
  outline.name = `${mesh.name}#outline`;
  if (mesh.morphTargetInfluences) {
    // 共享同一个数组：AnimationMixer 驱动本体表情时描边同步变形
    outline.morphTargetInfluences = mesh.morphTargetInfluences;
    outline.morphTargetDictionary = mesh.morphTargetDictionary;
  }
  outline.position.copy(mesh.position);
  outline.quaternion.copy(mesh.quaternion);
  outline.scale.copy(mesh.scale);
  outline.frustumCulled = false;
  outline.userData.isOutline = true;
  mesh.parent?.add(outline);
  return outline;
}

/**
 * 把 GLTFLoader 产出的角色材质替换为卡通材质，并为主体网格添加描边。
 * 需要在 GLTFLoader.parse 完成后、加入场景之前调用。
 */
export async function applyToon(gltf) {
  const parser = gltf.parser;
  const meshes = [];
  gltf.scene.traverse((o) => {
    if (o.isMesh) meshes.push(o);
  });

  const ilmCache = new Map();
  const toonCache = new Map();
  const outlineCache = new Map();

  for (const mesh of meshes) {
    const src = mesh.material;
    if (!src || Array.isArray(src)) continue;
    const ud = src.userData || {};
    if (!isToonShader(ud) || !src.map) continue;

    let toon = toonCache.get(src);
    if (!toon) {
      const ilmIndex = ud.t?._ILMMap;
      let ilm = null;
      if (Number.isInteger(ilmIndex)) {
        if (!ilmCache.has(ilmIndex)) ilmCache.set(ilmIndex, await loadTex(parser, ilmIndex));
        ilm = ilmCache.get(ilmIndex);
      }
      toon = makeToonMaterial(src, ud, ilm);
      toonCache.set(src, toon);
    }
    mesh.material = toon;

    const ow = Number(ud.p?._OutlineWidth);
    const outlineOn = Number(ud.p?._TraditionalOutlineEnable) !== 0 && !(Number.isFinite(ow) && ow <= 0);
    if (outlineOn) {
      let om = outlineCache.get(src);
      if (!om) {
        om = makeOutlineMaterial(src, ud);
        outlineCache.set(src, om);
      }
      addOutline(mesh, om);
    }
    src.dispose();
  }
}
