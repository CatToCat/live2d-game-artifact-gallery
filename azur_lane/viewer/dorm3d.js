/* ============================================================
   3D 宿舍（Dorm3D）查看器
   - 读取 viewer/dorm3d_manifest.json，按角色 / 换装懒加载本地 GLB
   - 资产为社区转换的 Dorm3D 模型：材质贴图信息保存在 extras.t._BaseMap，
     这里在交给 GLTFLoader 之前把它们补写成标准 glTF PBR / unlit 材质
   - three.js r160（shared/vendor/three），OrbitControls 旋转 / 缩放 / 平移

   本文件是 ES Module 源码；页面实际加载的是同目录的 dorm3d.bundle.js
   （单文件经典脚本，避免 Windows 下 python -m http.server 把 .js 当
   text/plain 导致模块脚本被浏览器拒绝）。修改后重新打包：
     npx esbuild azur_lane/viewer/dorm3d.js --bundle --format=iife --minify \
       --target=es2020 --alias:three=./shared/vendor/three/build/three.module.js \
       --outfile=azur_lane/viewer/dorm3d.bundle.js
   ============================================================ */
import * as THREE from 'three';
import { GLTFLoader } from '../../shared/vendor/three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from '../../shared/vendor/three/examples/jsm/controls/OrbitControls.js';
import { applyToon, setToonResolution } from './dorm3d_toon.js';

const MANIFEST_URL = 'dorm3d_manifest.json';
const DECO_URL = 'dorm3d_deco.json';
const CACHE_MAX = 3;               // 最多缓存 3 个已解析模型（每个约数十 MB 显存）
const FOV = 32;
const GLB_MAGIC = 0x46546c67;
const CHUNK_JSON = 0x4e4f534a;

const $ = (id) => document.getElementById(id);

const dom = {};
const state = {
  active: false,
  ready: false,          // three.js 场景是否就绪
  booting: null,
  manifest: null,
  girl: null,
  outfit: null,
  current: null,         // 当前挂在场景里的 cache entry
  cache: new Map(),      // outfitId -> entry（LRU）
  lastOutfit: new Map(), // girlId -> 上次查看的 outfitId
  seq: 0,
  abort: null,
  blink: true,
  autoRotate: false,
  userMoved: false,      // 用户动过相机后，resize 不再自动复位
  deco: null,            // 装扮数据清单
  sceneMoveMode: false,
};

let renderer = null;
let scene = null;
let camera = null;
let controls = null;
let worldRoot = null;
let gltfLoader = null;
let rafId = 0;
let lastT = 0;
let maxAniso = 1;
let decoPromise = null;
let sceneDrag = null;

/* ============================================================
   DOM / 生命周期
   ============================================================ */
function initDom() {
  dom.view = $('dorm3d-view');
  dom.stage = $('d3-stage');
  dom.canvas = $('d3-canvas');
  dom.autoRotate = $('d3-autorotate');
  dom.blink = $('d3-blink');
  dom.reset = $('d3-reset');
  dom.loading = $('d3-loading');
  dom.loadingText = $('d3-loading-text');
  dom.progress = $('d3-progress');
  dom.progressFill = $('d3-progress-fill');
  dom.error = $('d3-error');
  dom.errorTitle = $('d3-error-title');
  dom.errorMsg = $('d3-error-msg');
  dom.errorCode = $('d3-error-code');
  dom.retry = $('d3-retry');
  dom.bar = $('d3-bar');
  dom.drawer = $('d3-drawer');
  dom.drawerToggle = $('d3-drawer-toggle');
  dom.drawerBody = $('d3-drawer-body');
  dom.decoTabs = $('d3-deco-tabs');
  dom.sceneMove = $('d3-scene-move');
  dom.sceneMoveTools = $('d3-scene-move-tools');
  dom.sceneMoveHandle = $('d3-scene-move-handle');
  dom.sceneMoveLive = $('d3-scene-move-live');
  dom.hintLeft = $('d3-hint-left');
  dom.hintLeftAction = $('d3-hint-left-action');

  if (!dom.view || !dom.stage || !dom.canvas) return;

  dom.reset.addEventListener('click', resetView);
  dom.blink.addEventListener('click', toggleBlink);
  dom.autoRotate.addEventListener('click', toggleAutoRotate);
  dom.retry.addEventListener('click', retry);
  dom.canvas.addEventListener('dblclick', resetView);
  dom.modeRotate = $('d3-mode-rotate');
  dom.modeRotate?.addEventListener('click', () => setSceneMoveMode(false));
  dom.sceneMove?.addEventListener('click', () => setSceneMoveMode(true));
  dom.canvas.addEventListener('pointerdown', (event) => { if (state.sceneMoveMode) beginSceneMove(event); });
  dom.canvas.addEventListener('pointermove', moveSceneByPointer);
  dom.canvas.addEventListener('pointerup', endSceneMove);
  dom.canvas.addEventListener('pointercancel', endSceneMove);
  dom.canvas.addEventListener('lostpointercapture', endSceneMove);
  dom.sceneMoveHandle?.addEventListener('pointerdown', beginSceneMove);
  dom.sceneMoveHandle?.addEventListener('pointermove', moveSceneByPointer);
  dom.sceneMoveHandle?.addEventListener('pointerup', endSceneMove);
  dom.sceneMoveHandle?.addEventListener('pointercancel', endSceneMove);
  dom.sceneMoveHandle?.addEventListener('lostpointercapture', endSceneMove);
  dom.sceneMoveHandle?.addEventListener('keydown', moveSceneByKeyboard);
  dom.sceneMoveTools?.querySelectorAll('[data-dx][data-dz]').forEach((button) => {
    button.addEventListener('click', () => nudgeScene(Number(button.dataset.dx), Number(button.dataset.dz)));
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && state.sceneMoveMode) {
      setSceneMoveMode(false);
      dom.modeRotate?.focus({ preventScroll: true });
    }
  });

  if (dom.decoTabs) {
    dom.decoTabs.querySelectorAll('[role="tab"]').forEach((b) => {
      b.addEventListener('click', () => renderDecoPanel(b.dataset.tab));
    });
    dom.decoTabs.addEventListener('focusin', (event) => {
      const tab = event.target.closest('[role="tab"]');
      if (tab) renderDecoPanel(tab.dataset.tab);
    });
    dom.decoTabs.addEventListener('keydown', handleDecoTabKeydown);
  }
  if (dom.drawerToggle) {
    dom.drawerToggle.addEventListener('click', toggleDrawer);
  }
  if ('ResizeObserver' in window) {
    new ResizeObserver(() => resize()).observe(dom.stage);
  }
  window.addEventListener('resize', resize);

  document.addEventListener('viewchange', (e) => {
    if (e.detail === 'dorm3d-view') activate();
    else deactivate();
  });

  if (dom.view.classList.contains('on')) activate();
}

async function activate() {
  if (!dom.view) return;
  if (state.active) {
    resize();
    return;
  }
  state.active = true;
  if (!state.ready && !state.booting) {
    state.booting = boot().catch((err) => {
      console.error('[dorm3d] boot failed', err);
      state.booting = null;
    });
  }
  if (state.booting) await state.booting;
  if (!state.active) return;
  resize();
  startLoop();
}

function deactivate() {
  state.active = false;
  if (rafId) {
    cancelAnimationFrame(rafId);
    rafId = 0;
  }
  lastT = 0;
}

async function boot() {
  try {
    initThree();
  } catch (err) {
    console.error('[dorm3d] WebGL init failed', err);
    setLoading(false);
    showError(
      '无法初始化 3D 视图',
      '当前浏览器或设备不支持 WebGL，或硬件加速被禁用。请开启浏览器硬件加速后重试。'
    );
    throw err;
  }
  state.ready = true;

  setLoading(true, '读取 3D 清单…', null);
  let manifest;
  try {
    manifest = await fetchManifest();
  } catch (err) {
    setLoading(false);
    showError(
      '无法读取 3D 清单',
      '未找到 dorm3d_manifest.json，或页面未通过本地 HTTP 服务打开。请在仓库根目录运行同步脚本生成数据，并通过本地服务访问本页：',
      'python azur_lane/scripts/fetch_dorm3d.py'
    );
    throw err;
  }
  if (!manifest || !Array.isArray(manifest.girls) || !manifest.girls.length) {
    setLoading(false);
    showError(
      '3D 清单为空',
      'dorm3d_manifest.json 中没有角色数据，请重新运行同步脚本生成清单。',
      'python azur_lane/scripts/fetch_dorm3d.py'
    );
    return;
  }

  state.manifest = manifest;
  // 默认空舞台，不自动载入角色；角色从右侧面板选择。
  enterDecorate();
  renderDecoPanel('girl');
  setLoading(false);
}

async function retry() {
  hideError();
  if (!state.ready) {
    if (!state.booting) {
      state.booting = boot().catch((err) => {
        console.error('[dorm3d] boot failed', err);
        state.booting = null;
      });
    }
    await state.booting;
    if (state.active) {
      resize();
      startLoop();
    }
    return;
  }
  try {
    const manifest = await fetchManifest(true);
    if (manifest && Array.isArray(manifest.girls) && manifest.girls.length) {
      const girlId = state.girl?.id;
      const outfitId = state.outfit?.id;
      state.manifest = manifest;
      if (!girlId) {
        renderDecoPanel(deco.currentTab || 'girl');
        setLoading(false);
        return;
      }
      const girl = manifest.girls.find((g) => String(g.id) === String(girlId));
      if (girl) {
        state.girl = girl;
        const outfit =
          girl.outfits?.find((o) => String(o.id) === String(outfitId) && o.available) ||
          girl.outfits?.find((o) => o.available) ||
          girl.outfits?.[0];
        if (outfit) selectOutfit(outfit);
        else {
          setLoading(false);
          showError('没有可用换装', `${girl.zh} 暂无 3D 换装数据。`);
          renderGirlPanel();
        }
        renderDecoPanel(deco.currentTab || 'girl');
        return;
      }
    }
  } catch (err) {
    console.warn('[dorm3d] manifest refresh failed', err);
  }
  if (state.girl && state.outfit) loadOutfit(state.outfit);
  else if (state.girl) selectGirl(state.girl);
}

/* ============================================================
   清单与 UI
   ============================================================ */
async function fetchManifest(noStore = false) {
  const res = await fetch(MANIFEST_URL, noStore ? { cache: 'no-store' } : undefined);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

/* ---- 装扮数据：按需加载，合并到 girl ---- */
async function loadDecoData() {
  if (state.deco) return state.deco;
  if (!decoPromise) {
    decoPromise = (async () => {
      const res = await fetch(DECO_URL, { cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.deco = new Map((data.girls || []).map((g) => [String(g.id), g]));
      return state.deco;
    })().catch((err) => {
      decoPromise = null;
      throw err;
    });
  }
  return decoPromise;
}

function getGirlDeco(girl) {
  if (!girl) return null;
  return state.deco?.get(String(girl.id)) || null;
}

/* ============================================================
   姿势动画（宿舍装扮 / 角色鉴赏共用）
   姿势 glb 只含骨骼动画轨道（Bip001 骨骼 + 少量 root 位移），
   骨骼名与角色 glb 完全一致，AnimationMixer 按名字绑定即可重定向。
   另外 gltf.scene.userData 里带有场景 extras：states（状态机）与
   place（角色相对家具的定位矩阵）。
   ============================================================ */
const poseCache = new Map(); // clip path -> Promise<{ clips, states, place, scene }>

async function loadPoseAsset(pose, signal) {
  if (!pose?.clip) throw new Error('姿势缺少动画文件');
  let p = poseCache.get(pose.clip);
  if (!p) {
    p = (async () => {
      const res = await fetch(pose.clip, { signal });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = await res.arrayBuffer();
      const gltf = await new Promise((resolve, reject) => {
        gltfLoader.parse(buf, '', resolve, reject);
      });
      const extras = gltf.scene?.userData || {};
      return {
        clips: gltf.animations || [],
        states: extras.states || null,
        start: extras.start || null,
        place: extras.place || null,
        scene: gltf.scene || null,
      };
    })();
    poseCache.set(pose.clip, p);
    p.catch(() => poseCache.delete(pose.clip));
  }
  return p;
}

function placeMatrix(place) {
  // place.matrix 是列主序 4x4；three 的 Matrix4.fromArray 也按列主序
  if (!place?.matrix || place.matrix.length < 16) return null;
  const m = new THREE.Matrix4().fromArray(place.matrix);
  return m;
}

/** 在角色上播放姿势；blink 动作淡出，姿势循环播放 */
async function playPose(entry, pose) {
  if (!entry?.mixer) return;
  const asset = await loadPoseAsset(pose, state.abort?.signal);
  const clip = asset.clips[0];
  if (!clip) return;
  if (entry.poseAction) {
    entry.poseAction.stop();
    entry.poseAction = null;
  }
  const action = entry.mixer.clipAction(clip);
  action.setLoop(THREE.LoopRepeat, Infinity);
  action.reset().fadeIn(0.35).play();
  entry.poseAction = action;
  if (entry.action) {
    entry.action.enabled = state.blink;
    entry.action.play();
  }
  entry.pose = pose;
}

function stopPose(entry) {
  if (!entry?.poseAction) return;
  entry.poseAction.stop();
  entry.poseAction = null;
  entry.pose = null;
  // 骨骼回到绑定姿态
  entry.scene?.traverse((o) => {
    if (o.isBone || o.isSkinnedMesh) o.updateMatrix(0, false);
  });
}

/* ============================================================
   宿舍装扮模式
   社区源没有整套房间模型，只有单件家具 + 姿势动画 + 相对家具的
   place.matrix 定位。这里自建一个深海黄铜风格的公寓背景，
   摆放家具、让角色坐到家具上，并按 pose glb 内嵌状态机还原
   玩家交互动作（点角色 → 播一次性反应动画 → 回到循环待机）。
   ============================================================ */
const furnCache = new Map(); // furnitureId -> { scene, width, depth }（不含角色坐标系）

async function loadFurniture(furn) {
  if (!furn?.model) throw new Error('家具缺少模型');
  let p = furnCache.get(furn.id);
  if (!p) {
    p = (async () => {
      const res = await fetch(furn.model, { signal: state.abort?.signal });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = await res.arrayBuffer();
      const gltf = await new Promise((resolve, reject) => {
        gltfLoader.parse(buf, '', resolve, reject);
      });
      // 家具材质是标准 blhx/scene/lit PBR，不需要 toon 转换
      gltf.scene.traverse((o) => {
        if (!o.isMesh) return;
        o.frustumCulled = false;
        o.castShadow = false;
        o.receiveShadow = false;
        const mats = Array.isArray(o.material) ? o.material : [o.material];
        for (const m of mats) {
          if (!m) continue;
          if (m.map) m.map.anisotropy = maxAniso;
          if (m.isMeshStandardMaterial) m.metalness = 0;
        }
      });
      gltf.scene.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(gltf.scene);
      const size = box.getSize(new THREE.Vector3());
      return { scene: gltf.scene, width: size.x || 1, depth: size.z || 1, height: size.y || 1 };
    })();
    furnCache.set(furn.id, p);
    p.catch(() => furnCache.delete(furn.id));
  }
  return p;
}

function buildRoomBackground() {
  const g = new THREE.Group();
  g.name = 'd3-room-bg';

  // 只保留一整块房间地面，不再绘制墙面或黄铜腰线。
  const floorGeo = new THREE.PlaneGeometry(64, 64);
  const floorTex = makeRoomFloorTexture();
  const floorMat = new THREE.MeshStandardMaterial({
    map: floorTex, roughness: 0.82, metalness: 0, color: 0xffffff,
  });
  const fl = new THREE.Mesh(floorGeo, floorMat);
  fl.rotation.x = -Math.PI / 2;
  fl.position.set(0, -0.008, 0);
  fl.receiveShadow = false;
  g.add(fl);
  return g;
}

function makeRoomFloorTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 512;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#29435f';
  ctx.fillRect(0, 0, 512, 512);
  // 木地板条
  for (let i = 0; i < 512; i += 32) {
    ctx.fillStyle = i % 64 === 0 ? '#304d6b' : '#29435f';
    ctx.fillRect(0, i, 512, 32);
    ctx.fillStyle = 'rgba(6,16,30,0.16)';
    ctx.fillRect(0, i, 512, 1);
  }
  // 纵向接缝
  for (let x = 0; x < 512; x += 128) {
    ctx.fillStyle = 'rgba(6,16,30,0.13)';
    ctx.fillRect(x, 0, 1, 512);
  }
  // 温和的蓝灰反光与边缘压暗，保持地板材质可见但不抢角色。
  const grad = ctx.createRadialGradient(256, 230, 30, 256, 256, 390);
  grad.addColorStop(0, 'rgba(166,195,222,0.12)');
  grad.addColorStop(1, 'rgba(8,20,36,0.18)');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 512, 512);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = maxAniso;
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(16, 16);
  return tex;
}

const deco = {
  room: null,
  furniture: new Map(), // id -> { root, data }
  placed: new Map(),    // slotId -> furnitureId
  currentPose: null,
  currentTab: 'girl',
};

function ensureRoomBackground() {
  if (!deco.room) {
    deco.room = buildRoomBackground();
    worldRoot.add(deco.room);
  }
}

function enterDecorate() {
  if (!state.ready) return;
  ensureRoomBackground();
  dom.view.classList.add('d3-has-drawer');
  openDrawer();
  // 相机退远一点看房间
  if (camera && controls) {
    controls.target.set(0, 0.9, 0);
    camera.position.set(0, 2.1, 5.2);
    state.userMoved = false;
    controls.update();
  }
}

/* ---- 右侧动作面板：收起 / 展开 ---- */
function openDrawer() {
  dom.view.classList.remove('d3-drawer-closed');
  if (dom.drawerToggle) {
    dom.drawerToggle.classList.add('on');
    dom.drawerToggle.setAttribute('aria-expanded', 'true');
  }
  resize();
}

function closeDrawer() {
  dom.view.classList.add('d3-drawer-closed');
  if (dom.drawerToggle) {
    dom.drawerToggle.classList.remove('on');
    dom.drawerToggle.setAttribute('aria-expanded', 'false');
  }
  resize();
}

function toggleDrawer() {
  if (!dom.view.classList.contains('d3-drawer-closed')) closeDrawer();
  else openDrawer();
}

function disposeFurniture(root) {
  root.traverse((o) => {
    if (!o.isMesh) return;
    o.geometry?.dispose?.();
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    for (const m of mats) {
      if (!m) continue;
      for (const k of ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'emissiveMap']) m[k]?.dispose?.();
      m.dispose?.();
    }
  });
}

/* ---- 面板渲染 ---- */
function renderDecoPanel(tab) {
  if (!['girl', 'pose', 'furnpose'].includes(tab)) return;
  deco.currentTab = tab;
  dom.drawerBody?.classList.toggle('is-girl-panel', tab === 'girl');
  if (dom.decoTabs) {
    dom.decoTabs.querySelectorAll('[role="tab"]').forEach((b) => {
      const on = b.dataset.tab === tab;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', String(on));
      b.tabIndex = on ? 0 : -1;
      b.toggleAttribute('focusgroupstart', on);
    });
  }
  const selectedTab = dom.decoTabs?.querySelector(`[data-tab="${tab}"]`);
  if (selectedTab && dom.drawerBody) dom.drawerBody.setAttribute('aria-labelledby', selectedTab.id);
  if (tab === 'girl') renderGirlPanel();
  else {
    const scope = tab === 'pose' ? 'anywhere' : 'furniture';
    renderPosePanel(scope);
    if (state.girl && !state.deco) {
      loadDecoData().then(() => {
        if (deco.currentTab === tab) renderDecoPanel(tab);
      }).catch((err) => {
        console.error('[dorm3d] deco data load failed', err);
        if (deco.currentTab === tab && dom.drawerBody) {
          dom.drawerBody.replaceChildren(Object.assign(document.createElement('div'), {
            className: 'd3-deco-hint', textContent: '装扮数据读取失败，请重新选择此标签重试。',
          }));
        }
      });
    }
  }
}

function handleDecoTabKeydown(event) {
  const tabs = [...(dom.decoTabs?.querySelectorAll('[role="tab"]') || [])];
  if (!tabs.length) return;
  const current = tabs.indexOf(document.activeElement);
  if (current < 0) return;
  let next = current;
  if (event.key === 'ArrowRight') next = (current + 1) % tabs.length;
  else if (event.key === 'ArrowLeft') next = (current - 1 + tabs.length) % tabs.length;
  else if (event.key === 'Home') next = 0;
  else if (event.key === 'End') next = tabs.length - 1;
  else return;
  event.preventDefault();
  tabs[next].focus();
}

/* ---- 角色面板：上半选角色 / 下半选换装 ---- */
function renderGirlPanel() {
  if (!dom.drawerBody) return;
  dom.drawerBody.replaceChildren();

  // 上半：角色网格
  const secGirl = document.createElement('div');
  secGirl.className = 'd3-drawer-sec';
  const lbl1 = document.createElement('h2');
  lbl1.className = 'd3-pose-group';
  lbl1.textContent = '角色';
  const girlGrid = document.createElement('div');
  girlGrid.className = 'd3-girl-grid';
  for (const g of state.manifest?.girls || []) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'd3-girl-card' + (g.id === state.girl?.id ? ' on' : '');
    btn.setAttribute('aria-pressed', String(g.id === state.girl?.id));
    const av = document.createElement('span');
    av.className = 'd3-girl-card-av';
    if (g.head) {
      const img = new Image();
      img.src = g.head;
      img.alt = '';
      img.loading = 'lazy';
      img.addEventListener('error', () => { img.remove(); av.textContent = g.zh.slice(0, 1); });
      av.appendChild(img);
    } else {
      av.textContent = g.zh.slice(0, 1);
    }
    const name = document.createElement('span');
    name.className = 'd3-girl-card-name';
    name.textContent = g.zh;
    btn.append(av, name);
    btn.addEventListener('click', () => {
      if (g.id !== state.girl?.id) selectGirl(g);
      else renderGirlPanel();
    });
    girlGrid.appendChild(btn);
  }
  secGirl.append(lbl1, girlGrid);

  // 下半：换装（未选角色时提示）
  const secOutfit = document.createElement('div');
  secOutfit.className = 'd3-drawer-sec';
  const lbl2 = document.createElement('h2');
  lbl2.className = 'd3-pose-group';
  lbl2.textContent = state.girl ? `换装 · ${state.girl.zh}` : '换装';
  secOutfit.appendChild(lbl2);
  if (!state.girl) {
    const hint = document.createElement('div');
    hint.className = 'd3-deco-hint';
    hint.textContent = '先在上方选择角色';
    secOutfit.appendChild(hint);
  } else {
    const outfitGrid = document.createElement('div');
    outfitGrid.className = 'd3-outfit-grid';
    for (const o of state.girl.outfits || []) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'd3-outfit-card' + (o.available ? '' : ' missing') + (o.id === state.outfit?.id ? ' on' : '');
      btn.setAttribute('aria-pressed', String(o.id === state.outfit?.id));
      btn.disabled = !o.available;
      btn.title = `${o.zh}${o.available ? '' : '（未下载）'}`;
      const thumb = document.createElement('span');
      thumb.className = 'd3-outfit-card-thumb';
      if (o.preview && o.image) {
        const img = new Image();
        img.src = o.image;
        img.alt = '';
        img.loading = 'lazy';
        img.addEventListener('error', () => { img.remove(); thumb.textContent = '3D'; });
        thumb.appendChild(img);
      } else {
        thumb.textContent = '3D';
      }
      const name = document.createElement('span');
      name.className = 'd3-outfit-card-name';
      name.textContent = o.zh;
      btn.append(thumb, name);
      btn.addEventListener('click', () => selectOutfit(o));
      outfitGrid.appendChild(btn);
    }
    secOutfit.appendChild(outfitGrid);
  }

  dom.drawerBody.append(secGirl, secOutfit);
}

/* 动作面板：自由姿势（任意地点站立/鞠躬等） */
function renderPosePanel(scope) {
  const girl = state.girl;
  if (!girl) {
    dom.drawerBody.replaceChildren(Object.assign(document.createElement('div'), {
      className: 'd3-deco-hint', textContent: '先在「角色」面板选择角色',
    }));
    return;
  }
  const decoGirl = getGirlDeco(girl) || {};
  const poses = decoGirl.poses || {};
  if (!decoGirl.furniture && !poses.anywhere && !poses.furniture) {
    // 装扮数据尚未加载
    dom.drawerBody.replaceChildren(Object.assign(document.createElement('div'), {
      className: 'd3-empty', textContent: '读取装扮数据中…',
    }));
    return;
  }
  const frag = document.createDocumentFragment();
  const grid = document.createElement('div');
  grid.className = 'd3-pose-grid';

  const addPose = (pose, kind) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'd3-pose' + (pose.available ? '' : ' missing');
    btn.setAttribute('aria-pressed', String(Number(state.current?.pose?.id) === Number(pose.id)));
    const matchingModel = state.current && String(state.current.id) === String(state.outfit?.id);
    btn.disabled = !pose.available || !matchingModel;
    btn.dataset.pose = pose.id;
    btn.dataset.kind = kind || '';
    btn.title = pose.name + (pose.available ? '' : '（未下载）') +
      (matchingModel ? '' : '（角色模型载入后可用）');
    const thumb = document.createElement('span');
    thumb.className = 'd3-pose-thumb';
    if (pose.icon) {
      const img = new Image();
      img.src = pose.icon;
      img.alt = '';
      img.loading = 'lazy';
      img.addEventListener('error', () => { img.remove(); thumb.textContent = '✦'; });
      thumb.appendChild(img);
    } else {
      thumb.textContent = '✦';
    }
    const name = document.createElement('span');
    name.className = 'd3-pose-name';
    name.textContent = pose.name;
    btn.append(thumb, name);
    btn.addEventListener('click', () => selectPose(pose));
    grid.appendChild(btn);
  };

  if (scope === 'anywhere') {
    const anywhere = poses.anywhere || [];
    if (anywhere.length) {
      const g1 = document.createElement('div');
      g1.className = 'd3-pose-group';
      g1.textContent = '自由姿势';
      grid.appendChild(g1);
      anywhere.forEach((p) => addPose(p));
    }
  } else {
    // 家具姿势：按家具分组，点动作后「家具 + 角色」一起放置
    const furnGroups = poses.furniture || [];
    const furnList = decoGirl.furniture || [];
    if (!furnGroups.length) {
      const empty = document.createElement('div');
      empty.className = 'd3-empty';
      empty.textContent = '该角色暂无家具姿势数据';
      frag.appendChild(empty);
      dom.drawerBody.replaceChildren(frag);
      return;
    }
    for (const grp of furnGroups) {
      const furn = furnList.find((f) => String(f.id) === String(grp.furniture));
      const g = document.createElement('div');
      g.className = 'd3-pose-group';
      g.textContent = `${furn?.name || grp.furniture}`;
      grid.appendChild(g);
      grp.poses.forEach((p) => addPose(p, String(grp.furniture)));
    }
  }

  frag.appendChild(grid);
  const hint = document.createElement('div');
  hint.className = 'd3-deco-hint';
  hint.textContent = scope === 'anywhere'
    ? '点动作播放 · 角色站在房间里'
    : '点动作后家具与角色一起放置，角色自动摆到家具上';
  frag.appendChild(hint);
  dom.drawerBody.replaceChildren(frag);
}

/* ---- 家具摆放 ---- */
function furnitureAnchor(furnId) {
  // 固定摆放点：给每件家具一个稳定的房间坐标（同槽位家具共用位置）
  const anchors = {
    1: [-1.6, 0, -1.2], 4: [-2.2, 0, 1.4], 3: [1.6, 0, -1.4],
    2: [-1.2, 0, -2.4], 5: [-2.6, 0, 0.2], 6: [-1.0, 0, -0.6],
  };
  const a = anchors[furnId] || [0, 0, -1.5];
  return new THREE.Vector3(...a);
}

async function toggleFurniture(furn) {
  if (!furn.available) {
    showError('家具未下载', `「${furn.name}」尚未下载。请运行同步脚本补全 3D 数据后重试。`);
    return;
  }
  const existing = deco.furniture.get(furn.id);
  if (existing) {
    worldRoot.remove(existing.root);
    disposeFurniture(existing.root);
    deco.furniture.delete(furn.id);
    // 如果角色正坐在这件家具上，复位
    if (state.current?.pose && state.current.pose.furniture === furn.id) stopPose(state.current);
    markFurnitureButtons();
    return;
  }
  try {
    const loaded = await loadFurniture(furn);
    const root = new THREE.Group();
    root.name = `d3-furn-${furn.id}`;
    const anchor = furnitureAnchor(furn.id);
    root.position.copy(anchor);
    root.add(loaded.scene);
    worldRoot.add(root);
    deco.furniture.set(furn.id, { root, data: furn, width: loaded.width, depth: loaded.depth });
    markFurnitureButtons();
  } catch (err) {
    console.error('[dorm3d] furniture load failed', err);
    showError('家具载入失败', `「${furn.name}」未能载入：${err?.message || err}`);
  }
}

function markFurnitureButtons() {
  if (!dom.drawerBody) return;
  dom.drawerBody.querySelectorAll('.d3-furn').forEach((el) => {
    const on = deco.furniture.has(Number(el.dataset.furn));
    el.classList.toggle('on', on);
  });
}

/* ---- 姿势 + 交互状态机 ---- */
async function selectPose(pose) {
  if (!pose.available || !state.current) return;
  const entry = state.current;
  try {
    const asset = await loadPoseAsset(pose, state.abort?.signal);
    if (!asset.clips.length) return;

    // 家具姿势：清掉之前摆的家具，把「当前这件家具 + 角色」一起放置
    if (asset.place && asset.place.furniture != null) {
      const furn = (getGirlDeco(state.girl)?.furniture || []).find((f) => String(f.id) === String(asset.place.furniture));
      if (!furn?.available) {
        showError('家具未下载', `「${furn?.name || asset.place.furniture}」尚未下载，无法展示该家具姿势。`);
        return;
      }
      // 移除所有已摆家具，只保留当前姿势的家具
      for (const [fid, f] of deco.furniture) {
        if (Number(fid) === Number(furn.id)) continue;
        worldRoot.remove(f.root);
        disposeFurniture(f.root);
        deco.furniture.delete(fid);
      }
      if (!deco.furniture.has(furn.id)) {
        await toggleFurniture(furn);
      }
      placeEntryOnFurniture(entry, asset.place);
    } else {
      // 自由姿势：清掉所有家具
      clearFurniture();
      placeEntryOnFloor(entry);
    }

    await playPoseStateMachine(entry, pose, asset);
    markPoseButtons(pose.id);
    frameCharacter();
  } catch (err) {
    console.error('[dorm3d] pose failed', err);
    showError('姿势载入失败', `「${pose.name}」未能播放：${err?.message || err}`);
  }
}

function clearFurniture() {
  for (const [fid, f] of deco.furniture) {
    worldRoot.remove(f.root);
    disposeFurniture(f.root);
    deco.furniture.delete(fid);
  }
}

function placeEntryOnFurniture(entry, place) {
  // 角色相对家具的定位：家具的世界位置 × place.matrix
  const furnId = Number(place.furniture);
  const furn = deco.furniture.get(furnId);
  const furnPos = furn ? furn.root.position : new THREE.Vector3(0, 0, 0);
  const m = placeMatrix(place);
  if (m) {
    // 家具锚点先平移，再应用 place.matrix（角色局部坐标）
    const t = new THREE.Vector3().setFromMatrixPosition(m);
    entry.root.position.set(furnPos.x + t.x, t.y, furnPos.z + t.z);
    const q = new THREE.Quaternion().setFromRotationMatrix(m);
    entry.root.quaternion.copy(q);
    entry.root.scale.set(1, 1, 1);
  } else {
    entry.root.position.copy(furnPos);
  }
}

function placeEntryOnFloor(entry) {
  entry.root.position.set(0, 0, 0);
  entry.root.quaternion.identity();
}

async function playPoseStateMachine(entry, pose, asset) {
  const clips = asset.clips;
  const states = asset.states;
  if (!clips.length) return;

  // 清理旧的姿势动作
  if (entry.poseAction) {
    entry.poseAction.stop();
    entry.poseAction = null;
  }
  entry.pose = pose;

  const clipByName = (name) => clips.find((c) => c.name === name) || clips[0];

  // 没有状态机：单 clip 循环
  if (!states || !Object.keys(states).length) {
    const action = entry.mixer.clipAction(clipByName(clips[0].name));
    action.setLoop(THREE.LoopRepeat, Infinity);
    action.reset().fadeIn(0.3).play();
    entry.poseAction = action;
    return;
  }

  // 有状态机：start 状态 → (可能一次性) → next 循环状态
  const startName = asset.start || Object.keys(states)[0];
  const startState = states[startName] || states[Object.keys(states)[0]];
  if (!startState) {
    // 兜底：单 clip 循环
    const action = entry.mixer.clipAction(clipByName(clips[0].name));
    action.setLoop(THREE.LoopRepeat, Infinity);
    action.reset().fadeIn(0.3).play();
    entry.poseAction = action;
    return;
  }

  const playState = (stateName, state) => {
    // glTF 动画名 = 状态键名（如 "zuo_hudong_jiao" / "Sit"），
    // states[key].clip 是引擎内部剪辑名（如 "zuo_idle_1_loop"），对不上号，
    // 所以按状态键名找动画，找不到再按 clip 字段兜底。
    const clip = clips.find((c) => c.name === stateName) || clipByName(state.clip);
    const action = entry.mixer.clipAction(clip);
    action.setLoop(state.loop ? THREE.LoopRepeat : THREE.LoopOnce);
    action.clampWhenFinished = !state.loop;
    action.timeScale = Number.isFinite(state.speed) ? state.speed : 1;
    action.reset();
    if (entry.poseAction && entry.poseAction !== action) {
      entry.poseAction.crossFadeTo(action, 0.3, false);
    } else {
      action.fadeIn(0.3);
    }
    action.play();
    entry.poseAction = action;

    // 有 next 且非循环：在 exitTime*length 时刻交叉淡入下一个状态
    // （对应官方查看器的状态机：不是等播完，而是到退出时间点就切）
    if (!state.loop && state.next && state.next.state) {
      const nextName = state.next.state;
      const nextState = states[nextName];
      if (nextState) {
        const exitTime = state.next.exitTime != null ? state.next.exitTime : 1;
        const switchAt = exitTime * (state.length || clip.duration || 0);
        const dur = Number.isFinite(state.next.duration) ? state.next.duration : 0.25;
        let switched = false;
        const check = () => {
          if (switched) return;
          if (entry.poseAction !== action) return; // 已被替换
          if (action.time >= switchAt || !action.isRunning()) {
            switched = true;
            playState(nextName, nextState);
          } else {
            requestAnimationFrame(check);
          }
        };
        requestAnimationFrame(check);
      }
    }
  };

  playState(startName, startState);
}

function markPoseButtons(poseId) {
  if (!dom.drawerBody) return;
  dom.drawerBody.querySelectorAll('.d3-pose').forEach((el) => {
    const on = Number(el.dataset.pose) === poseId;
    el.classList.toggle('on', on);
    el.setAttribute('aria-pressed', String(on));
  });
}

function selectGirl(girl) {
  if (!girl || (state.girl && String(state.girl.id) === String(girl.id))) return;
  state.girl = girl;
  const remembered = state.lastOutfit.get(girl.id);
  const outfit =
    girl.outfits?.find((o) => String(o.id) === String(remembered) && o.available) ||
    girl.outfits?.find((o) => o.available) ||
    girl.outfits?.[0];
  if (!outfit) {
    setLoading(false);
    showError('没有可用换装', `${girl.zh} 暂无 3D 换装数据。`);
    if (deco.currentTab === 'girl') renderGirlPanel();
    return;
  }
  if (state.current) {
    stopPose(state.current);
    state.current.pose = null;
  }
  // 换角色：清掉旧家具与姿势，回到房间地面
  clearFurniture();
  selectOutfit(outfit);
}

function selectOutfit(outfit) {
  if (!outfit) return;
  state.outfit = outfit;
  if (state.girl) state.lastOutfit.set(state.girl.id, outfit.id);
  if (deco.currentTab === 'girl') renderGirlPanel();
  loadOutfit(outfit);
}

/* ============================================================
   载入 / 缓存
   ============================================================ */
async function loadOutfit(outfit) {
  const seq = ++state.seq;
  if (state.abort) {
    state.abort.abort();
    state.abort = null;
  }
  hideError();
  const girl = state.girl;

  if (!outfit.available) {
    detachCurrent();
    setLoading(false);
    showError(
      '模型尚未下载',
      `本地缺少「${outfit.zh}」（${outfit.id}.glb）。请在仓库根目录运行同步脚本补全 3D 数据，然后点击重试：`,
      'python azur_lane/scripts/fetch_dorm3d.py'
    );
    return;
  }

  const cached = state.cache.get(outfit.id);
  if (cached) {
    // 刷新 LRU 顺序
    state.cache.delete(outfit.id);
    state.cache.set(outfit.id, cached);
    attachEntry(cached, false);
    setLoading(false);
    return;
  }

  setLoading(true, `载入 ${girl?.zh || ''} · ${outfit.zh}…`, 0);
  const ctrl = new AbortController();
  state.abort = ctrl;
  try {
    const raw = await fetchGlb(outfit.model, ctrl.signal, (frac) => {
      if (seq !== state.seq) return;
      setLoading(true, `载入 ${girl?.zh || ''} · ${outfit.zh}… ${Math.round(frac * 100)}%`, frac);
    });
    if (seq !== state.seq) return;

    setLoading(true, `解析模型 · ${outfit.zh}…`, null);
    const gltf = await parseGlb(raw);
    if (seq !== state.seq) return;
    await applyToon(gltf);
    if (seq !== state.seq) return;

    const entry = buildEntry(gltf, outfit);
    addCache(outfit.id, entry);
    if (seq !== state.seq) return;
    attachEntry(entry, true);
    setLoading(false);
  } catch (err) {
    if (seq !== state.seq || err?.name === 'AbortError') return;
    console.error('[dorm3d] load failed:', err);
    detachCurrent();
    setLoading(false);
    showError(
      '模型载入失败',
      `「${outfit.zh}」（${outfit.id}.glb）未能载入：${err?.message || err}`
    );
  } finally {
    if (state.abort === ctrl) state.abort = null;
  }
}

function addCache(id, entry) {
  state.cache.set(id, entry);
  while (state.cache.size > CACHE_MAX) {
    const oldestId = state.cache.keys().next().value;
    if (oldestId === id) break;
    const old = state.cache.get(oldestId);
    state.cache.delete(oldestId);
    if (old === state.current) {
      if (old.root.parent) old.root.parent.remove(old.root);
      state.current = null;
    }
    if (old.root.parent) old.root.parent.remove(old.root);
    disposeEntry(old);
  }
}

function detachCurrent() {
  if (state.current?.root?.parent) state.current.root.parent.remove(state.current.root);
  state.current = null;
}

function attachEntry(entry, fresh) {
  const prevPose = state.current?.pose ?? null;
  if (entry.poseAction) {
    entry.poseAction.stop();
    entry.poseAction = null;
  }
  entry.pose = null;
  detachCurrent();
  state.current = entry;
  worldRoot.add(entry.root);
  entry.reveal = fresh ? 0 : 1;
  entry.root.scale.setScalar(fresh ? 0.955 : 1);

  if (entry.mixer) {
    entry.mixer.setTime(0);
    if (entry.action) {
      entry.action.enabled = state.blink;
      entry.action.play();
    }
  }
  if (entry.scene && !state.blink) zeroMorphs(entry.scene);

  // 换装时保留当前姿势/家具联动；没有姿势则回到房间地面。
  if (prevPose) {
    entry.pose = prevPose;
    replayPose(entry, prevPose);
  } else {
    placeEntryOnFloor(entry);
  }
  if (deco.currentTab !== 'girl') renderDecoPanel(deco.currentTab);
  frameCharacter();
}

/** 换装后恢复姿势：重新加载 pose 动画（动画按骨骼名重定向，通用） */
async function replayPose(entry, pose) {
  if (!pose) return;
  try {
    const asset = await loadPoseAsset(pose, state.abort?.signal);
    if (!asset.clips.length) return;
    if (asset.place && asset.place.furniture != null) {
      const furn = (getGirlDeco(state.girl)?.furniture || []).find((f) => String(f.id) === String(asset.place.furniture));
      if (furn?.available && !deco.furniture.has(furn.id)) await toggleFurniture(furn);
      placeEntryOnFurniture(entry, asset.place);
    } else {
      clearFurniture();
      placeEntryOnFloor(entry);
    }
    await playPoseStateMachine(entry, pose, asset);
    markPoseButtons(pose.id);
    frameCharacter();
  } catch (err) {
    console.error('[dorm3d] replay pose failed', err);
  }
}

function zeroMorphs(root) {
  root.traverse((o) => {
    if (o.morphTargetInfluences) o.morphTargetInfluences.fill(0);
  });
}

function applyBlink(entry) {
  if (!entry || !entry.action) return;
  entry.action.enabled = state.blink;
  if (state.blink) {
    entry.action.play();
  } else if (entry.scene) {
    zeroMorphs(entry.scene);
  }
}

function disposeEntry(entry) {
  try {
    entry.mixer?.stopAllAction();
    entry.mixer?.uncacheRoot(entry.scene);
  } catch (err) {
    /* ignore */
  }
  entry.root.traverse((obj) => {
    if (!obj.isMesh) return;
    obj.geometry?.dispose?.();
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    for (const m of mats) {
      if (!m) continue;
      for (const key of ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'emissiveMap', 'alphaMap']) {
        m[key]?.dispose?.();
      }
      if (m.uniforms) {
        for (const u of Object.values(m.uniforms)) {
          if (u?.value?.isTexture) u.value.dispose();
        }
      }
      m.dispose?.();
    }
  });
}

async function fetchGlb(url, signal, onProgress) {
  const res = await fetch(url, { signal });
  if (!res.ok) throw new Error(`HTTP ${res.status} ${res.statusText || ''}`.trim());
  const type = res.headers.get('content-type') || '';
  if (type.includes('text/html')) throw new Error('未找到模型文件（服务器返回了 HTML 页面）');
  const total = Number(res.headers.get('content-length')) || 0;

  if (!res.body || !total) {
    const ab = await res.arrayBuffer();
    onProgress?.(1);
    return ab;
  }

  const reader = res.body.getReader();
  const chunks = [];
  let received = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value?.byteLength) {
      chunks.push(value);
      received += value.byteLength;
      onProgress?.(Math.min(received / total, 0.995));
    }
  }
  onProgress?.(1);
  const out = new Uint8Array(received);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.byteLength;
  }
  return out.buffer;
}

function parseGlb(raw) {
  const patched = patchGlb(raw);
  return new Promise((resolve, reject) => {
    try {
      gltfLoader.parse(
        patched,
        '',
        resolve,
        (err) => reject(err instanceof Error ? err : new Error(String(err?.message || err || 'GLTF 解析失败')))
      );
    } catch (err) {
      reject(err);
    }
  });
}

/* ============================================================
   GLB 预处理：把 extras 里的 BLHX 材质信息补写成标准 glTF 材质
   ============================================================ */
function patchGlb(buffer) {
  const dv = new DataView(buffer);
  if (buffer.byteLength < 20 || dv.getUint32(0, true) !== GLB_MAGIC) {
    throw new Error('不是有效的 GLB 文件');
  }
  const jsonLen = dv.getUint32(12, true);
  const jsonType = dv.getUint32(16, true);
  if (jsonType !== CHUNK_JSON || 20 + jsonLen > buffer.byteLength) {
    throw new Error('GLB 头部缺少 JSON 块');
  }
  const jsonText = new TextDecoder('utf-8').decode(new Uint8Array(buffer, 20, jsonLen));
  const gltf = JSON.parse(jsonText);
  patchGltfJson(gltf);

  const newJson = new TextEncoder().encode(JSON.stringify(gltf));
  const padded = (newJson.length + 3) & ~3;
  const restStart = 20 + jsonLen;
  const restLen = buffer.byteLength - restStart;

  const out = new ArrayBuffer(12 + 8 + padded + restLen);
  const odv = new DataView(out);
  odv.setUint32(0, GLB_MAGIC, true);
  odv.setUint32(4, 2, true);
  odv.setUint32(8, out.byteLength, true);
  odv.setUint32(12, padded, true);
  odv.setUint32(16, CHUNK_JSON, true);
  const outBytes = new Uint8Array(out);
  outBytes.set(newJson, 20);
  outBytes.fill(0x20, 20 + newJson.length, 20 + padded); // JSON 块用空格补齐 4 字节
  outBytes.set(new Uint8Array(buffer, restStart, restLen), 20 + padded);
  return out;
}

function patchGltfJson(gltf) {
  // 这些 GLB 的 COLOR_0 存的是原 Unity 着色器的辅助数据（例如脸部为 (0.816,0,0,0)，
  // 身体为 0.502 灰），并不是真正的顶点色；保留会被 three.js 乘进贴图导致脸变红、全身变暗。
  for (const mesh of gltf.meshes || []) {
    for (const prim of mesh.primitives || []) {
      if (prim.attributes) delete prim.attributes.COLOR_0;
    }
  }

  let usesUnlit = false;
  for (const m of gltf.materials || []) {
    const ex = m.extras || {};
    const p = ex.p || {};
    const c = ex.c || {};
    const t = ex.t || {};
    const shader = String(ex.shader || '');

    const rawColor = Array.isArray(c._BaseColor) ? c._BaseColor : null;
    const color = [0, 1, 2, 3].map((i) => {
      const v = rawColor ? Number(rawColor[i]) : NaN;
      return Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 1;
    });

    const pbr = {
      baseColorFactor: color,
      metallicFactor: 0,
      roughnessFactor: 0.9,
    };
    const baseTex = t._BaseMap;
    if (Number.isInteger(baseTex) && baseTex >= 0 && (gltf.textures || [])[baseTex]) {
      pbr.baseColorTexture = { index: baseTex, texCoord: 0 };
    }
    m.pbrMetallicRoughness = pbr;
    delete m.normalTexture;
    delete m.occlusionTexture;
    delete m.emissiveTexture;
    delete m.emissiveFactor;

    const queue = Number.isFinite(ex.queue) ? ex.queue : 2000;
    const alphaClip = p._EnableAlphaClip === 1 || p._EnableAlphaClip === true;
    const blend =
      !alphaClip &&
      (queue >= 2450 || (p._SrcBlend ?? 1) !== 1 || (p._DstBlend ?? 0) !== 0);

    if (alphaClip) {
      m.alphaMode = 'MASK';
      m.alphaCutoff = Number.isFinite(p._Cutoff) ? p._Cutoff : 0.5;
    } else if (blend) {
      m.alphaMode = 'BLEND';
      delete m.alphaCutoff;
    } else {
      m.alphaMode = 'OPAQUE';
      delete m.alphaCutoff;
    }
    // Unity CullMode: 0 = Off, 1 = Front, 2 = Back
    m.doubleSided = p._CullMode === 0 || p._CullMode === '0';

    // 眼睛 / 眉毛 / 腮红 / 高光等本来依赖自定义 toon 管线的材质按 unlit 处理
    const unlit = /unlit|toon_lit_eye|eye_highlight/i.test(shader) || blend;
    if (unlit) {
      m.extensions = Object.assign({}, m.extensions, { KHR_materials_unlit: {} });
      usesUnlit = true;
    }
  }
  if (usesUnlit) {
    gltf.extensionsUsed = Array.from(new Set([...(gltf.extensionsUsed || []), 'KHR_materials_unlit']));
  }
}

/* ============================================================
   three.js 场景
   ============================================================ */
function initThree() {
  if (renderer) return;
  renderer = new THREE.WebGLRenderer({
    canvas: dom.canvas,
    antialias: true,
    alpha: true,
    powerPreference: 'high-performance',
  });
  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.NoToneMapping;
  maxAniso = Math.min(8, renderer.capabilities.getMaxAnisotropy());

  scene = new THREE.Scene();
  worldRoot = new THREE.Group();
  worldRoot.name = 'd3-world-root';
  scene.add(worldRoot);
  camera = new THREE.PerspectiveCamera(FOV, 1, 0.05, 60);
  camera.position.set(0, 0.9, 3.4);

  controls = new OrbitControls(camera, dom.canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.rotateSpeed = 0.72;
  controls.zoomSpeed = 0.85;
  controls.panSpeed = 0.7;
  controls.screenSpacePanning = true;
  controls.minPolarAngle = Math.PI * 0.02;
  controls.maxPolarAngle = Math.PI * 0.72;
  controls.autoRotateSpeed = 1.7;
  controls.mouseButtons.LEFT = THREE.MOUSE.ROTATE;
  controls.mouseButtons.MIDDLE = THREE.MOUSE.DOLLY;
  controls.mouseButtons.RIGHT = THREE.MOUSE.PAN;
  controls.target.set(0, 0.86, 0);
  controls.addEventListener('start', () => {
    state.userMoved = true;
  });
  controls.update();

  // 柔和的半球环境光 + 主光 / 补光 / 轮廓光
  scene.add(new THREE.HemisphereLight(0xdce9ff, 0x2f4268, 2.1));
  const key = new THREE.DirectionalLight(0xfff2e0, 2.3);
  key.position.set(-1.5, 2.6, 2.6);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0x9ec6ff, 0.9);
  fill.position.set(2.2, 1.2, 1.9);
  scene.add(fill);
  const rim = new THREE.DirectionalLight(0xc9e4ff, 1.8);
  rim.position.set(0.8, 2.2, -2.6);
  scene.add(rim);

  gltfLoader = new GLTFLoader();
}

function buildEntry(gltf, outfit) {
  const root = new THREE.Group();
  root.name = `dorm3d-${outfit.id}`;
  const pivot = new THREE.Group();
  root.add(pivot);
  pivot.add(gltf.scene);

  gltf.scene.traverse((obj) => {
    if (!obj.isMesh) return;
    obj.frustumCulled = false; // 骨骼/表情动画姿态可能超出绑定姿态包围盒
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    for (const m of mats) {
      if (!m) continue;
      if (m.map) m.map.anisotropy = maxAniso;
      if (m.isMeshStandardMaterial) {
        m.metalness = 0;
        m.roughness = Math.min(1, Math.max(0.55, m.roughness ?? 0.88));
      }
      if (m.isMeshBasicMaterial) m.toneMapped = false;
    }
  });

  // 精确包围盒（蒙皮后的实际姿态）：脚底对齐 y=0，水平居中。
  // 必须先手动更新世界矩阵和骨骼矩阵——此时模型还没加入场景渲染，
  // skeleton.boneMatrices 尚未初始化，直接算会得到错误范围（如 202202 镜头贴到腿上）。
  gltf.scene.updateMatrixWorld(true);
  gltf.scene.traverse((obj) => {
    if (obj.isSkinnedMesh && obj.skeleton) obj.skeleton.update();
  });
  let box = new THREE.Box3().setFromObject(gltf.scene, true);
  if (box.isEmpty() || !Number.isFinite(box.min.y) || !Number.isFinite(box.max.y)) {
    box = new THREE.Box3(new THREE.Vector3(-0.4, 0, -0.4), new THREE.Vector3(0.4, 1.6, 0.4));
  }
  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  pivot.position.set(-center.x, -box.min.y, -center.z);
  root.updateMatrixWorld(true);

  let mixer = null;
  let action = null;
  const clips = gltf.animations || [];
  const clip = clips.find((c) => /face|blink/i.test(c.name)) || clips[0];
  if (clip) {
    mixer = new THREE.AnimationMixer(gltf.scene);
    action = mixer.clipAction(clip);
    action.setLoop(THREE.LoopRepeat, Infinity);
    action.play();
    mixer.setTime(0);
  }

  return {
    id: outfit.id,
    root,
    pivot,
    scene: gltf.scene,
    mixer,
    action,
    poseAction: null,
    pose: null,
    height: Math.max(size.y, 0.4),
    width: Math.max(size.x, 0.3),
    depth: Math.max(size.z, 0.3),
    reveal: 1,
  };
}

function fitCamera(entry) {
  if (!camera || !controls || !entry) return;
  const h = entry.height;
  const w = entry.width;
  const vfov = THREE.MathUtils.degToRad(camera.fov);
  const aspect = Math.max(camera.aspect || 1, 0.08);
  const targetY = h * 0.52;
  const halfH = h * 0.55 + 0.06;
  const halfW = w * 0.58 + 0.06;
  const tan = Math.tan(vfov / 2);
  const dist = Math.max(halfH / tan, halfW / (tan * aspect)) * 1.03;

  controls.target.set(0, targetY, 0);
  camera.position.set(0, targetY + h * 0.035, dist);
  camera.near = Math.max(0.02, dist * 0.02);
  camera.far = Math.max(20, dist * 24);
  camera.updateProjectionMatrix();
  controls.minDistance = dist * 0.3;
  controls.maxDistance = dist * 3.4;
  controls.update();
}

/** 把「角色 + 当前家具」整体框进画面（家具可能在房间任意角落） */
function frameCharacter() {
  if (!camera || !controls || !state.current) return;
  const entry = state.current;

  // 计算「角色 + 联动家具」的整体包围盒（蒙皮后的实际姿态）
  entry.root.updateMatrixWorld(true);
  entry.scene?.traverse((o) => {
    if (o.isSkinnedMesh && o.skeleton) o.skeleton.update();
  });
  const box = new THREE.Box3().setFromObject(entry.root, true);
  if (entry.pose) {
    for (const f of deco.furniture.values()) {
      box.union(new THREE.Box3().setFromObject(f.root));
    }
  }
  if (box.isEmpty() || !Number.isFinite(box.min.y)) {
    fitCamera(entry);
    return;
  }

  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  const h = Math.max(size.y, 0.4);
  const w = Math.max(size.x, 0.4);
  const vfov = THREE.MathUtils.degToRad(camera.fov);
  const aspect = Math.max(camera.aspect || 1, 0.4);
  const tan = Math.tan(vfov / 2);

  // 舞台右侧被抽屉盖住一部分：把取景中心沿屏幕 X 左移半个遮挡量，
  // 让角色落在可见区域（舞台减去抽屉）的中央而不是整个舞台的中央。
  const drawerOpen = dom.view.classList.contains('d3-has-drawer') &&
    !dom.view.classList.contains('d3-drawer-closed') && dom.drawer;
  const drawerW = drawerOpen
    ? Math.min(dom.drawer.getBoundingClientRect().width || 0, dom.stage.clientWidth * 0.92)
    : 0;
  const drawerRatio = drawerW > 0 ? Math.min(drawerW / dom.stage.clientWidth, 0.92) : 0;
  const visibleAspect = Math.max(aspect * (1 - drawerRatio), 0.12);
  const framedDist = Math.max(
    (h * 0.58 + 0.08) / tan,
    (w * 0.62 + 0.08) / (tan * visibleAspect)
  ) * 1.05;
  const halfViewWidth = Math.tan(vfov / 2) * framedDist * aspect;
  controls.target.copy(center);
  // 抽屉盖住右侧后，可见区中心向左偏；相机目标需要向右移相同投影距离。
  controls.target.x += drawerRatio * halfViewWidth;
  camera.position.set(controls.target.x, center.y + h * 0.05, center.z + framedDist);
  camera.near = Math.max(0.02, framedDist * 0.02);
  camera.far = Math.max(20, framedDist * 24);
  camera.updateProjectionMatrix();
  controls.minDistance = framedDist * 0.3;
  controls.maxDistance = framedDist * 3.4;
  state.userMoved = false;
  controls.update();
}

function resetView() {
  if (worldRoot) worldRoot.position.set(0, 0, 0);
  if (!state.current) return;
  state.userMoved = false;
  frameCharacter();
}

function toggleAutoRotate() {
  state.autoRotate = !state.autoRotate;
  if (controls) controls.autoRotate = state.autoRotate;
  dom.autoRotate.classList.toggle('on', state.autoRotate);
  dom.autoRotate.setAttribute('aria-pressed', String(state.autoRotate));
  if (state.autoRotate) state.userMoved = true;
}

function toggleBlink() {
  state.blink = !state.blink;
  dom.blink.classList.toggle('on', state.blink);
  dom.blink.setAttribute('aria-pressed', String(state.blink));
  applyBlink(state.current);
}

function setSceneMoveMode(on) {
  state.sceneMoveMode = Boolean(on);
  dom.view.classList.toggle('d3-scene-move-mode', state.sceneMoveMode);
  for (const [btn, active] of [[dom.modeRotate, !state.sceneMoveMode], [dom.sceneMove, state.sceneMoveMode]]) {
    if (!btn) continue;
    btn.classList.toggle('on', active);
    btn.setAttribute('aria-pressed', String(active));
  }
  if (dom.sceneMoveTools) dom.sceneMoveTools.hidden = !state.sceneMoveMode;
  if (dom.hintLeftAction) dom.hintLeftAction.textContent = state.sceneMoveMode ? '移动场景' : '旋转视角';
  if (dom.sceneMoveLive) dom.sceneMoveLive.textContent = state.sceneMoveMode ? '已切换为移动场景模式' : '已切换为旋转视角模式';
  if (controls) controls.enableRotate = !state.sceneMoveMode;
}

function beginSceneMove(event) {
  if (event.button !== 0 || !worldRoot) return;
  const handle = event.currentTarget;
  sceneDrag = {
    pointerId: event.pointerId,
    handle,
    x: event.clientX,
    y: event.clientY,
    originX: worldRoot.position.x,
    originZ: worldRoot.position.z,
    moved: false,
  };
  try {
    handle.setPointerCapture(event.pointerId);
  } catch {
    sceneDrag = null;
    return;
  }
  event.preventDefault();
}

function moveSceneByPointer(event) {
  if (!sceneDrag || event.pointerId !== sceneDrag.pointerId || !camera || !worldRoot) return;
  const handle = sceneDrag.handle;
  const rect = dom.stage.getBoundingClientRect();
  const height = Math.max(1, rect.height);
  const dist = camera.position.distanceTo(controls.target);
  const worldPerPixel = (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2) * dist) / height;
  const dx = event.clientX - sceneDrag.x;
  const dy = event.clientY - sceneDrag.y;
  sceneDrag.moved ||= Math.abs(dx) + Math.abs(dy) > 3;
  if (!sceneDrag.moved) return;

  const right = new THREE.Vector3(1, 0, 0).applyQuaternion(camera.quaternion);
  right.y = 0;
  if (right.lengthSq() > 0) right.normalize();
  const up = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
  up.y = 0;
  if (up.lengthSq() > 0) up.normalize();
  worldRoot.position.x = sceneDrag.originX + (right.x * dx - up.x * dy) * worldPerPixel;
  worldRoot.position.z = sceneDrag.originZ + (right.z * dx - up.z * dy) * worldPerPixel;
  handle.classList.add('dragging');
  state.userMoved = true;
  event.preventDefault();
}

function endSceneMove(event) {
  if (!sceneDrag || (event.pointerId != null && event.pointerId !== sceneDrag.pointerId)) return;
  const wasMoved = sceneDrag.moved;
  const { handle, pointerId } = sceneDrag;
  sceneDrag = null;
  if (wasMoved && dom.sceneMoveLive) dom.sceneMoveLive.textContent = '场景中心已移动';
  handle.classList.remove('dragging');
  if (event.type === 'pointerup' && handle.hasPointerCapture(pointerId)) {
    handle.releasePointerCapture(pointerId);
  }
}

function moveSceneByKeyboard(event) {
  const step = event.shiftKey ? 0.35 : 0.12;
  if (!worldRoot) return;
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    setSceneMoveMode(false);
    dom.modeRotate?.focus({ preventScroll: true });
    return;
  }
  const moves = {
    ArrowLeft: [-step, 0], ArrowRight: [step, 0],
    ArrowUp: [0, -step], ArrowDown: [0, step],
  };
  const delta = moves[event.key];
  if (!delta) return;
  event.preventDefault();
  nudgeScene(delta[0] / step, delta[1] / step, step);
}

function nudgeScene(dx, dz, step = 0.12) {
  if (!worldRoot || !camera) return;
  const right = new THREE.Vector3(1, 0, 0).applyQuaternion(camera.quaternion);
  right.y = 0;
  if (right.lengthSq()) right.normalize();
  const up = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
  up.y = 0;
  if (up.lengthSq()) up.normalize();
  worldRoot.position.x += (right.x * dx - up.x * dz) * step;
  worldRoot.position.z += (right.z * dx - up.z * dz) * step;
  state.userMoved = true;
  if (dom.sceneMoveLive) dom.sceneMoveLive.textContent = `场景中心已${dx < 0 ? '向左' : dx > 0 ? '向右' : dz < 0 ? '向前' : '向后'}移动`;
}

function resize() {
  if (!renderer || !camera || !dom.stage) return;
  const w = dom.stage.clientWidth;
  const h = dom.stage.clientHeight;
  if (w < 4 || h < 4) return;
  const pr = Math.min(window.devicePixelRatio || 1, 2);
  renderer.setPixelRatio(pr);
  renderer.setSize(w, h, false);
  setToonResolution(w * pr, h * pr);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  if (state.current && !state.userMoved) {
    frameCharacter();
  }
}

function startLoop() {
  if (rafId || !state.active || !renderer) return;
  lastT = 0;
  rafId = requestAnimationFrame(loop);
}

function loop(t) {
  rafId = 0;
  if (!state.active || !renderer) return;
  rafId = requestAnimationFrame(loop);

  const dt = lastT ? Math.min(0.05, Math.max(0, (t - lastT) / 1000)) : 1 / 60;
  lastT = t;

  controls.update();

  const entry = state.current;
  if (entry) {
    if (entry.mixer) entry.mixer.update(dt);
    if (entry.reveal < 1) {
      entry.reveal = Math.min(1, entry.reveal + dt / 0.3);
      const k = 1 - Math.pow(1 - entry.reveal, 3);
      entry.root.scale.setScalar(0.955 + 0.045 * k);
    }
  }
  renderer.render(scene, camera);
}

/* ============================================================
   遮罩 / 错误提示
   ============================================================ */
function setLoading(on, text, pct) {
  if (!dom.loading) return;
  dom.loading.classList.toggle('on', on);
  if (text != null) dom.loadingText.textContent = text;
  if (pct == null) {
    dom.progress.classList.add('indeterminate');
    dom.progressFill.style.width = '';
  } else {
    dom.progress.classList.remove('indeterminate');
    dom.progressFill.style.width = `${Math.round(pct * 100)}%`;
  }
}

function showError(title, message, code) {
  dom.error.hidden = false;
  dom.errorTitle.textContent = title;
  dom.errorMsg.textContent = message;
  if (code) {
    dom.errorCode.textContent = code;
    dom.errorCode.hidden = false;
  } else {
    dom.errorCode.hidden = true;
    dom.errorCode.textContent = '';
  }
}

function hideError() {
  if (dom.error) dom.error.hidden = true;
}

initDom();

// 调试 / 自动化测试入口（只读）
window.__dorm3d = {
  state,
  THREE,
  get renderer() { return renderer; },
  get scene() { return scene; },
  get camera() { return camera; },
  get controls() { return controls; },
};
