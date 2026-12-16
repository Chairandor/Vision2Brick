"""Check real native OBJ bundles in a file:// offline browser viewer."""
import json
import os
from pathlib import Path
import sys
import time

os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', '/tmp/openmask3d_browsers')
sys.path.insert(0, '/tmp/openmask3d_web_qa')
from playwright.sync_api import sync_playwright


def wait_state(page, predicate):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        state = page.evaluate('window.viewerState')
        if state and predicate(state):
            return state
        if state and state.get('error'):
            raise AssertionError(state)
        page.wait_for_timeout(100)
    raise AssertionError(page.locator('#status').inner_text())


def main():
    root = Path(__file__).resolve().parents[1]
    folder = root / 'output/exports/jackjack_dense_doll/completion'
    errors, remote = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=[
            '--no-sandbox', '--disable-dev-shm-usage', '--use-angle=swiftshader',
            '--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport={'width': 1300, 'height': 900})
        page.on('pageerror', lambda error: errors.append(str(error)))

        def reject_network(route):
            remote.append(route.request.url)
            route.abort()

        page.route('http://**/*', reject_network)
        page.route('https://**/*', reject_network)
        page.goto((folder / 'obj_texture_viewer.html').as_uri())
        wait_state(page, lambda s: s['ready'])
        result = []
        for name, stem in [('meshlab_vertex', 'jackjack_meshlab'),
                           ('openmvs_photo_4x', 'jackjack_openmvs'),
                           ('meshlab_studio_opaque', 'meshlab')]:
            files = [str(f) for f in (folder / name).iterdir() if f.name.startswith(stem)
                     and f.suffix in ['.obj', '.mtl', '.png', '.jpg']]
            page.locator('#files').set_input_files(files)
            state = wait_state(page, lambda s: s['loaded'] and s['model'] == stem + '.obj')
            assert state['triangles'] == 220394 and state['texturedMeshes'] == 1
            assert not state['missing']
            page.wait_for_timeout(500)
            page.screenshot(path=str(folder / (name + '_browser_preview.png')))
            page.locator('#mode').select_option('original')
            page.wait_for_timeout(300)
            if name == 'meshlab_studio_opaque':
                assert state['transparentMaterials'] == 0
                opacity = page.evaluate('''() => {
                    const values=[]; current.traverse(o => {
                        if(o.isMesh)for(const m of original.get(o))values.push(m.opacity);
                    }); return values;
                }''')
                assert all(value == 1 for value in opacity), opacity
                page.screenshot(path=str(folder / 'meshlab_studio_opaque_original_material.png'))
            page.locator('#mode').select_option('texture')
            page.locator('#back').click()
            page.wait_for_timeout(100)
            result.append(state)
            print(name, json.dumps(state), flush=True)
        # A missing image must be reported, not silently presented as valid texture.
        page.locator('#files').set_input_files([
            str(folder / 'meshlab_vertex/jackjack_meshlab.obj'),
            str(folder / 'meshlab_vertex/jackjack_meshlab.obj.mtl')])
        wait_state(page, lambda s: s['loaded'] and bool(s['missing']))
        assert 'jackjack_meshlab.png' in page.evaluate('window.viewerState.missing')
        assert not errors, errors
        assert not remote, remote
        (folder / 'offline_viewer_validation.json').write_text(json.dumps({
            'file_protocol': True, 'network_requests': remote, 'browser_errors': errors,
            'models': result, 'missing_image_reported': True}, indent=2))
        browser.close()
    print('Offline OBJ textures, missing-image feedback, mode and camera controls passed.')


if __name__ == '__main__':
    main()
