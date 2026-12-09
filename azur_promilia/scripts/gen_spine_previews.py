"""Render local Spine models into WebP card previews using the gallery's player."""

import argparse
import base64
import io
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from PIL import Image
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'azur_promilia' / 'data'

CAPTURE = """() => {
  const player = activePlayer;
  const state = player.animationState;
  const animations = state.data.skeletonData.animations.map(a => a.name);
  const initial = state.getCurrent(0)?.animation.name;
  const candidates = [initial, ...animations.filter(name => name !== initial)].slice(0, 5);
  const scan = document.createElement('canvas');
  scan.width = 64; scan.height = 72;
  const ctx = scan.getContext('2d', {willReadFrequently:true});
  player.speed = 0;
  player.play();
  let best = null;
  for (const motion of candidates) {
    if (motion) {
      player.skeleton.setToSetupPose();
      state.clearTracks();
      player.setAnimation(motion, false);
    }
    player.previousViewport = null;
    const entry = state.getCurrent(0);
    for (const fraction of [0.25, 0.5, 0.75]) {
      if (entry) entry.trackTime = entry.animation.duration * fraction;
      player.drawFrame(false);
      ctx.clearRect(0, 0, scan.width, scan.height);
      ctx.drawImage(player.canvas, 0, 0, scan.width, scan.height);
      const pixels = ctx.getImageData(0, 0, scan.width, scan.height).data;
      let area = 0;
      for (let i = 3; i < pixels.length; i += 4) if (pixels[i] > 32) area++;
      if (area > (best?.area || 0)) best = {area, motion, frame:player.canvas.toDataURL()};
      if (area > 90 || !entry) break;
    }
    if (best?.area > 90) break;
  }
  return best;
}"""


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def save_preview(model, captured):
    raw = base64.b64decode(captured['frame'].split(',', 1)[1])
    with Image.open(io.BytesIO(raw)) as image:
        bounds = image.getchannel('A').point(lambda alpha: 255 if alpha > 24 else 0).getbbox()
        if bounds is None:
            raise ValueError('empty frame')
        left, top, right, bottom = bounds
        thumbnail = image.crop((max(0, left - 6), max(0, top - 6),
                                min(image.width, right + 6), min(image.height, bottom + 6)))
        thumbnail.thumbnail((360, 450), Image.Resampling.LANCZOS)
        file = f"{model['directory']}/{model['bundle']}.webp"
        target = DATA / 'thumbs' / file
        target.parent.mkdir(parents=True, exist_ok=True)
        thumbnail.save(target, 'WEBP', quality=86)
    return {'file': file, 'motion': captured['motion'], 'bundle': model['bundle']}


def write_index(index, previews):
    temporary = index.with_suffix('.json.tmp')
    temporary.write_text(json.dumps({'items': previews}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(index)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force', action='store_true', help='Regenerate existing previews')
    parser.add_argument('stems', nargs='*', help='Only render these model stems')
    args = parser.parse_args()
    manifest = DATA / 'spine_manifest.json'
    if not manifest.is_file():
        parser.error('Run extract_spine.py first: spine_manifest.json is missing')
    models = json.loads(manifest.read_text(encoding='utf-8'))['items']
    index = DATA / 'spine_previews.json'
    previous = json.loads(index.read_text(encoding='utf-8'))['items'] if index.is_file() else {}
    previews = {}
    pending = []
    for model in models:
        entry = previous.get(model['directory'])
        valid = entry and entry['bundle'] == model['bundle'] and (DATA / 'thumbs' / entry['file']).is_file()
        if valid:
            previews[model['directory']] = entry
        if (not args.stems or model['stem'] in args.stems) and (args.force or not valid):
            pending.append(model)

    failures = 0
    if pending:
        with ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=ROOT)) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as playwright:
                    with playwright.chromium.launch(args=['--enable-unsafe-swiftshader']) as browser:
                        page = browser.new_page(viewport={'width': 840, 'height': 780})
                        # The gallery's full-resolution art is not needed for capture
                        # and can compete with large Spine files for bandwidth.
                        page.route('**/data/paintings/**', lambda route: route.abort())
                        page.goto(f'http://127.0.0.1:{server.server_port}/azur_promilia/viewer/')
                        for model in pending:
                            try:
                                page.evaluate('model => openSpine(model)', model)
                                page.wait_for_function('''() => !motionPlay.disabled ||
                                    motionStatus.textContent.startsWith('加载失败')''', timeout=60000)
                                if page.locator('#motion-play').is_disabled():
                                    raise ValueError(page.locator('#motion-status').inner_text())
                                captured = page.evaluate(CAPTURE)
                                if not captured:
                                    raise ValueError('empty frame')
                                previews[model['directory']] = save_preview(model, captured)
                                write_index(index, previews)
                                print(f"OK   {model['directory']} ({captured['motion'] or 'setup pose'})", flush=True)
                            except Exception as error:
                                failures += 1
                                print(f"FAIL {model['directory']}: {error}", flush=True)
                            finally:
                                # The dialog's close event runs asynchronously and disposes
                                # the player. Wait for it before opening the next model.
                                page.evaluate('''() => spineDialog.open ? new Promise(resolve => {
                                    spineDialog.addEventListener('close', resolve, {once:true});
                                    spineDialog.close();
                                }) : disposeSpine()''')
            finally:
                server.shutdown()
                worker.join()

    write_index(index, previews)
    print(f'{len(previews)}/{len(models)} previews available; {failures} failures')
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
