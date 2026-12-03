"""My House shows the moon on a night background and the sun on every other
(techdeck/ui/widgets/garden_scene.py, NIGHT_BACKGROUNDS)."""
import pytest

from techdeck.ui import emporium_catalog
from techdeck.ui.widgets import garden_scene as gs

NIGHT_IDS = {"bg_starry_night", "bg_fireworks"}
BACKGROUNDS = {c["id"]: c["sprite"] for c in emporium_catalog.CATALOG
               if c["kind"] == "background"}


class _Settings:
    TREE_STAGES = 5

    def __init__(self, background):
        self.background = background

    def is_unlocked(self, item_id):
        return item_id in ("deco_sun", "deco_moon")

    def get_tree_stage(self):
        return 5

    def get_equipped_background(self):
        return self.background


@pytest.fixture
def in_the_sky(qapp, destroy_qt):
    """Which of the sun and the moon the house puts up on a background."""
    made = []

    def go(background):
        scene = gs.GardenScene(settings=_Settings(background))
        made.append(scene)
        return {rec["id"] for rec in scene._furniture + scene._furniture_ext}

    yield go
    destroy_qt(*made)


@pytest.mark.parametrize("bg_id", sorted(BACKGROUNDS))
def test_the_moon_is_out_only_on_a_night_background(in_the_sky, bg_id):
    expected = "deco_moon" if bg_id in NIGHT_IDS else "deco_sun"
    assert in_the_sky(BACKGROUNDS[bg_id]) == {expected}
