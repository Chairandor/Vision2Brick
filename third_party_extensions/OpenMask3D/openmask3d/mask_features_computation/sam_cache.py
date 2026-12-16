"""Bounded reuse of SAM's deterministic image embeddings across instance prompts."""
from collections import OrderedDict


class SamViewCache:
    def __init__(self, predictor, max_views=32):
        self.predictor = predictor
        self.max_views = max_views
        self.views = OrderedDict()

    def set_image(self, view, image):
        if view not in self.views:
            self.predictor.set_image(image)
            self.views[view] = (self.predictor.features.detach(),
                                self.predictor.original_size, self.predictor.input_size)
            if len(self.views) > self.max_views:
                self.views.popitem(last=False)
        else:
            features, original_size, input_size = self.views[view]
            self.predictor.reset_image()
            self.predictor.features = features
            self.predictor.original_size = original_size
            self.predictor.input_size = input_size
            self.predictor.is_image_set = True
            self.views.move_to_end(view)
