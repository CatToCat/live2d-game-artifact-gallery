/* 按需加载 Spine 运行时：4.0 / 4.1 两份共约 1 MB，第一次打开对应版本的模型时才下载。
 * 运行时把自己挂到全局 spine40 / spine41（见 shared/vendor/spine-player4.x.js 末尾）。
 * 用法：const rt = await loadSpineRuntime(skelBytes, '4.1')   // 第二个参数是清单里的版本，头部识别失败时兜底
 */
(() => {
const GLOBALS = { '4.0': 'spine40', '4.1': 'spine41' };
const pending = {};

function load(ver){
  const name = GLOBALS[ver];
  if(window[name]) return Promise.resolve(window[name]);
  return pending[ver] || (pending[ver] = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = `../../shared/vendor/spine-player${ver}.js`;
    s.onload = () => window[name] ? resolve(window[name]) : reject(new Error(`Spine ${ver} 运行时无效`));
    s.onerror = () => { delete pending[ver]; s.remove(); reject(new Error(`Spine ${ver} 运行时加载失败`)); };
    document.head.appendChild(s);
  }));
}

// skel 二进制头部带版本号（如 "4.1.23"）
function versionOf(buf, fallback){
  const head = new TextDecoder().decode(new Uint8Array(buf).slice(0, 16));
  if(/4\.0\.\d/.test(head)) return '4.0';
  if(/4\.1\.\d/.test(head)) return '4.1';
  return fallback === '4.0' ? '4.0' : '4.1';
}

window.loadSpineRuntime = (buf, fallback) => load(versionOf(buf, fallback));
})();
