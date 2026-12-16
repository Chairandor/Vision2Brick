"""Exercise scene switching, query highlights and downloads in Chromium."""
import json
import os
from pathlib import Path
import sys

os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', '/tmp/openmask3d_browsers')
sys.path.insert(0, '/tmp/openmask3d_web_qa')
from playwright.sync_api import sync_playwright


def main():
    root = Path(__file__).resolve().parents[1]
    destination = root/'output/web_demo'
    destination.mkdir(exist_ok=True, parents=True)
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=[
            '--no-sandbox', '--disable-dev-shm-usage', '--use-angle=swiftshader',
            '--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport={'width': 1440, 'height': 1080}, device_scale_factor=1)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto('http://127.0.0.1:8765', wait_until='networkidle')
        page.wait_for_selector('#viewer-loading[hidden]', state='attached', timeout=60000)
        assert page.locator('#scene-select option').count() == 6
        assert page.locator('#scene-select').input_value() == 'jackjack'
        assert page.locator('#viewer canvas').count() > 0
        catalog = page.request.get('http://127.0.0.1:8765/api/scenes').json()
        for info in catalog['scenes']:
            name = info['scene_id']
            page.locator('#scene-select').select_option(name)
            page.wait_for_function('!document.querySelector("#scene-select").disabled && document.querySelector("#viewer-loading").hidden')
            assert page.locator('#scene-title').inner_text() == info['title']
            assert page.locator('.result-card').count() == 0
            assert page.locator('#show-context').is_checked()
            assert page.locator('#download-instance').is_hidden()
            assert page.locator('#point-count').inner_text() == format(info['num_points'], ',')
            assert page.evaluate('document.querySelector("#viewer").data[0].x.length') == info['preview_points']
            assert all('scene=' + name in src for src in page.locator('#image-grid img').evaluate_all('(images) => images.map(image => image.src)'))
            prompt = info['prompts'][0]
            page.locator('#query').fill(prompt['label'])
            page.locator('#search').click()
            page.wait_for_function('document.querySelectorAll(".result-card").length === 3 && !document.querySelector("#focus").disabled && !document.querySelector("#search").disabled')
            assert prompt['query'] in page.locator('#query-status').inner_text()
            expected = json.loads((root/'output/custom_scenes'/name/'results.json').read_text())
            query = next(query for query in expected['queries'] if query['query'] == prompt['query'])
            assert page.locator('.result-card.active').get_attribute('data-id') == str(query['matches'][0]['instance_id'])
            assert 'scene=' + name in page.locator('#download-instance').get_attribute('href')
            page.locator('#focus').click()
            page.wait_for_function('!document.querySelector("#show-context").checked')
            page.locator('.result-card').nth(1).click()
            page.wait_for_function('!document.querySelector("#focus").disabled')
            page.locator('#reset-camera').click()
            page.wait_for_function('document.querySelector("#show-context").checked')
            if name in ['jackjack', 'lounge', 'lion']:
                page.screenshot(path=str(destination/('web_' + name + '.png')), full_page=True)
            print(name, 'scene switch, Chinese query, scoped images, highlights and focus/reset passed', flush=True)
        with page.expect_download() as download_info:
            page.locator('#download-instance').click()
        assert download_info.value.suggested_filename.startswith('redwood_instance_')
        with page.expect_download() as json_download:
            page.locator('#save-json').click()
        assert json_download.value.suggested_filename == 'redwood-query.json'
        page.reload(wait_until='networkidle')
        page.wait_for_selector('#viewer-loading[hidden]', state='attached', timeout=60000)
        assert page.locator('#scene-select').input_value() == 'redwood'
        page.set_viewport_size({'width': 390, 'height': 844})
        page.wait_for_function('Math.abs(document.querySelector("#viewer")._fullLayout.width - document.querySelector("#viewer").clientWidth) < 2')
        page.screenshot(path=str(destination/'web_multi_scene_mobile.png'), full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        assert not errors, errors
        print('All six scenes passed browser checks; PLY/JSON downloads, refresh and mobile layout passed.')
        browser.close()


if __name__ == '__main__':
    main()
