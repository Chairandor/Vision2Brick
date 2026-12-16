"""Check real SAM prediction parity after restoring a cached earlier view."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

from openmask3d.mask_features_computation.sam_cache import SamViewCache
from openmask3d.mask_features_computation.utils import initialize_sam_model


def main():
    root = Path(__file__).resolve().parents[1]
    images = [np.asarray(Image.open(root / 'resources/custom_scenes/redwood/color' / f'{i}.jpg').convert('RGB'))
              for i in [0, 1]]
    predictor = initialize_sam_model('cuda:1', 'vit_h', str(root / 'resources/sam_vit_h_4b8939.pth'))
    points = np.array([[320., 240.], [330., 250.]])
    labels = np.ones(2)
    predictor.set_image(images[0])
    baseline = predictor.predict(point_coords=points, point_labels=labels, multimask_output=False)
    cache = SamViewCache(predictor)
    cache.set_image(0, images[0])
    cache.set_image(1, images[1])
    cache.set_image(0, images[0])
    restored = predictor.predict(point_coords=points, point_labels=labels, multimask_output=False)
    np.testing.assert_array_equal(baseline[0], restored[0])
    np.testing.assert_allclose(baseline[1], restored[1], atol=1e-5, rtol=1e-5)
    np.testing.assert_allclose(baseline[2], restored[2], atol=1e-5, rtol=1e-5)
    result = {'mask_equal': True, 'max_score_error': float(np.max(np.abs(baseline[1] - restored[1]))),
              'max_logit_error': float(np.max(np.abs(baseline[2] - restored[2]))), 'views_cached': len(cache.views)}
    (root / 'output/custom_scenes/sam_cache_validation.json').write_text(json.dumps(result, indent=2))
    print('SAM cached-view prediction parity:', result, flush=True)


if __name__ == '__main__':
    main()
