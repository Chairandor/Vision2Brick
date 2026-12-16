"""Check all six scene queries and scoped assets over real HTTP."""
import argparse
import json
from pathlib import Path

import requests


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default='http://127.0.0.1:8765')
    args = parser.parse_args()
    session = requests.Session()
    session.trust_env = False
    base = args.url.rstrip('/')
    root = Path(__file__).resolve().parents[1]

    def get(path, **kwargs):
        response = session.get(base + path, timeout=60, **kwargs)
        response.raise_for_status()
        return response

    health = get('/api/health').json()
    assert health['status'] == 'ready' and health['scene_count'] == 6
    catalog = get('/api/scenes').json()
    assert catalog['default_scene'] == 'jackjack'
    assert {item['scene_id'] for item in catalog['scenes']} == {
        'lion', 'jackjack', 'jackjack_dense', 'lounge', 'fountain', 'redwood'}
    for path in ['/', '/static/style.css', '/static/app.js', '/static/plotly.min.js']:
        assert get(path).content
    checks = []
    for info in catalog['scenes']:
        name = info['scene_id']
        scene = get('/api/scene', params={'scene': name}).json()
        assert scene['scene_id'] == name
        assert len(scene['positions']) == len(scene['colors']) == info['preview_points']
        for frame in info['frames']:
            assert get('/api/frames/%d.jpg' % frame, params={'scene': name}).headers['Content-Type'].startswith('image/jpeg')
        prompt = info['prompts'][0]
        payload = {'query': prompt['query'], 'top_k': 3, 'scene_id': name}
        response = session.post(base + '/api/query', json=payload, timeout=30)
        response.raise_for_status()
        result = response.json()
        assert result['scene_id'] == name and len(result['matches']) == 3
        report = json.loads((root/'output/custom_scenes'/name/'results.json').read_text())
        expected = next(query for query in report['queries'] if query['query'] == prompt['query'])
        # Batched and individual CLIP FP16 text encodes can swap near ties.
        expected_scores = {match['instance_id']: match['similarity'] for match in expected['matches']}
        assert {match['instance_id'] for match in result['matches']} == set(expected_scores), name
        assert all(abs(match['similarity'] - expected_scores[match['instance_id']]) < 1e-4 for match in result['matches']), name
        payload['query'] = prompt['label']
        response = session.post(base + '/api/query', json=payload, timeout=30)
        response.raise_for_status()
        chinese = response.json()
        assert chinese['encoded_query'] == prompt['query'] and chinese['cached']
        assert chinese['matches'] == result['matches']
        match = result['matches'][0]
        preview = get(match['preview_url']).json()
        assert len(preview['positions']) == min(match['num_points'], 20000)
        download = get(match['download_url'])
        header, contents = download.content.split(b'end_header\n', 1)
        assert ('element vertex %d' % match['num_points']).encode() in header
        assert len(contents) == match['num_points'] * 15
        assert name + '_instance_' in download.headers['Content-Disposition']
        for crop in match['crops']:
            assert 'scene=' + name in crop and get(crop).content
        row = {'scene': name, 'points': info['num_points'], 'first_instance': match['instance_id'],
               'query': prompt['query'], 'status': 'passed'}
        checks.append(row)
        print(json.dumps(row), flush=True)
    assert get('/api/health').json()['scene_id'] == 'jackjack'
    assert session.get(base+'/api/scene?scene=unknown', timeout=10).status_code == 404
    (root/'output/web_demo/multi_scene_http_checks.json').write_text(json.dumps(checks, indent=2))
    print('All six GPU queries match batch candidate sets and scores within 1e-4; scene geometry, scoped frames/crops, Chinese aliases and PLY downloads passed.')


if __name__ == '__main__':
    main()
