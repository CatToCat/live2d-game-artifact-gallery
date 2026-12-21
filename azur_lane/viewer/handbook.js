/* 角色图鉴：列表(顺序/分类/筛选与游戏一致) + 档案页(换装 · 立绘/Live2D · 台词语音联动 L2D 动作)。
 * 依赖 index.html 主脚本里的: $, escapeHtml, debounce, layoutModel, fixSolidMask, preloadModel, PIXI.live2d
 * 数据: handbook.json（列表）、handbook/<group>.json（各皮肤台词），由 scripts/gen_handbook.py 生成。
 */
(() => {
const CATS = [[0, '角色'], [1, '联动'], [2, '方案舰'], [3, 'META']];
const RARITY = {2: '普通', 3: '稀有', 4: '精锐', 5: '超稀有', 6: '海上传奇'};
const RARITY_PLAN = {5: '最高方案', 6: '决战方案'};
const BATTLE_KEYS = new Set(['battle', 'win_mvp', 'lose', 'skill', 'hp_warning']);
const GIFT_KEYS = new Set(['gift_prefer']);
const PAGE = 60;
const CACHE_MAX = 6;
const FORCE = () => (PIXI.live2d.MotionPriority && PIXI.live2d.MotionPriority.FORCE) || 3;

// 筛选：选项与判定复刻游戏 ShipIndexCfg / ShipIndexConst（多选取并集，「全部」清空）
const TYPE_OPTS = [
  ['前排先锋', c => c.team === 'vanguard' || c.typeId === 20],
  ['后排主力', c => c.team === 'main' || c.typeId === 21],
  ['驱逐', c => [1, 20, 21].includes(c.typeId)],
  ['轻巡', c => c.typeId === 2],
  ['重巡', c => [3, 18].includes(c.typeId)],
  ['战列', c => [4, 5].includes(c.typeId)],
  ['航母', c => [6, 7].includes(c.typeId)],
  ['维修', c => c.typeId === 12],
  ['潜艇', c => [8, 17].includes(c.typeId)],
  ['其他', c => [9, 10, 11, 13, 19, 22, 23, 24].includes(c.typeId)],
];
const CAMP_OPTS = [
  ['白鹰', 1], ['皇家', 2], ['重樱', 3], ['铁血', 4], ['东煌', 5], ['撒丁帝国', 6], ['北方联合', 7],
  ['自由鸢尾', 8], ['维希教廷', 9], ['郁金王国', 11], ['晶环联盟', 12], ['META', 97], ['飓风', 96],
].map(([n, id]) => [n, c => c.nation === id]).concat([['其他', c => c.nation === 0 || c.nation === 98 || c.nation >= 100]]);
const RARITY_OPTS = [2, 3, 4, 5, 6].map(r => [RARITY[r], c => c.rarity === r, r]);
const EXTRA_OPTS = [
  ['特殊', c => c.special],
  ['有 Live2D', c => c.skins.some(s => s.l2d)],
  ['有语音', c => c.voiced],
  ['有换装', c => c.skins.length > 1],
];
const FILTERS = [
  {key: 'type', label: '索引', en: 'INDEX', all: '全部', opts: TYPE_OPTS},
  {key: 'camp', label: '阵营', en: 'CAMP', all: '全阵营', opts: CAMP_OPTS},
  {key: 'rarity', label: '稀有度', en: 'RARITY', all: '全部', opts: RARITY_OPTS},
  {key: 'extra', label: '附加索引', en: 'EXTRA', all: '无限制', opts: EXTRA_OPTS},
];

const state = {cat: 0, q: '', f: {type: new Set(), camp: new Set(), rarity: new Set(), extra: new Set()}};
let chars = [], filtered = [], shown = 0, ready = false;

/* ---------------------------------------------------------------- 列表 */
async function init(){
  const grid = $('hb-grid');
  try{
    chars = (await (await fetch('handbook.json')).json()).chars;
    chars.forEach((c, i) => { c._i = i; });
  }catch(e){
    grid.innerHTML = `<div class="hb-empty" style="grid-column:1/-1">未找到 handbook.json —— 先运行 <code>python azur_lane/scripts/update.py</code>
      （或 <code>gen_handbook.py</code>）生成图鉴数据</div>`;
    return;
  }
  ready = true;
  $('hb-cats').innerHTML = CATS.map(([v, l]) =>
    `<button class="hb-cat${v === 0 ? ' on' : ''}" data-v="${v}">${l}<small>${chars.filter(c => c.hb === v).length}</small></button>`).join('');
  $('hb-cats').onclick = e => {
    const b = e.target.closest('.hb-cat'); if(!b) return;
    state.cat = +b.dataset.v;
    document.querySelectorAll('.hb-cat').forEach(x => x.classList.toggle('on', x === b));
    // META 页的稀有度只有「精锐/超稀有」（游戏 MetaRarityIndexs），切换分类时去掉不适用的选项
    if(state.cat === 3) [...state.f.rarity].forEach(r => { if(!['精锐', '超稀有'].includes(r)) state.f.rarity.delete(r); });
    apply();
  };
  $('hb-search').oninput = debounce(() => { state.q = $('hb-search').value.trim().toLowerCase(); apply(); });
  $('hb-open-filter').onclick = openFilter;
  $('hb-chips').onclick = e => {
    const c = e.target.closest('.hb-chip'); if(!c) return;
    state.f[c.dataset.k].delete(c.dataset.v); apply();
  };
  new IntersectionObserver(es => { if(es[0].isIntersecting && shown < filtered.length) more(); },
    {rootMargin: '500px'}).observe($('hb-sentinel'));
  grid.onclick = e => { const el = e.target.closest('.hcard'); if(el) openProfile(chars[+el.dataset.i]); };
  grid.onkeydown = e => { if(e.key === 'Enter'){ const el = e.target.closest('.hcard'); if(el) openProfile(chars[+el.dataset.i]); } };
  // 缩略图缺失时回落原图：data/thumbs/<目录>/<名>.webp -> data/<目录>/<名>.png（error 不冒泡，用捕获）
  grid.addEventListener('error', e => {
    const img = e.target;
    if(img.tagName === 'IMG' && img.src.includes('/data/thumbs/'))
      img.src = img.src.replace('/data/thumbs/', '/data/').replace(/\.webp$/, '.png');
  }, true);
  $('hb-back').onclick = () => { if(pushed){ pushed = false; history.back(); } else closeProfile(); };
  window.addEventListener('hashchange', route);
  document.addEventListener('viewchange', e => { if(e.detail !== 'handbook-view') pauseStage(); else resumeStage(); });
  setupStageButtons();
  apply();
  route();
}

function rarityName(c){ return (c.hb === 2 && RARITY_PLAN[c.rarity]) || RARITY[c.rarity] || ''; }

function apply(){
  const q = state.q;
  filtered = chars.filter(c => {
    if(c.hb !== state.cat) return false;
    if(q && !(c.name.toLowerCase().includes(q) || c.en.toLowerCase().includes(q))) return false;
    return FILTERS.every(F => {
      const sel = state.f[F.key];
      if(!sel.size) return true;
      return F.opts.some(([name, test]) => sel.has(name) && test(c));
    });
  });
  const grid = $('hb-grid');
  grid.innerHTML = filtered.length ? '' : '<div class="hb-empty" style="grid-column:1/-1">没有符合条件的角色</div>';
  shown = 0; more();
  $('hb-count').textContent = `${filtered.length} 角色`;
  $('hb-chips').innerHTML = FILTERS.flatMap(F => [...state.f[F.key]].map(v =>
    `<span class="hb-chip" data-k="${F.key}" data-v="${escapeHtml(v)}" title="移除">${F.label} · ${escapeHtml(v)}</span>`)).join('');
  $('hb-open-filter').classList.toggle('active', FILTERS.some(F => state.f[F.key].size));
}

function more(){
  const frag = document.createDocumentFragment();
  filtered.slice(shown, shown + PAGE).forEach(c => {
    const el = document.createElement('div');
    el.className = `hcard r${c.rarity}`;
    el.dataset.i = c._i;
    el.tabIndex = 0;
    el.setAttribute('role', 'button');
    el.setAttribute('aria-label', c.name);
    const hasL2d = c.skins.some(s => s.l2d);
    el.innerHTML = `<div class="face">
        ${c.icon ? `<img loading="lazy" decoding="async" src="${escapeHtml(c.icon)}" alt="">` : '<div class="noimg">NO ICON</div>'}
        <span class="type">${escapeHtml(c.type)}</span>
        <span class="tags">${c.voiced ? '<span class="tag v">CV</span>' : ''}${hasL2d ? '<span class="tag">L2D</span>' : ''}</span>
        <div class="nm" title="${escapeHtml(c.en)}">${escapeHtml(c.name)}</div></div>`;
    frag.appendChild(el);
  });
  shown += PAGE;
  $('hb-grid').appendChild(frag);
}

/* ---------------------------------------------------------------- 筛选弹窗 */
let draft;
function openFilter(){
  draft = Object.fromEntries(FILTERS.map(F => [F.key, new Set(state.f[F.key])]));
  renderFilter();
  $('hb-filter').classList.add('on');
}
function closeFilter(){ $('hb-filter').classList.remove('on'); }
function renderFilter(){
  $('hb-frows').innerHTML = FILTERS.map(F => {
    let opts = F.opts;
    if(F.key === 'rarity' && state.cat === 3) opts = opts.filter(([n]) => ['精锐', '超稀有'].includes(n));
    const sel = draft[F.key];
    return `<div class="hb-frow"><div class="hb-flabel">${F.label}<small>${F.en}</small></div><div class="hb-fopts">
      <button class="hb-fopt${sel.size ? '' : ' on'}" data-k="${F.key}" data-v="">${F.all}</button>
      ${opts.map(([n]) => `<button class="hb-fopt${sel.has(n) ? ' on' : ''}" data-k="${F.key}" data-v="${escapeHtml(n)}">${escapeHtml(n)}</button>`).join('')}
    </div></div>`;
  }).join('');
}
function setupFilter(){
  $('hb-frows').onclick = e => {
    const b = e.target.closest('.hb-fopt'); if(!b) return;
    const sel = draft[b.dataset.k], v = b.dataset.v;
    if(!v) sel.clear(); else if(sel.has(v)) sel.delete(v); else sel.add(v);
    renderFilter();
  };
  $('hb-f-cancel').onclick = closeFilter;
  $('hb-f-reset').onclick = () => { Object.values(draft).forEach(s => s.clear()); renderFilter(); };
  $('hb-f-ok').onclick = () => { state.f = draft; closeFilter(); apply(); };
  $('hb-filter').onclick = e => { if(e.target.id === 'hb-filter') closeFilter(); };
  document.addEventListener('keydown', e => { if(e.key === 'Escape' && $('hb-filter').classList.contains('on')) closeFilter(); });
}

/* ---------------------------------------------------------------- 档案页 */
let cur = null, curSkin = null, curLines = null, mode = 'static';
let hbApp = null, model = null, token = 0, pushed = false;
const audio = new Audio();
const linesCache = new Map();
const modelCache = new Map();

function route(){
  const m = location.hash.match(/^#hb-(\d+)$/);
  if(!m){ pushed = false; if(cur) closeProfile(); return; }
  const c = chars.find(x => x.g === +m[1]);
  if(!c) return;
  document.querySelector('.tab[data-view="handbook-view"]')?.click();
  if(cur !== c) showProfile(c);
}

function openProfile(c){
  // 写入 hash：可分享链接、浏览器后退返回列表（hashchange -> route -> showProfile）
  if(location.hash !== `#hb-${c.g}`){ pushed = true; location.hash = `hb-${c.g}`; }
  else showProfile(c);
}

async function showProfile(c){
  cur = c;
  $('hb-list').style.display = 'none';
  $('hb-profile').classList.add('on');
  window.scrollTo(0, 0);
  $('hb-pt-type').textContent = c.type;
  $('hb-pt-rarity').textContent = rarityName(c);
  $('hb-pt-name').textContent = c.name;
  $('hb-pt-en').textContent = c.en;
  $('hb-meta').innerHTML = `<div>阵营　<b>${escapeHtml(c.nationName)}</b></div><div>舰种　<b>${escapeHtml(c.type)}</b></div>
    <div>稀有度　<b>${escapeHtml(rarityName(c))}</b></div><div>编号　<b>No.${String(c.code).padStart(3, '0')}</b></div>
    <div>换装　<b>${c.skins.length}</b> 套</div><div>CV　<b>${escapeHtml(c.cv || '—')}</b></div>`;
  $('hb-skins').innerHTML = c.skins.map((s, i) =>
    `<button class="hb-skin" data-i="${i}" title="${escapeHtml(s.name)}"><span>${escapeHtml(s.name)}</span>${s.l2d ? '<i>L2D</i>' : ''}</button>`).join('');
  curLines = null;
  selectSkin(0);
  if(c.lines){
    try{
      if(!linesCache.has(c.g)) linesCache.set(c.g, (await (await fetch(c.lines)).json()).skins);
      if(cur === c){ curLines = linesCache.get(c.g); renderVoices(); }
    }catch(e){ console.error(e); }
  }
}

function closeProfile(){
  stopVoice();
  detachModel();
  cur = null;
  $('hb-profile').classList.remove('on');
  $('hb-list').style.display = '';
  if(location.hash.startsWith('#hb-')) history.replaceState(null, '', location.pathname + location.search);
}

function selectSkin(i){
  curSkin = cur.skins[i];
  stopVoice();
  document.querySelectorAll('.hb-skin').forEach(x => x.classList.toggle('on', +x.dataset.i === i));
  const img = $('hb-paint-img');
  img.style.display = curSkin.img ? '' : 'none';
  if(curSkin.img) img.src = curSkin.img; else img.removeAttribute('src');
  $('hb-paint-none').style.display = curSkin.img ? 'none' : '';
  resetPaint();
  $('hb-m-l2d').disabled = !curSkin.l2d;
  setMode(curSkin.l2d ? 'l2d' : 'static');   // 换装有 Live2D 就默认展示 Live2D
  renderVoices();
}

function setupStageButtons(){
  $('hb-skins').onclick = e => { const b = e.target.closest('.hb-skin'); if(b) selectSkin(+b.dataset.i); };
  $('hb-m-static').onclick = () => setMode('static');
  $('hb-m-l2d').onclick = () => curSkin?.l2d && setMode('l2d');
  $('hb-m-reset').onclick = () => { if(mode === 'l2d'){ if(model) layoutModel(model, hbApp, 0.92); } else resetPaint(); };
  setupPaintPanZoom();
  $('hb-vtabs').onclick = e => {
    const b = e.target.closest('.hb-vtab'); if(!b) return;
    voiceTab = b.dataset.g; renderVoices();
  };
  $('hb-vlist').onclick = e => {
    const b = e.target.closest('.hb-vbtn'); if(!b) return;
    playLine(curVoiceList[+b.dataset.i], b);
  };
  setupFilter();
}

/* 静态立绘：滚轮以光标为中心缩放、拖拽平移（与 Live2D 舞台操作一致） */
const paintView = {x: 0, y: 0, s: 1};
function applyPaint(){
  $('hb-paint-img').style.transform = `translate(${paintView.x}px, ${paintView.y}px) scale(${paintView.s})`;
}
function resetPaint(){ paintView.x = paintView.y = 0; paintView.s = 1; applyPaint(); }
function setupPaintPanZoom(){
  const el = $('hb-paint'), img = $('hb-paint-img');
  let drag = null;
  el.addEventListener('wheel', e => {
    if(!curSkin?.img) return;
    e.preventDefault();
    const f = e.deltaY < 0 ? 1.1 : 1 / 1.1;
    const s = Math.min(8, Math.max(0.3, paintView.s * f));
    // 以光标为缩放中心：图片 transform-origin 为其中心
    const r = img.getBoundingClientRect();
    const cx = e.clientX - (r.left + r.width / 2), cy = e.clientY - (r.top + r.height / 2);
    const k = s / paintView.s;
    paintView.x -= cx * (k - 1); paintView.y -= cy * (k - 1); paintView.s = s;
    applyPaint();
  }, {passive: false});
  el.addEventListener('pointerdown', e => {
    if(!curSkin?.img || e.button !== 0) return;
    drag = {x: e.clientX, y: e.clientY, ox: paintView.x, oy: paintView.y};
    el.setPointerCapture(e.pointerId); el.classList.add('dragging');
  });
  el.addEventListener('pointermove', e => {
    if(!drag) return;
    paintView.x = drag.ox + e.clientX - drag.x; paintView.y = drag.oy + e.clientY - drag.y; applyPaint();
  });
  const end = () => { drag = null; el.classList.remove('dragging'); };
  el.addEventListener('pointerup', end); el.addEventListener('pointercancel', end);
  el.addEventListener('dblclick', resetPaint);
  img.draggable = false;
}

function setMode(m){
  mode = m;
  $('hb-m-static').classList.toggle('on', m === 'static');
  $('hb-m-l2d').classList.toggle('on', m === 'l2d');
  $('hb-m-reset').disabled = m === 'static' && !curSkin?.img;
  $('hb-paint').style.display = m === 'static' ? '' : 'none';
  $('hb-canvas-wrap').classList.toggle('on', m === 'l2d');
  if(m === 'l2d') loadModel(curSkin.l2d);
  else { token++; detachModel(); $('hb-loading').classList.remove('on'); }
  renderVoiceMarks();
}

function ensureApp(){
  if(hbApp) return;
  const wrap = $('hb-canvas-wrap');
  hbApp = new PIXI.Application({view: $('hb-canvas'), resizeTo: wrap, backgroundAlpha: 0, antialias: true,
    autoDensity: true, resolution: window.devicePixelRatio || 1});
  let drag = false, lx = 0, ly = 0;
  wrap.onpointerdown = e => { drag = true; lx = e.clientX; ly = e.clientY; };
  window.addEventListener('pointerup', () => drag = false);
  wrap.onpointermove = e => {
    if(!model) return;
    if(drag){ model.x += e.clientX - lx; model.y += e.clientY - ly; lx = e.clientX; ly = e.clientY; }
    const r = wrap.getBoundingClientRect();
    model.focus(e.clientX - r.left, e.clientY - r.top);
  };
  wrap.addEventListener('dblclick', () => { if(model) layoutModel(model, hbApp, 0.92); });
  wrap.addEventListener('wheel', e => {
    e.preventDefault();
    if(model) model.scale.set(model.scale.x * (e.deltaY < 0 ? 1.06 : 0.94));
  }, {passive: false});
}

function detachModel(){
  if(model && hbApp){ hbApp.stage.removeChild(model); }
  model = null;
}

function cacheModel(path, m){
  modelCache.set(path, m);
  while(modelCache.size > CACHE_MAX){
    const k = modelCache.keys().next().value, old = modelCache.get(k);
    modelCache.delete(k);
    if(old !== model){ try{ old.destroy(); }catch(e){} }
  }
}

async function loadModel(path){
  ensureApp();
  const t = ++token;
  detachModel();
  const loading = $('hb-loading');
  await new Promise(r => requestAnimationFrame(r));       // 等画布显示出来再按真实尺寸布局
  const wrap = $('hb-canvas-wrap');
  if(wrap.clientWidth) hbApp.renderer.resize(wrap.clientWidth, wrap.clientHeight);
  let m = modelCache.get(path);
  if(m){ modelCache.delete(path); modelCache.set(path, m); window.refreshCoreViews?.(m); }
  else{
    loading.classList.add('on');
    loading.textContent = '加载模型…';
    try{
      await preloadModel(path, pct => { if(t === token) loading.textContent = `加载中 ${pct}%`; });
    }catch(e){}
    if(t !== token) return;
    loading.textContent = '解析模型…';
    try{ m = await PIXI.live2d.Live2DModel.from(path, {autoInteract: false}); }
    catch(e){ if(t === token) loading.textContent = '加载失败: ' + e.message; return; }
    cacheModel(path, m);
    setupLipSync(m);
  }
  if(t !== token || mode !== 'l2d' || curSkin.l2d !== path) return;
  loading.classList.remove('on');
  model = m;
  hbApp.stage.addChild(m);
  layoutModel(m, hbApp, 0.92);
  if(!m._hbMaskChecked){ m._hbMaskChecked = true; fixSolidMask(m, hbApp); }
  renderVoiceMarks();
}

function pauseStage(){ stopVoice(); hbApp?.ticker.stop(); }
function resumeStage(){ hbApp?.ticker.start(); }

/* ---------------------------------------------------------------- 台词 / 语音 / 动作 */
let curVoiceList = [], voiceTab = '日常';
const VOICE_GROUPS = [['日常', l => !l.ex && !BATTLE_KEYS.has(l.k) && !GIFT_KEYS.has(l.k)],
                      ['战斗', l => !l.ex && BATTLE_KEYS.has(l.k)],
                      ['礼物', l => !l.ex && GIFT_KEYS.has(l.k)],
                      ['好感度追加', l => !!l.ex]];

function renderVoices(){
  const lines = (curLines && curLines[curSkin.id]) || [];
  curVoiceList = lines;
  $('hb-vcount').textContent = lines.length ? `${lines.length} 条 · 有声 ${lines.filter(l => l.f).length}` : '';
  $('hb-line-title').firstChild.textContent = '台词 ';
  $('hb-line-txt').textContent = lines.length ? '点击台词播放语音；Live2D 模式下会同步触发对应动作。' : '';
  $('hb-line-dbg').innerHTML = '';
  const list = $('hb-vlist');
  if(!lines.length){
    $('hb-vtabs').innerHTML = '';
    list.innerHTML = `<div class="hb-note">${cur.lines ? (curLines ? '该换装没有台词数据。' : '加载台词…') : '该角色没有台词数据。'}</div>`;
    return;
  }
  const groups = VOICE_GROUPS.map(([label, test]) => [label, lines.map((l, i) => [l, i]).filter(([l]) => test(l))])
    .filter(([, items]) => items.length);
  if(!groups.some(([label]) => label === voiceTab)) voiceTab = groups[0][0];
  $('hb-vtabs').innerHTML = groups.length > 1 ? groups.map(([label, items]) =>
    `<button class="hb-vtab${label === voiceTab ? ' on' : ''}" role="tab" aria-selected="${label === voiceTab}" data-g="${label}">${label}<small>${items.length}</small></button>`).join('') : '';
  const items = groups.find(([label]) => label === voiceTab)[1];
  list.innerHTML = items.map(([l, i]) =>
    `<button class="hb-vbtn${l.f ? '' : ' nosound'}" data-i="${i}" title="${escapeHtml(l.t)}">${escapeHtml(l.n)}${
      l.ex ? `<span class="ex" title="好感度 ${l.ex / 100} 解锁">♥${l.ex / 100}</span>` : ''}${
      l.fb ? '<span class="fb" title="该换装无专属台词，沿用默认皮">↺</span>' : ''}</button>`).join('');
  list.scrollTop = 0;
  renderVoiceMarks();
}

function hasMotion(action){
  try{ return !!(action && model && model.internalModel.settings.motions?.[action]); }catch(e){ return false; }
}

// 金色标记 = 当前模型确实有该台词对应的 L2D 动作
function renderVoiceMarks(){
  document.querySelectorAll('.hb-vbtn').forEach(b => {
    const l = curVoiceList[+b.dataset.i];
    b.classList.toggle('l2d', mode === 'l2d' && hasMotion(l?.a));
  });
}

function stopVoice(){
  audio.pause(); audio.onended = null;
  $('hb-wave').classList.add('off');
  document.querySelectorAll('.hb-vbtn.on').forEach(x => x.classList.remove('on'));
}

function backToIdle(){
  if(!model) return;
  try{
    if(hasMotion('idle')) model.motion('idle', 0, FORCE());
    else model.internalModel.motionManager.stopAllMotions();
  }catch(e){}
}

function playLine(l, btn){
  if(!l) return;
  stopVoice();
  btn.classList.add('on');
  $('hb-line-title').firstChild.textContent = l.n + ' ';
  $('hb-line-txt').textContent = l.t || '（无台词文本）';
  const ok = mode === 'l2d' && hasMotion(l.a);
  if(ok){ try{ model.motion(l.a, 0, FORCE()); }catch(e){ console.error(e); } }
  $('hb-line-dbg').innerHTML = `<span>语音 <b>${escapeHtml(l.c || '—')}</b></span>` +
    `<span>动作 <b>${escapeHtml(l.a || '—')}</b>${l.a && model ? (ok ? ' ✓' : ' ·模型无此动作') : ''}</span>`;
  if(!l.f){ btn.classList.remove('on'); return; }
  ensureAnalyser();
  audio.src = l.f;
  audio.play().then(() => $('hb-wave').classList.remove('off')).catch(e => console.warn(e));
  // 还原出的 motion3 都是 Loop，时长也和语音不一致：以语音结束为准回到 idle
  audio.onended = () => { stopVoice(); if(ok) backToIdle(); };
}

/* 口型同步：用语音音量驱动 ParamMouthOpenY（与动作自带的口型取较大值） */
let analyser = null, levelBuf = null, level = 0;
function ensureAnalyser(){
  if(analyser) return;
  try{
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const src = ctx.createMediaElementSource(audio);
    analyser = ctx.createAnalyser();
    analyser.fftSize = 512;
    levelBuf = new Uint8Array(analyser.fftSize);
    src.connect(analyser); analyser.connect(ctx.destination);
    audio.addEventListener('play', () => ctx.resume());
  }catch(e){ analyser = null; }
}
function audioLevel(){
  if(!analyser || audio.paused) return 0;
  analyser.getByteTimeDomainData(levelBuf);
  let sum = 0;
  for(let i = 0; i < levelBuf.length; i++){ const v = (levelBuf[i] - 128) / 128; sum += v * v; }
  const rms = Math.sqrt(sum / levelBuf.length);
  level = level * 0.55 + Math.min(1, rms * 5.5) * 0.45;
  return level;
}
function setupLipSync(m){
  const im = m.internalModel;
  im.on('beforeModelUpdate', () => {
    if(m !== model || !$('hb-lipsync').checked) return;
    const v = audioLevel();
    if(v < 0.02) return;
    try{
      const core = im.coreModel;
      core.setParameterValueById('ParamMouthOpenY', Math.max(core.getParameterValueById('ParamMouthOpenY'), v));
    }catch(e){}
  });
}

window.Handbook = {init};
})();
