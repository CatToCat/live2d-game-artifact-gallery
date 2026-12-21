/* Live2D 动作面板：浏览模式（点按钮播动作 + 语音）/ 交互模式（复刻游戏内分步触摸）。
 *
 * 数据：viewer/l2d_touch/<model>.json（scripts/gen_l2d_touch.py 生成）
 *   voice {动作: [[秒, url, cue]]}  动作内 OnCommonTrigger(vocal_N) 语音
 *   lines {动作: [{f,t,n}]}          台词语音（主界面/触摸等）
 *   end   {动作: 秒}                 OnFinishAnim 时间点
 *   rules [...]                      ship_l2d 规则
 *
 * 交互模式复刻客户端 Live2DPainting / Live2dDrag：
 *   - 模型里不可见的 Touch* 网格 = 触摸区域；规则 draw_able_name 绑定区域
 *   - 点击 -> action_trigger.action 播放动作；action_trigger_active.idle 切换待机 idleN；
 *     ignore/enable = 该状态下禁止/只允许播放的动作；idle_focus=1 不播动作直接切 idle
 *   - 当前能点哪些区域由 idleN 动画决定：不属于当前步骤的网格会被移出画布
 */
(() => {
const FORCE = () => (PIXI.live2d.MotionPriority && PIXI.live2d.MotionPriority.FORCE) || 3;
const STD = {TouchHead: 'touch_head', TouchBody: 'touch_body', TouchSpecial: 'touch_special'};
const WIDTH_KEY = 'azurlane.l2dDrawerW', VOICE_KEY = 'azurlane.l2dVoice', ZONE_KEY = 'azurlane.l2dZones';
const $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const natural = (a, b) => a.localeCompare(b, undefined, {numeric: true});
const idleName = i => i === 0 ? 'idle' : 'idle' + i;

let ctx = null;                 // 当前模型的控制器
const dataCache = new Map();
const motionJson = new Map();

const audio = new Audio();
let analyser = null, buf = null, lv = 0;
function ensureAnalyser(){
  if(analyser) return;
  try{
    const ac = new (window.AudioContext || window.webkitAudioContext)();
    const src = ac.createMediaElementSource(audio);
    analyser = ac.createAnalyser(); analyser.fftSize = 512; buf = new Uint8Array(512);
    src.connect(analyser); analyser.connect(ac.destination);
    audio.addEventListener('play', () => ac.resume());
  }catch(e){ analyser = null; }
}
function level(){
  if(!analyser || audio.paused) return 0;
  analyser.getByteTimeDomainData(buf);
  let s = 0; for(const b of buf){ const v = (b - 128) / 128; s += v * v; }
  lv = lv * .55 + Math.min(1, Math.sqrt(s / buf.length) * 5.5) * .45;
  return lv;
}

async function loadData(name){
  if(dataCache.has(name)) return dataCache.get(name);
  const p = fetch(`l2d_touch/${name}.json`).then(r => r.ok ? r.json() : null).catch(() => null)
    .then(d => d || {voice: {}, se: {}, end: {}, lines: {}, rules: []});
  dataCache.set(name, p);
  return p;
}
function fetchMotion(url){
  if(!motionJson.has(url)) motionJson.set(url, fetch(url).then(r => r.json()).catch(() => null));
  return motionJson.get(url);
}

/* ---------------------------------------------------------------- 控制器 */
class Ctrl{
  constructor(model, info, data, app){
    this.model = model; this.info = info; this.data = data; this.app = app;
    this.im = model.internalModel; this.core = this.im.coreModel;
    this.base = info.path.slice(0, info.path.lastIndexOf('/') + 1);
    this.mode = 'browse';          // 每次进入角色都从浏览模式开始
    this.voiceOn = localStorage.getItem(VOICE_KEY) !== '0';
    this.showZones = localStorage.getItem(ZONE_KEY) !== '0';
    this.timers = []; this.params = {}; this.listIdx = {};
    this.idle = 0; this.ignore = []; this.enable = []; this.playing = null; this.cool = 0; this.drag = null;
    this.ruleByZone = new Map(data.rules.filter(r => r.draw_able_name).map(r => [r.draw_able_name, r]));
    this.listeners = data.rules.filter(r => r.listener_data && r.listener_data.type);
    const ids = this.core._model.drawables.ids;
    this.touchIdx = [];
    for(let i = 0; i < ids.length; i++){
      const id = ids[i];
      if(!/^Touch/.test(id)) continue;
      if(this.ruleByZone.has(id) || (STD[id] && this.hasMotion(STD[id]))) this.touchIdx.push(i);
    }
    this.interactive = this.touchIdx.some(i => this.ruleByZone.has(ids[i]));
    if(!this.interactive) this.mode = 'browse';
    this.overlay = new PIXI.Graphics();
    this.labels = new PIXI.Container();
    this.zoneLabels = new Map();   // 区域 id -> PIXI.Text
    this.tick = () => this.drawZones();
    if(!model._touchHooked){
      model._touchHooked = true;
      this.im.on('beforeModelUpdate', () => model._touchCtrl && model._touchCtrl.beforeUpdate());
    }
    model._touchCtrl = this;
  }
  hasMotion(a){ try{ return !!(a && this.im.settings.motions?.[a]); }catch(e){ return false; } }
  motionUrl(a){ const f = this.im.settings.motions?.[a]?.[0]?.File; return f ? this.base + f : ''; }
  async duration(a){
    if(this.data.end[a]) return this.data.end[a];
    const j = await fetchMotion(this.motionUrl(a));
    return j?.Meta?.Duration || 3;
  }
  hasVoice(a){ return !!(this.data.voice[a]?.some(v => v[1]) || this.data.lines[a]?.length); }

  beforeUpdate(){
    for(const [n, t] of Object.entries(this.params)){
      t.cur += (t.v - t.cur) * t.k;
      try{ this.core.setParameterValueById(n, t.cur); }catch(e){}
    }
    const v = level();
    if(v > 0.02){
      try{ this.core.setParameterValueById('ParamMouthOpenY', Math.max(this.core.getParameterValueById('ParamMouthOpenY'), v)); }catch(e){}
    }
  }
  setParam(name, v, smoothMs = 100){
    if(!name || name === 'empty') return;
    let cur = this.params[name]?.cur;
    if(cur === undefined){ try{ cur = this.core.getParameterValueById(name); }catch(e){ cur = 0; } }
    this.params[name] = {v, cur, k: Math.max(0.02, 1 - Math.exp(-16 / Math.max(16, smoothMs)))};
  }
  paramTarget(name, dflt = 0){ return this.params[name]?.v ?? dflt; }

  /* ---- 语音 ---- */
  stopVoice(){
    audio.pause(); audio.onended = null;
    this.timers.filter(t => t.voice).forEach(t => clearTimeout(t.id));
    this.timers = this.timers.filter(t => !t.voice);
    showSub('');
  }
  playUrl(url, text){
    if(!this.voiceOn || !url) return;
    ensureAnalyser();
    audio.src = url;
    audio.play().catch(() => {});
    showSub(text || '');
    audio.onended = () => showSub('');
  }
  // 动作内语音事件优先（交互台词），否则用台词表里对应该动作的语音
  playVoiceFor(a){
    this.stopVoice();
    if(!this.voiceOn) return '';
    const ev = this.data.voice[a];
    if(ev && ev.length){
      for(const [t, url, cue] of ev){
        if(!url){ setStatus(`语音 ${cue} 缺失（CV 包内无此条）`); continue; }
        const id = setTimeout(() => this.playUrl(url), t * 1000);
        this.timers.push({id, voice: true});
      }
      return ev.map(v => v[2]).join(' ');
    }
    const ls = this.data.lines[a];
    if(ls && ls.length){
      const l = ls[Math.floor(Math.random() * ls.length)];
      this.playUrl(l.f, l.t);
      return l.n;
    }
    return '';
  }
  setVoice(on){
    this.voiceOn = on; localStorage.setItem(VOICE_KEY, on ? '1' : '0');
    if(!on) this.stopVoice();
  }

  /* ---- 浏览模式 ---- */
  browsePlay(a){
    this.clearTimers();
    try{ this.model.motion(a, 0, FORCE()); }catch(e){ console.error('motion', a, e); }
    this.playVoiceFor(a);
  }

  /* ---- 交互模式：动作 / 状态 ---- */
  clearTimers(){ this.timers.forEach(t => clearTimeout(t.id)); this.timers = []; }
  playIdle(){
    this.clearTimers(); this.playing = null;
    const a = this.hasMotion(idleName(this.idle)) ? idleName(this.idle) : 'idle';
    try{ this.model.motion(a, 0, FORCE()); }catch(e){}
    this.changed();
  }
  canPlay(a){
    if(a === 'idle') return true;
    if(this.enable.length && !this.enable.includes(a)) return false;
    if(this.ignore.length && this.ignore.includes(a)) return false;
    return true;
  }
  async playAction(a){
    if(!this.hasMotion(a)){ setStatus(`模型无动作 ${a}`); return false; }
    this.clearTimers(); audio.pause();
    this.playing = a;
    try{ this.model.motion(a, 0, FORCE()); }catch(e){ console.error(e); }
    const v = this.playVoiceFor(a);
    setStatus(`▶ ${a}${v ? ' · ♪ ' + v : ''}`);
    this.changed();
    const end = await this.duration(a);
    if(this.playing !== a) return true;
    this.timers.push({id: setTimeout(() => this.playIdle(), end * 1000)});
    return true;
  }
  applyActive(active){
    if(!active) return;
    if(Array.isArray(active.enable)) this.enable = active.enable;
    if(Array.isArray(active.ignore)) this.ignore = active.ignore;
    if(active.idle !== undefined && active.idle !== null){
      this.idle = Array.isArray(active.idle) ? active.idle[Math.floor(Math.random() * active.idle.length)] : active.idle;
    }
  }
  // 规则触发（Live2dDrag EVENT_ACTION_APPLY + Live2DPainting 处理）
  trigger(rule){
    const at = rule.action_trigger || {};
    let active = rule.action_trigger_active || {};
    let action = at.action, target = at.target;
    if(at.action_list){
      const i = (this.listIdx[rule.id] || 0) % at.action_list.length;
      const e = at.action_list[i];
      action = e.action; target = e.target ?? target;
      active = active.active_list?.[i] || active;
      this.listIdx[rule.id] = i + 1;
    }
    if(Array.isArray(action)) action = action[Math.floor(Math.random() * action.length)];
    if(target !== undefined){
      let tv = target;
      if(at.circle && Math.abs(this.paramTarget(rule.parameter, rule.start_value || 0) - tv) < 1e-3) tv = rule.start_value || 0;
      this.setParam(rule.parameter, tv, rule.smooth);
    }
    if(active.idle_focus === 1 && (!action || action === 'idle')){ this.applyActive(active); this.playIdle(); return true; }
    if(!action){ this.applyActive(active); this.changed(); return true; }
    if(!this.canPlay(action)){ setStatus(`${action} 在当前步骤被屏蔽`); return false; }
    if(action === 'idle'){ this.applyActive(active); this.playIdle(); return true; }
    this.applyActive(active);
    this.playAction(action);
    return true;
  }
  notifyClick(zone){
    for(const r of this.listeners){
      if(r.listener_data.type !== 2) continue;
      for(const [m, names, v] of r.listener_data.change || []){
        if(!names.includes(zone)) continue;
        this.setParam(r.parameter, m === 2 ? v : this.paramTarget(r.parameter) + v, r.smooth);
      }
    }
  }
  touch(zoneId){
    if(this.playing){ setStatus(`正在播放 ${this.playing}，播完后才能继续`); return; }
    if(performance.now() < this.cool) return;
    const rule = this.ruleByZone.get(zoneId);
    this.cool = performance.now() + (rule?.limit_time || 0.1) * 1000;
    this.notifyClick(zoneId);
    if(rule && (rule.action_trigger?.type || rule.action_trigger_active)){ this.trigger(rule); return; }
    const a = STD[zoneId];
    if(a){
      if(!this.canPlay(a)){ setStatus(`${a} 在当前步骤被屏蔽`); return; }
      this.playAction(a);
    }
  }
  jump(state){
    const s = this.graph?.states.get(state);
    this.idle = state; this.ignore = s?.ignore || []; this.enable = [];
    this.stopVoice(); setStatus(`跳到 idle ${state}`);
    this.playIdle();
  }
  setFocus(id){
    this.focus = id && this.focus !== id ? id : null;
    this.dragAnywhere = !!(this.focus && this.isDragZone(this.focus));
    renderSide();
    if(this.focus){
      const r = this.ruleByZone.get(this.focus);
      setStatus(this.isDragZone(this.focus)
        ? `已选中 ${this.focus}：在画面任意位置${r?.offset_y ? '上下' : '左右'}拖动即可调节，再点一次取消`
        : `已选中 ${this.focus}：重叠时优先点中它`);
    }else setStatus('');
  }
  reset(){
    this.focus = null; this.dragAnywhere = false;
    this.idle = 0; this.ignore = []; this.enable = []; this.listIdx = {};
    for(const k of Object.keys(this.params)){
      const r = this.data.rules.find(r => r.parameter === k);
      this.setParam(k, r?.start_value || 0, 200);
    }
    this.stopVoice(); setStatus('已重置到初始状态');
    this.playIdle();
  }

  /* ---- 区域 ---- */
  boxOf(i, verts){
    const v = verts || this.im.getDrawableVertices(i);
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for(let k = 0; k < v.length; k += 2){ const x = v[k], y = v[k + 1]; if(x < x0) x0 = x; if(x > x1) x1 = x; if(y < y0) y0 = y; if(y > y1) y1 = y; }
    return {x0, y0, x1, y1};
  }
  onCanvas(b){ return b.x1 >= 0 && b.x0 <= this.im.originalWidth && b.y1 >= 0 && b.y0 <= this.im.originalHeight; }
  zones(){
    const ids = this.core._model.drawables.ids, op = this.core.getDrawableOpacities ? null : this.core._model.drawables.opacities, out = [];
    for(const i of this.touchIdx){
      if((op ? op[i] : this.core.getDrawableOpacity(i)) < 0.01) continue;
      const b = this.boxOf(i);
      if(!this.onCanvas(b)) continue;
      out.push({id: ids[i], ...b});
    }
    return out;
  }
  zoneAction(id){
    const r = this.ruleByZone.get(id);
    if(!r) return STD[id] || '';
    const at = r.action_trigger || {};
    const a = at.action_list ? at.action_list[0].action : at.action;
    return Array.isArray(a) ? a[0] : a || '';
  }
  isDragZone(id){ const r = this.ruleByZone.get(id); return !!(r && (r.offset_x || r.offset_y) && !r.action_trigger?.type); }
  hit(px, py){
    const p = this.model.toModelPosition(new PIXI.Point(px, py));
    let hs = this.zones().filter(z => p.x >= z.x0 && p.x <= z.x1 && p.y >= z.y0 && p.y <= z.y1);
    // 选中了某个区域（focus）：重叠时优先它；拖拽区域被选中时只响应它，避免被上层小区域抢走
    if(this.focus){
      const f = hs.find(z => z.id === this.focus);
      if(f) return f;
      if(this.isDragZone(this.focus)) return this.dragAnywhere ? this.zones().find(z => z.id === this.focus) : undefined;
    }
    hs.sort((a, b) => (a.x1 - a.x0) * (a.y1 - a.y0) - (b.x1 - b.x0) * (b.y1 - b.y0));   // 重叠取最小
    return hs[0];
  }
  drawZones(){
    const g = this.overlay;
    g.clear(); this.labels.removeChildren();
    if(this.mode !== 'interact' || !this.showZones || this.playing) return;
    const zs = this.zones(), f = this.focus;
    // 被选中的画在最上层
    zs.sort((a, b) => (a.id === f) - (b.id === f));
    for(const z of zs){
      const a = this.model.toGlobal(new PIXI.Point(z.x0, z.y0)), b = this.model.toGlobal(new PIXI.Point(z.x1, z.y1));
      const act = this.zoneAction(z.id), col = this.isDragZone(z.id) ? 0xa9c3e4 : this.hasVoice(act) ? 0x7dd8ec : 0xf0c063;
      const on = z.id === f, dim = f && !on;
      g.lineStyle(on ? 3 : 1.5, on ? 0xf0c063 : col, dim ? .25 : .95).beginFill(on ? 0xf0c063 : col, on ? .22 : dim ? .03 : .1)
        .drawRect(a.x, a.y, b.x - a.x, b.y - a.y).endFill();
      // 每个区域复用一个标签：每帧新建 PIXI.Text 会反复创建画布并上传纹理。文字和样式不变时不会重绘
      let t = this.zoneLabels.get(z.id);
      if(!t) this.zoneLabels.set(z.id, t = new PIXI.Text('', {fontFamily: 'Consolas, monospace'}));
      t.text = z.id.replace(/^Touch/, '') + (on && this.isDragZone(z.id) ? '  ⇕ 拖动' : '');
      Object.assign(t.style, {fontSize: on ? 13 : 11, fill: on ? 0xf0c063 : col, fontWeight: on ? '700' : '400'});
      t.alpha = dim ? .35 : 1;
      t.position.set(a.x + 2, a.y + 1); this.labels.addChild(t);
    }
  }

  /* ---- 步骤图：逐个 idle 动画采样区域位置，推出“状态 -> 可触区域 -> 下一状态” ---- */
  async buildGraph(){
    if(this.graph) return this.graph;
    const motions = Object.keys(this.im.settings.motions || {}).filter(n => /^idle\d*$/.test(n));
    const idx = n => n === 'idle' ? 0 : +n.slice(4);
    const visible = new Map();
    // WASM 堆增长（加载其他模型）后旧的 TypedArray 视图会失效，这里每次重建视图
    const mo = this.core._model, C = Live2DCubismCore, P = new C.Parameters(mo._ptr), ids = mo.drawables.ids;
    const saved = Float32Array.from(P.values);
    const pIndex = new Map(P.ids.map((id, i) => [id, i]));
    for(const n of motions.sort(natural)){
      const j = await fetchMotion(this.motionUrl(n));
      if(!j) continue;
      P.values.set(P.defaultValues);
      for(const c of j.Curves || []){
        if(c.Target !== 'Parameter') continue;
        const k = pIndex.get(c.Id);
        if(k !== undefined) P.values[k] = evalCurve(c.Segments, 0.5);
      }
      mo.update();
      const D = new C.Drawables(mo._ptr);
      const vis = new Set();
      for(const i of this.touchIdx){
        const v = D.vertexPositions[i];
        const W = mo.canvasinfo.CanvasWidth / mo.canvasinfo.PixelsPerUnit, H = mo.canvasinfo.CanvasHeight / mo.canvasinfo.PixelsPerUnit;
        const ox = mo.canvasinfo.CanvasOriginX / mo.canvasinfo.PixelsPerUnit, oy = mo.canvasinfo.CanvasOriginY / mo.canvasinfo.PixelsPerUnit;
        const b = this.boxOf(i, v);
        if(D.opacities[i] > 0.01 && b.x1 >= -ox && b.x0 <= W - ox && b.y1 >= -(H - oy) && b.y0 <= oy) vis.add(ids[i]);
      }
      visible.set(idx(n), vis);
    }
    P.values.set(saved); mo.update();

    const states = new Map(), order = [];
    const edgesOf = (s, ignore) => {
      const out = [];
      for(const z of [...(visible.get(s) || visible.get(0) || [])].sort(natural)){
        const r = this.ruleByZone.get(z);
        if(!r){
          const a = STD[z];
          if(a && this.hasMotion(a)) out.push({zone: z, action: a, to: s, blocked: ignore.includes(a), voice: this.hasVoice(a)});
          continue;
        }
        if(this.isDragZone(z)){ out.push({zone: z, kind: 'drag', to: s}); continue; }
        const at = r.action_trigger || {}, ac = r.action_trigger_active || {};
        let a = at.action_list ? at.action_list[0].action : at.action;
        if(Array.isArray(a)) a = a[0];
        const to = typeof ac.idle === 'number' ? ac.idle : Array.isArray(ac.idle) ? ac.idle[0] : s;
        const ig = Array.isArray(ac.ignore) ? ac.ignore : ignore;
        const kind = a && a !== 'idle' ? 'action' : (to !== s ? 'idle' : 'param');
        out.push({zone: z, action: kind === 'action' ? a : '', kind, to, ignore: ig,
                  blocked: kind === 'action' && ignore.includes(a), voice: kind === 'action' && this.hasVoice(a)});
      }
      return out;
    };
    const queue = [[0, [], -1]];
    states.set(0, {id: 0, ignore: [], depth: 0, parent: -1});
    while(queue.length){
      const [s, ignore] = queue.shift();
      order.push(s);
      const st = states.get(s);
      st.edges = edgesOf(s, ignore);
      for(const e of st.edges){
        if(e.blocked || e.to === s || states.has(e.to)) continue;
        states.set(e.to, {id: e.to, ignore: e.ignore || ignore, depth: st.depth + 1, parent: s});
        queue.push([e.to, e.ignore || ignore]);
      }
    }
    this.graph = {states, order};
    return this.graph;
  }

  changed(){
    if(this.focus && !this.zones().some(z => z.id === this.focus)){ this.focus = null; this.dragAnywhere = false; }
    renderSide(); renderTree();
  }
  detach(){
    this.clearTimers(); this.stopVoice();
    this.app.ticker.remove(this.tick);
    // 标签不一定都挂在 labels 下（当前不可见的区域），统一从 zoneLabels 销毁，避免重复销毁
    this.labels.removeChildren();
    this.zoneLabels.forEach(t => t.destroy()); this.zoneLabels.clear();
    this.overlay.destroy(); this.labels.destroy();
    if(this.model._touchCtrl === this) this.model._touchCtrl = null;
    this.params = {};
  }
}

// motion3 曲线求值：0 线性 / 1 贝塞尔 / 2 阶梯 / 3 反阶梯
function evalCurve(s, t){
  let px = s[0], py = s[1], i = 2;
  if(t <= px) return py;
  while(i < s.length){
    const type = s[i];
    if(type === 1){
      const [c1x, c1y, c2x, c2y, x, y] = s.slice(i + 1, i + 7);
      if(t <= x){
        let lo = 0, hi = 1, u = .5;
        for(let k = 0; k < 20; k++){
          u = (lo + hi) / 2;
          const bx = (1 - u) ** 3 * px + 3 * (1 - u) ** 2 * u * c1x + 3 * (1 - u) * u * u * c2x + u ** 3 * x;
          if(bx < t) lo = u; else hi = u;
        }
        return (1 - u) ** 3 * py + 3 * (1 - u) ** 2 * u * c1y + 3 * (1 - u) * u * u * c2y + u ** 3 * y;
      }
      px = x; py = y; i += 7;
    }else{
      const x = s[i + 1], y = s[i + 2];
      if(t <= x){
        if(type === 2) return py;
        if(type === 3) return y;
        return py + (y - py) * (t - px) / ((x - px) || 1);
      }
      px = x; py = y; i += 3;
    }
  }
  return py;
}

/* ---------------------------------------------------------------- UI */
function showSub(text){
  const el = $('l2d-sub'); if(!el) return;
  el.textContent = text; el.classList.toggle('on', !!text);
}
function setStatus(text){ const el = $('l2d-status'); if(el) el.textContent = text; }

function renderBrowse(list){
  const c = ctx, groups = Object.keys(c.im.settings.motions || {});
  const PRIMARY = window.MOTION_PRIMARY || [];
  const cats = {main: [], idle: [], touch: [], other: []};
  groups.forEach(g => {
    if(PRIMARY.includes(g)) cats.main.push(g);
    else if(/^idle/i.test(g)) cats.idle.push(g);
    else if(/^touch/i.test(g)) cats.touch.push(g);
    else cats.other.push(g);
  });
  cats.main.sort((a, b) => PRIMARY.indexOf(a) - PRIMARY.indexOf(b));
  cats.idle.sort(natural); cats.touch.sort(natural); cats.other.sort(natural);
  const btn = g => `<button class="mbtn${c.hasVoice(g) ? ' voiced' : ''}" data-m="${esc(g)}" title="${esc(g)}${c.hasVoice(g) ? ' · 有语音' : ''}">${esc(g)}</button>`;
  list.innerHTML = [['主要', cats.main], ['IDLE', cats.idle], ['TOUCH', cats.touch], ['其他', cats.other]]
    .filter(([, a]) => a.length).map(([l, a]) => `<div class="mgroup">${l} · ${a.length}</div>${a.map(btn).join('')}`).join('');
  list.onclick = e => {
    const b = e.target.closest('.mbtn'); if(!b) return;
    list.querySelectorAll('.mbtn.on').forEach(x => x.classList.remove('on'));
    b.classList.add('on');
    c.browsePlay(b.dataset.m);
  };
}

function renderSide(){
  const c = ctx; if(!c || c.mode !== 'interact') return;
  if(!$('mi-zones')) return;
  const zs = c.zones();
  $('mi-idle').textContent = c.idle;
  $('mi-play').textContent = c.playing || '—';
  $('mi-ign').textContent = c.ignore.length ? c.ignore.join(', ') : '无';
  $('mi-zones').innerHTML = zs.length ? zs.map(z => {
    const a = c.zoneAction(z.id), drag = c.isDragZone(z.id), on = c.focus === z.id;
    return `<div class="mzone${c.hasVoice(a) ? ' voiced' : ''}${drag ? ' drag' : ''}${on ? ' focus' : ''}">
      <button class="mz-main" data-z="${esc(z.id)}" ${c.playing && !drag ? 'disabled' : ''} title="${drag ? '选中后在画面任意位置拖动' : '触发'}">
        ${esc(z.id.replace(/^Touch/, ''))}<small>${drag ? (on ? '已选中 · 在画面拖动' : '拖拽 · 点击选中') : esc(a || '切换')}</small></button>
      <button class="mz-pin" data-pin="${esc(z.id)}" title="${on ? '取消选中' : '选中并高亮（重叠时优先）'}">${on ? '◉' : '◎'}</button></div>`;
  }).join('') : '<div class="m-empty">当前没有可触区域</div>';
}

function edgeLabel(e){
  if(e.kind === 'drag') return '拖拽调节';
  if(e.kind === 'param') return '切换参数';
  if(e.kind === 'idle') return '直接切换姿态';
  return e.action;
}

/* ---- 交互步骤树：可缩放 / 拖动平移，点击执行 ---- */
const treeView = {s: 1, x: 0, y: 0};
function applyTree(){
  const inner = $('t-inner'); if(!inner) return;
  inner.style.transform = `translate(${treeView.x}px, ${treeView.y}px) scale(${treeView.s})`;
  $('t-zoom-v').textContent = Math.round(treeView.s * 100) + '%';
}
function zoomTree(f, cx, cy){
  const box = $('t-canvas'); if(!box) return;
  const r = box.getBoundingClientRect();
  if(cx === undefined){ cx = r.width / 2; cy = r.height / 2; }
  const s = Math.min(2, Math.max(0.25, treeView.s * f)), k = s / treeView.s;
  treeView.x = cx - (cx - treeView.x) * k; treeView.y = cy - (cy - treeView.y) * k; treeView.s = s;
  applyTree();
}
function fitTree(){
  const box = $('t-canvas'), inner = $('t-inner'); if(!box || !inner || !box.clientWidth) return;
  treeView.s = 1; treeView.x = 0; treeView.y = 0; applyTree();
  // 链条通常又长又深：按宽度适配（不低于 50%），纵向靠拖动/滚轮查看
  const s = Math.min(1, (box.clientWidth - 16) / inner.scrollWidth);
  treeView.s = Math.max(0.8, s); treeView.x = 8; treeView.y = 8; applyTree();
  centerCurrent();
}
function centerCurrent(){
  const box = $('t-canvas'), cur = box?.querySelector('.t-state.cur'); if(!cur) return;
  const b = box.getBoundingClientRect(), r = cur.getBoundingClientRect();
  if(r.top >= b.top && r.bottom <= b.bottom && r.left >= b.left && r.right <= b.right) return;
  treeView.x += b.left + b.width * .3 - r.left; treeView.y += b.top + b.height * .3 - r.top; applyTree();
}

function renderTree(){
  const c = ctx, root = $('t-inner');
  if(!c || !root || c.mode !== 'interact') return;
  if(!c.graph){ root.innerHTML = '<div class="t-empty">分析步骤中…</div>'; return; }
  const {states} = c.graph;
  const node = (sid, seen) => {
    const st = states.get(sid), cur = sid === c.idle;
    const order = st.edges.map((e, k) => [e, k]).sort(([a], [b]) =>
      (a.blocked - b.blocked) || ((a.to === sid) - (b.to === sid)) || a.zone.localeCompare(b.zone, undefined, {numeric: true}));
    const kids = order.map(([e, k]) => {
      const next = e.to !== sid && !e.blocked;
      const expand = next && states.get(e.to)?.parent === sid && !seen.has(e.to);
      const tail = e.blocked ? '<span class="t-tag">屏蔽</span>'
        : next && !expand ? `<button class="t-go" data-s="${e.to}" title="跳到步骤 ${e.to}">↪ 步骤 ${e.to}</button>` : '';
      return `<li class="${expand ? 'has' : 'leaf'}">
        <button class="t-edge${cur && !e.blocked ? ' avail' : ''}${e.blocked ? ' blocked' : ''}${e.voice ? ' voiced' : ''}${e.kind === 'drag' ? ' drag' : ''}" data-s="${sid}" data-k="${k}">
          <span class="z">${esc(e.zone.replace(/^Touch/, ''))}</span><span class="arr">→</span><span class="a">${esc(edgeLabel(e))}</span>${e.voice ? '<span class="v">♪</span>' : ''}
        </button>${tail}${expand ? node(e.to, new Set([...seen, e.to])) : ''}</li>`;
    }).join('');
    return `<ul class="t-tree"><li class="t-root"><button class="t-state${cur ? ' cur' : ''}" data-s="${sid}" title="跳到这一步">步骤 ${sid}<small>${esc(idleName(sid))}</small></button>
      ${kids ? `<ul>${kids}</ul>` : ''}</li></ul>`;
  };
  root.innerHTML = node(0, new Set([0]));
  $('t-info').textContent = `当前 步骤 ${c.idle} · 共 ${states.size} 步`;
  if(!c._treeFitted){ c._treeFitted = true; requestAnimationFrame(fitTree); }
  else requestAnimationFrame(centerCurrent);
}

function setupTreeCanvas(){
  const box = $('t-canvas');
  let drag = null, moved = false;
  box.addEventListener('wheel', e => {
    e.preventDefault();
    const r = box.getBoundingClientRect();
    zoomTree(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - r.left, e.clientY - r.top);
  }, {passive: false});
  box.addEventListener('pointerdown', e => {
    if(e.button !== 0) return;
    drag = {x: e.clientX, y: e.clientY, ox: treeView.x, oy: treeView.y}; moved = false;
  });
  box.addEventListener('pointermove', e => {
    if(!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if(!moved && Math.hypot(dx, dy) < 4) return;
    if(!moved){ moved = true; box.classList.add('panning'); }
    treeView.x = drag.ox + dx; treeView.y = drag.oy + dy; applyTree();
  });
  const end = () => { drag = null; box.classList.remove('panning'); };
  box.addEventListener('pointerup', end); box.addEventListener('pointerleave', end);
  box.addEventListener('click', e => { if(moved){ moved = false; return; } onTreeClick(e); });
  $('t-zin').onclick = () => zoomTree(1.2);
  $('t-zout').onclick = () => zoomTree(1 / 1.2);
  $('t-fit').onclick = fitTree;
}

async function onTreeClick(e){
  const c = ctx; if(!c) return;
  const go = e.target.closest('.t-go');
  if(go){ c.jump(+go.dataset.s); return; }
  const sb = e.target.closest('.t-state');
  if(sb){ c.jump(+sb.dataset.s); return; }
  const eb = e.target.closest('.t-edge');
  if(!eb || eb.classList.contains('blocked')) return;
  const sid = +eb.dataset.s, edge = c.graph.states.get(sid).edges[+eb.dataset.k];
  if(sid !== c.idle){ c.jump(sid); await new Promise(r => setTimeout(r, 120)); }
  if(edge.kind === 'drag'){ if(c.focus !== edge.zone) c.setFocus(edge.zone); return; }
  if(c.playing) c.playIdle();
  c.cool = 0;
  c.touch(edge.zone);
}

/* ---- 右侧抽屉 ---- */
// 宽度按模式分别记忆，左边缘拖拽调节
const DEF_W = {browse: 440, interact: 560};
function drawerW(mode){
  const saved = JSON.parse(localStorage.getItem(WIDTH_KEY) || '{}')[mode];
  return clampW(saved || DEF_W[mode] || 440);
}
function clampW(w){ return Math.round(Math.max(320, Math.min(w, window.innerWidth * 0.92))); }
function applyDrawerW(w){
  const d = $('motion-panel'); if(!d) return;
  d.style.width = w + 'px';
  document.documentElement.style.setProperty('--l2d-dw', w + 'px');
}
function setupResize(){
  const d = $('motion-panel'), h = d.querySelector('.d-resize');
  if(!h) return;
  h.addEventListener('pointerdown', e => {
    if(e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    h.setPointerCapture(e.pointerId);
    d.classList.add('resizing');
    const x0 = e.clientX, w0 = d.getBoundingClientRect().width;
    let raf = 0;
    const move = ev => {
      applyDrawerW(clampW(w0 + (x0 - ev.clientX)));
      if(!raf) raf = requestAnimationFrame(() => { raf = 0; fitStage(); });
    };
    const up = () => {
      h.removeEventListener('pointermove', move); h.removeEventListener('pointerup', up); h.removeEventListener('pointercancel', up);
      d.classList.remove('resizing');
      const all = JSON.parse(localStorage.getItem(WIDTH_KEY) || '{}');
      all[d.dataset.mode || 'browse'] = Math.round(d.getBoundingClientRect().width);
      localStorage.setItem(WIDTH_KEY, JSON.stringify(all));
      fitStage();
    };
    h.addEventListener('pointermove', move); h.addEventListener('pointerup', up); h.addEventListener('pointercancel', up);
  });
  // 双击把手恢复默认宽度
  h.addEventListener('dblclick', e => {
    e.stopPropagation();
    const all = JSON.parse(localStorage.getItem(WIDTH_KEY) || '{}');
    delete all[d.dataset.mode || 'browse']; localStorage.setItem(WIDTH_KEY, JSON.stringify(all));
    applyDrawerW(drawerW(d.dataset.mode || 'browse')); fitStage();
  });
}
function isOpen(){ return !!$('motion-panel')?.classList.contains('open'); }
function openDrawer(on){
  const d = $('motion-panel'); if(!d) return;
  d.classList.toggle('open', on);
  d.setAttribute('aria-hidden', on ? 'false' : 'true');
  document.querySelectorAll('#l2d-modes button').forEach(b => b.classList.toggle('on', !!ctx && b.dataset.mode === ctx.mode));
  setTimeout(() => { fitStage(); if(on && ctx?.mode === 'interact' && ctx._treeFitted === 'pending'){ ctx._treeFitted = true; fitTree(); } }, 280);
}

function setMode(mode){
  const c = ctx; if(!c) return;
  if(mode === 'interact' && !c.interactive) mode = 'browse';
  const changed = c.mode !== mode;
  c.mode = mode;
  $('motion-panel').dataset.mode = mode;
  applyDrawerW(drawerW(mode));
  $('m-browse').hidden = mode !== 'browse';
  $('m-interact').hidden = mode !== 'interact';
  $('m-title').textContent = mode === 'interact' ? '交互模式' : '浏览模式';
  $('m-sub').textContent = mode === 'interact' ? '复刻游戏内的分步触摸：点画面上的区域、下方按钮或步骤树推进' : '点击动作播放；带 ♪ 的会同时播放语音';
  $('l2d-hint-extra').textContent = mode === 'interact' ? ' · 点框选区域触发' : '';
  c.stopVoice(); c.clearTimers(); c.playing = null;
  if(mode === 'interact'){
    if(changed || !c._entered){ c._entered = true; c.reset(); }
    c.buildGraph().then(() => {
      if(ctx !== c) return;
      if(!isOpen()) c._treeFitted = 'pending';       // 抽屉没开时尺寸为 0，等打开再适配
      renderTree();
    });
  }else{
    c.focus = null;
    for(const k of Object.keys(c.params)) delete c.params[k];
    try{ c.model.motion('idle', 0, FORCE()); }catch(e){}
    setStatus('');
  }
  document.querySelectorAll('#l2d-modes button').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
  renderSide(); renderTree();
}

// 抽屉打开时把模型移到左侧可视区居中
function fitStage(){
  const c = ctx; if(!c) return;
  const W = c.app.renderer.width / (window.devicePixelRatio || 1), H = c.app.renderer.height / (window.devicePixelRatio || 1);
  const d = $('motion-panel');
  const dw = isOpen() ? d.getBoundingClientRect().width : 0;
  const availW = Math.max(200, W - (W > 760 ? dw : 0));
  const m = c.model;
  m.scale.set(1);
  const s = Math.min(availW / m.width, H / m.height) * 0.88;
  m.scale.set(s); m.anchor.set(0.5, 0.5); m.position.set(availW / 2, H / 2); m._baseScale = s;
}

async function build(model, info, app){
  detach();
  const panel = $('motion-panel');
  panel.innerHTML = '';
  if(!Object.keys(model.internalModel.settings.motions || {}).length) return;
  const data = await loadData(info.name);
  if(app.stage.children.indexOf(model) < 0) return;          // 加载期间已切走
  const c = ctx = new Ctrl(model, info, data, app);
  app.stage.addChild(c.overlay, c.labels);
  app.ticker.add(c.tick);
  const nMotions = Object.keys(c.im.settings.motions).length;
  const nVoice = Object.keys(c.im.settings.motions).filter(a => c.hasVoice(a)).length;
  panel.innerHTML = `
    <div class="d-resize" title="拖动调整宽度 · 双击恢复默认"><span class="grip"><i></i><i></i><i></i></span></div>
    <div class="d-head">
      <div><b id="m-title"></b><p id="m-sub"></p></div>
      <button class="d-close" id="m-close" title="收起 (Esc)">✕</button>
    </div>
    <div class="d-body">
      <div id="m-browse" class="m-grid"></div>
      <div id="m-interact" hidden>
        <section class="d-sec">
          <div class="mi-state">
            <span>当前步骤</span><b id="mi-idle">0</b>
            <span>播放中</span><b id="mi-play">—</b>
            <span>屏蔽动作</span><span id="mi-ign" class="muted">—</span>
          </div>
          <p class="mi-note">屏蔽动作：进入某一步后游戏不再响应的动作（如摸头、主界面台词），避免打断当前互动。重置后恢复。</p>
          <div class="mi-tools">
            <label class="m-switch"><input type="checkbox" id="mi-show" ${c.showZones ? 'checked' : ''}><span class="sw"></span>显示触摸区域</label>
            <button class="mi-reset" id="mi-reset">重置</button>
          </div>
        </section>
        <section class="d-sec">
          <div class="mgroup">可触摸区域<small>◎ 选中后高亮、重叠时优先；拖拽区域选中后在画面任意位置拖动</small></div>
          <div id="mi-zones" class="mi-zones"></div>
        </section>
        <section class="d-sec d-tree">
          <div class="t-head"><b>交互步骤</b><span id="t-info"></span>
            <span class="t-zoom"><button id="t-zout" title="缩小">−</button><span id="t-zoom-v">100%</span><button id="t-zin" title="放大">＋</button><button id="t-fit" title="适应窗口">⤢</button></span></div>
          <div class="t-legend"><i class="lg-a"></i>当前可触发 <i class="lg-v"></i>带语音 <i class="lg-b"></i>屏蔽 · 滚轮缩放，拖动平移</div>
          <div class="t-canvas" id="t-canvas"><div class="t-inner" id="t-inner"></div></div>
        </section>
      </div>
    </div>
    <div class="m-status" id="l2d-status"></div>`;
  $('l2d-mcount').textContent = nMotions;
  const ib = document.querySelector('#l2d-modes [data-mode=interact]');
  ib.disabled = !c.interactive;
  ib.title = c.interactive ? '复刻游戏内的分步触摸互动' : '该模型没有分步触摸互动';
  const vs = $('m-voice');
  vs.checked = c.voiceOn; vs.disabled = !nVoice;
  $('l2d-voice-sw').title = nVoice ? `${nVoice} 个动作有语音` : '该模型没有可用语音';
  vs.onchange = e => c.setVoice(e.target.checked);
  $('m-close').onclick = () => openDrawer(false);
  $('mi-show').onchange = e => { c.showZones = e.target.checked; localStorage.setItem(ZONE_KEY, c.showZones ? '1' : '0'); };
  $('mi-reset').onclick = () => c.reset();
  $('mi-zones').onclick = e => {
    const pin = e.target.closest('.mz-pin');
    if(pin){ c.setFocus(pin.dataset.pin); return; }
    const b = e.target.closest('.mz-main'); if(!b || b.disabled) return;
    if(c.isDragZone(b.dataset.z)) c.setFocus(b.dataset.z); else c.touch(b.dataset.z);
  };
  renderBrowse($('m-browse'));
  setupResize();
  setupTreeCanvas();
  setMode(c.mode);
  fitStage();
  try{
    const mm = c.im.motionManager;
    mm.off('motionFinish');
    mm.on('motionFinish', () => $('m-browse')?.querySelectorAll('.mbtn.on').forEach(x => x.classList.remove('on')));
  }catch(e){}
}

function detach(){
  if(ctx){ ctx.detach(); ctx = null; }
  openDrawer(false);
  showSub('');
}

/* ---- 舞台指针：交互模式下命中触摸区域时接管，其余交给平移 ---- */
function local(e){ const r = e.currentTarget.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
function pointerDown(e){
  const c = ctx;
  if(!c || c.mode !== 'interact' || e.button !== 0) return false;
  if(e.target.closest?.('.l2d-drawer')) return false;
  const z = c.hit(...local(e));
  if(!z) return false;
  if(c.isDragZone(z.id)){
    const r = c.ruleByZone.get(z.id);
    let v0; try{ v0 = c.paramTarget(r.parameter, c.core.getParameterValueById(r.parameter)); }catch(err){ v0 = 0; }
    c.drag = {r, x: e.clientX, y: e.clientY, v0};
    return true;
  }
  c.touch(z.id);
  return true;
}
function pointerMove(e){
  const c = ctx; if(!c) return false;
  if(c.drag){
    const {r, x, y, v0} = c.drag;
    let v = v0 + (r.offset_y ? -(e.clientY - y) / r.offset_y : 0) + (r.offset_x ? (e.clientX - x) / r.offset_x : 0);
    v = Math.max(r.range[0], Math.min(r.range[1], v));
    c.setParam(r.parameter, v, r.smooth);
    return true;
  }
  if(c.mode === 'interact' && !e.target.closest?.('.l2d-drawer')){
    const z = c.hit(...local(e));
    e.currentTarget.style.cursor = !z ? '' : c.isDragZone(z.id) ? (c.ruleByZone.get(z.id)?.offset_y ? 'ns-resize' : 'ew-resize') : 'pointer';
  }
  return false;
}
function pointerUp(){
  const c = ctx; if(!c || !c.drag) return;
  const r = c.drag.r, cur = c.paramTarget(r.parameter);
  const parts = r.parts_data?.parts;
  if(parts) c.setParam(r.parameter, parts.reduce((a, b) => Math.abs(b - cur) < Math.abs(a - cur) ? b : a), r.revert_smooth);
  c.drag = null;
}

document.addEventListener('DOMContentLoaded', () => {
  // 顶部模式按钮：切换模式并从右侧滑出抽屉；再点当前模式则收起
  $('l2d-modes')?.addEventListener('click', e => {
    const b = e.target.closest('button');
    if(!b || b.disabled || !ctx) return;
    if(ctx.mode === b.dataset.mode && isOpen()) openDrawer(false);
    else{ setMode(b.dataset.mode); openDrawer(true); }
  });
  document.addEventListener('keydown', e => { if(e.key === 'Escape' && isOpen()) openDrawer(false); });
  window.addEventListener('resize', () => { const d = $('motion-panel'); if(d?.dataset.mode) applyDrawerW(drawerW(d.dataset.mode)); setTimeout(fitStage, 50); });
});

window.L2DTouch = {ctx: () => ctx, build, detach, pointerDown, pointerMove, pointerUp, refit: fitStage,
  close: () => openDrawer(false), pause: () => ctx && ctx.stopVoice()};
})();
