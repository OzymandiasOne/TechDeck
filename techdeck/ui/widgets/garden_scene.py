"""
My House — the Garden scene.

A recreation of UFO 50's "The Garden" pet/home screen, built entirely from the
ripped sprites vendored under assets/garden/ (sPet_* PNGs). The player's house +
yard; clicking the house "pulls away" the front facade to reveal the cutaway
interior, which the player slowly furnishes with items bought at Woogy's.

Rendering model
---------------
The original runs on a fixed 384x216 pixel canvas, so we compose every layer at
that NATIVE resolution into a small buffer, then blit the buffer once, scaled by
an INTEGER factor with nearest-neighbour (no smoothing) so it stays pixel-crisp
at any window size. Letterboxed + centred in whatever space the tab gives us.

Layers (back -> front):
    BG_0            yard + EMPTY house interior (floors/rooms/stairs baked in)
    tree            6-frame idle sway, standing in the left yard
    furniture       data-driven sprites placed into the interior rooms
    HouseFG_0       the closed front facade; lifts up + fades on "open"

Furniture placement is a plain data table (FURNITURE) in native pixel coords —
first-pass estimates, easy to nudge. Later this becomes owned-item driven (buy a
couch at Woogy's -> it appears in a room here).
"""

import math
import random
import sys
from pathlib import Path

from PySide6.QtWidgets import QWidget, QSizePolicy
from PySide6.QtCore import Qt, QRect, QTimer, QPoint
from PySide6.QtGui import QPainter, QPixmap, QColor, QPolygon

from techdeck.ui.sprite_font import font as _sf
from techdeck.core.audio_manager import (
    get_audio_manager, SOUND_PET_DOOR_OPEN, SOUND_PET_DOOR_CLOSE, SOUND_PET_VOICE,
    SOUND_UI_FILTER, SOUND_PET_SPLASH, SOUND_PET_EAT, SOUND_PET_WATER,
    SOUND_PET_JUMP, SOUND_PET_FISH, SOUND_PET_TV, SOUND_PET_DESK, SOUND_PET_GUITAR,
    SOUND_PET_FRIDGE, SOUND_PET_BOOK, SOUND_PET_COOK, SOUND_PET_SLEEP,
)


# Native UFO50 canvas the whole scene is authored against.
NATIVE_W, NATIVE_H = 384, 216

# The diorama (land + house + sun/moon) is drawn this much larger than the integer
# wallpaper scale, to fill more of the window. The wallpaper tiling is unaffected.
DIORAMA_ZOOM = 1.12

# House facade bounding box in native coords (the clickable "front" — the right
# portion of the canvas; the left half is transparent yard). Used for hit-test.
HOUSE_RECT = QRect(184, 6, 200, 204)

# How far (native px) the facade lifts when opened — fully off the top edge.
FACADE_LIFT = 216

# Tree stands in the left yard; its base rests near the fence line. The 6 tree
# sprites are a GROWTH sequence (0 = unplanted/empty, 5 = full grown), not a sway
# loop — so we draw a single stage. Default to full grown; later this stage can
# track house progression so the tree visibly grows as the player invests.
TREE_POS = (16, 7)
TREE_STAGE_FULL = 5

# Per-stage tree placement (native top-left), so every growth stage shares the
# same root point as it grows in place. Seeded by aligning each sprite's base;
# fine-tune in the placer's Tree view.
TREE_PLACEMENT = {1: (26, -12), 2: (30, -13), 3: (28, -6), 4: (28, -7), 5: (26, -8)}

# Backgrounds that read as night — the moon shows instead of the sun.
NIGHT_BACKGROUNDS = {"sLibraryBG_7.png",    # Starry Night
                     "sLibraryBG_8.png"}    # Fireworks

# Where each owned furniture item sits in the house, keyed by its Emporium
# catalog id -> (native_x, native_y) top-left. Bought items appear at their spot;
# unowned ones are absent. First-pass coords (floors: attic ~y70, upper ~y86,
# middle ~y124, ground ~y160) — tune visually.
PLACEMENT = {
    # Native (x,y) top-left per item, dialed in with tools/furniture_placer.py.
    # --- Interior (drawn behind the facade; revealed when the house opens) ---
    "deco_trophy":    (240, 24),
    "deco_chest":     (209, 16),
    "deco_boxes":     (288, 32),
    "deco_cobweb":    (288, 16),
    "deco_trapdoor":  (256, 16),
    "deco_toilet":    (192, 48),
    "deco_tub":       (225, 48),
    "deco_bed":       (257, 47),
    "deco_lamp":      (288, 48),
    "deco_mirror":    (304, 48),
    "deco_telescope": (320, 48),
    "deco_bike":      (225, 24),
    "deco_phone":     (191, 95),
    "deco_desk":      (224, 96),
    "deco_computer":  (256, 96),
    "deco_calendar":  (208, 80),
    "deco_tv":        (288, 96),
    "deco_guitar":    (320, 96),
    "deco_fridge":    (209, 128),
    "deco_stove":     (224, 128),
    "deco_blender":   (224, 128),
    "deco_painting":  (257, 128),
    "deco_books":     (288, 128),
    "deco_plant":     (305, 128),
    "deco_couch":     (256, 144),
    "deco_rug":       (256, 144),
    "deco_hatrack":   (320, 136),
    # --- Exterior (drawn in FRONT of the facade; always visible — yard/roof) ---
    "deco_satellite": (312, 10),
    "deco_bird":      (286, 11),
    "deco_butterfly": (176, 170),
    "deco_flower":    (32, 129),
    "deco_cattails":  (0, 160),
    "deco_watercan":  (200, 163),
    "deco_picnic":    (63, 166),
    "deco_hottub":    (145, 174),
    "deco_gardenplot": (320, 176),
    "deco_lilypad":   (16, 176),
    "deco_jumprope":  (227, 179),
    "deco_anthill":   (256, 192),
    "deco_easel":     (42, 148),
    "deco_sun":       (10, 8),
    "deco_moon":      (9, 8),
    "deco_owl":       (50, 16),
    "deco_monkey":    (34, 86),
}

# Items that live OUTSIDE the house: drawn in front of the facade (so they show
# on the closed house too) and placed in the placer's exterior view, often
# relative to the tree/hedge/roof.
EXTERIOR = {
    "deco_satellite", "deco_bird", "deco_butterfly", "deco_flower", "deco_cattails",
    "deco_watercan", "deco_picnic", "deco_hottub", "deco_gardenplot", "deco_lilypad",
    "deco_jumprope", "deco_anthill", "deco_easel", "deco_sun", "deco_moon",
    "deco_owl", "deco_monkey",
}

# Items whose multi-frame sprite loops as a slow ambient animation (timer-driven).
AMBIENT_ANIM = {
    "deco_sun", "deco_owl", "deco_monkey", "deco_anthill", "deco_lilypad",
}

# Items with a hand-authored animation clip — an EXPLICIT, ordered frame list
# rather than a plain sPet_X_0.png.._N.png run (the source rip interleaves
# unrelated states, so we cherry-pick the frames that form the clip). The first
# frame is the item's default/catalog still, so the static and animated forms
# register identically. Trigger is orthogonal: a clip plays on the ambient timer
# if the item is in AMBIENT_ANIM (e.g. the lily-pad frog), otherwise it's
# BUDDY-TRIGGERED — playing while Buddy performs his interaction there (the item
# is otherwise drawn as its still frame 0). Tuned/previewed with
# tools/item_anim_placer.py.
ITEM_ANIM_FRAMES = {
    # Chest lid swinging open: closed still -> lid rising -> fully open.
    "deco_chest": [
        "sPet_ItemTrunk_0.png",
        "sPet_ItemTrunkOn_6.png",
        "sPet_ItemTrunkOn_7.png",
        "sPet_ItemTrunkOn_8.png",
        "sPet_ItemTrunkOn_9.png",
    ],
    # Bathtub filling: empty still -> water frames cycling.
    "deco_tub": [
        "sPet_ItemTub_0.png",
        "sPet_ItemTubOn_0.png",
        "sPet_ItemTubOn_1.png",
    ],
    # TV turning on: dark screen still -> lit screen frames flickering.
    "deco_tv": [
        "sPet_ItemTV_0.png",
        "sPet_ItemTVOn_0.png",
        "sPet_ItemTVOn_1.png",
    ],
    # Stove turning on: cold still -> burner-lit frames flickering.
    "deco_stove": [
        "sPet_ItemStove_0.png",
        "sPet_ItemStoveOn_0.png",
        "sPet_ItemStoveOn_1.png",
    ],
    # Telescope skyward zoom. The On frames live on a BIGGER 64x80 canvas than the
    # 16x32 still (the zoom balloons up-and-right while the foot stays put), so the
    # clip is drawn at ITEM_ANIM_PLACEMENT, not the item's PLACEMENT. Played as a
    # ping-pong (see ITEM_ANIM_PINGPONG) then settling back to the still.
    "deco_telescope": [
        "sPet_ItemTelescopeOn_0.png",
        "sPet_ItemTelescopeOn_1.png",
        "sPet_ItemTelescopeOn_2.png",
        "sPet_ItemTelescopeOn_3.png",
        "sPet_ItemTelescopeOn_4.png",
    ],
    # Lily pad frog hopping off: frog sitting -> leap -> ripples settling on the
    # empty pad. (The item's ambient idle is a separate Lily_0<->Lily_1 bob in
    # AMBIENT_ANIM; this triggered clip is the frog leaving the water.)
    "deco_lilypad": [
        "sPet_ItemLily_0.png",
        "sPet_ItemLily_1.png",
        "sPet_ItemLilyHop_3.png",
        "sPet_ItemLilyHop_4.png",
        "sPet_ItemLilyHop_5.png",
        "sPet_ItemLilyHop_6.png",
        "sPet_ItemLilyHop_7.png",
        "sPet_ItemLilyHop_8.png",
        "sPet_ItemLilyHop_9.png",
    ],
    # Pink "Lx" computer booting: dark screen still -> lit screen frames.
    "deco_computer": [
        "sPet_ItemLx_0.png",
        "sPet_ItemLxOn_0.png",
        "sPet_ItemLxOn_1.png",
    ],
    # Desk computer booting: dark screen still -> lit screen frames.
    "deco_desk": [
        "sPet_ItemDesk_0.png",
        "sPet_ItemDeskOn_0.png",
        "sPet_ItemDeskOn_1.png",
    ],
    # Fridge opening: closed door still -> open (lit interior).
    "deco_fridge": [
        "sPet_ItemFridge_0.png",
        "sPet_ItemFridgeOn_0.png",
    ],
    # Blender running: still -> blades whirring frames.
    "deco_blender": [
        "sPet_ItemBlender_0.png",
        "sPet_ItemBlenderOn_0.png",
        "sPet_ItemBlenderOn_1.png",
        "sPet_ItemBlenderOn_2.png",
        "sPet_ItemBlenderOn_3.png",
    ],
}

# Clip-origin override (native top-left) for items whose animation canvas differs
# from the base sprite, so the moving frames register against the still. Absent
# items default to the item's PLACEMENT. Dialed in with tools/item_anim_placer.py.
ITEM_ANIM_PLACEMENT = {
    "deco_telescope": (320, 0),
}

# Clips that play forward then back to the first frame (0 1 2 3 4 3 2 1 0) instead
# of looping, then revert to the still.
ITEM_ANIM_PINGPONG = {"deco_telescope"}

# Ping-pong clips that DWELL on their last (apex) frame this many seconds before
# reversing — e.g. the telescope holds the fully-zoomed view a beat before pulling
# back out. Absent ping-pong clips reverse immediately.
ITEM_ANIM_PEAK_HOLD_S = {"deco_telescope": 2.5}

# Clips that take over the view — the camera zooms/centres on Buddy while the clip
# plays (handled at scene render time, not by the placer). Not yet wired in-scene.
ITEM_ANIM_CENTER = {"deco_telescope"}

# Triggered-clip playback style. HOLD items play frames 0..N-1 once and stay on the
# last frame (a lid/door that opens and stays open); every other clip LOOPs its
# "on" frames (1..N-1) while Buddy uses it. Either way it reverts to the still
# (frame 0) when he leaves.
ITEM_ANIM_HOLD = {"deco_chest", "deco_fridge"}
ITEM_ANIM_FRAME_MS = 150       # ms per frame while a Buddy-triggered item clip plays

# Lily-pad frog: it sits idle on the pad and hops off (to the empty pad) at most
# ONCE per visit, after a long random wait — so the hop is a rare surprise, not a
# constant loop. Once gone it stays gone until the user navigates away and back
# (showEvent resets it). Frame layout of the deco_lilypad clip: 0 = sitting still
# (idle), FROG_HOP_START.. = leap -> ripples -> empty pad (last frame held).
FROG_HOP_START = 1             # first hop frame (frog leaps from its sitting pose)
FROG_HOP_MS = 120              # ms/frame for the leap + ripples (snappy)
FROG_HOP_DELAY_S = (20.0, 60.0)  # random idle wait before the single hop

# The Ghost (deco_ghost): he has no spot of his own - he HAUNTS THE HOUSE, and the
# BOOKSHELF is his way in. While the house is open, every so often:
#   1. the shelf slides to the RIGHT and reveals a HIDDEN PASSAGE - a black opening
#      exactly where the shelf's own black shadow was;
#   2. he fades in out of that dark and bobs there a beat, looking at you;
#   3. he floats out to the left, and the shelf slides shut behind him;
#   4. he ROAMS: fades out, then reappears on two or three OTHER floors, drifting
#      along each before fading away again (never the same haunt twice);
#   5. last he fades in on the shelf's own floor, drifts over to stand IN FRONT of
#      the closed shelf, and fades out there - the shelf does not open again.
#
# The passage is its own sprite (assets/sprites/house_passage.tdart), the size
# of the black shadow inside the bookshelf sprite (16x26 - the shelf's bottom 6
# rows are floorboards). It sits directly under that shadow and NEVER moves, so
# at rest it is invisible and the shelf simply uncovers it. Without it the shelf
# just slid off bare wall and seemed to vanish rather than reveal anything (his
# call). Repaint the sprite to put something IN the passage (stairs, a door...).
#
# His art is ONE small hand-drawn sprite (assets/sprites/house_ghost.tdart). The
# ripped 24-frame clip (sPet_ItemGhostAppear_N) turned out to be a single 13x22
# ghost merely translated and clipped - and he read as far too big for the room,
# so he was redrawn ~25% smaller (10x17). Redrawn, not resampled: nearest-
# neighbour squared off his dome and wrecked the droopy eyes, and smooth scaling
# blurred him. The clip's frame 12 is still the STORE picture.
GHOST_ITEM = "deco_ghost"
GHOST_HOST = "deco_books"
GHOST_SPRITE = "house_ghost.tdart"
GHOST_PASSAGE_SPRITE = "house_passage.tdart"
GHOST_SHELF_SLIDE = 16          # px the bookshelf travels (positive = right)
GHOST_SLIDE_S = 0.8             # seconds for the shelf to slide, each way
# He appears out of the dark in a few hard opacity steps (pixel art does not
# cross-fade smoothly); the last value is how solid he ever gets.
GHOST_FADE = (0.0, 0.15, 0.32, 0.50, 0.68, 0.88)
GHOST_FADE_STEP_MS = 210        # ms per step, in and out (~1 s a fade: unhurried)
GHOST_HOLD_S = 2.4              # fully there, he lingers in the passage, looking at you
GHOST_BOB_PX = 1                # he bobs UP this much in the passage (never down:
                                # his bottom rests on the passage's bottom)
# PACING (his call: "the full loop is quick... let him rest in spots a little
# longer, just floating in place"). At every stop he SETTLES - hovers where he
# faded in - before drifting, and RESTS - hovers where he arrives - before fading.
# Most of a haunt is him hanging in the air, bobbing, not travelling.
GHOST_DRIFT_SPEED = (8.0, 12.0)      # px/s while he floats - unhurried
GHOST_SETTLE_S = (1.2, 2.2)          # floating in place after he fades in, before he moves
GHOST_REST_S = (3.0, 5.0)            # floating in place where he arrives, before he fades
GHOST_LEAVE_PX = (34.0, 48.0)        # how far left he floats out of the passage
GHOST_CLEAR_PX = 7.0                 # ...the shelf starts to shut once he is this far out
GHOST_VISITS = (2, 3)                # how many OTHER floors he turns up on
GHOST_VISIT_DRIFT_PX = (28.0, 60.0)  # how far he drifts along each
GHOST_HOVER_PX = (3, 7)              # how high off a floor he floats
# Floors whose usable width is narrower than HOUSE_FLOORS says. The attic sits
# under a SLOPED roof: out at the eaves there is no headroom and he would poke
# through it, so he keeps to the span the attic furniture proves is indoors.
GHOST_FLOOR_X = {3: (209, 304)}
GHOST_GAP_S = (1.2, 2.2)             # unseen, between one appearance and the next
GHOST_RETURN_PX = (36.0, 52.0)       # how far from the shelf he reappears to go home
GHOST_FAREWELL_S = 2.6               # in front of the shut shelf, before he fades
GHOST_FIRST_DELAY_S = (8.0, 20.0)    # soon after the house opens: see what you bought
GHOST_DELAY_S = (45.0, 120.0)        # then a rare surprise

# Items handled as moving "agents" (their own behaviour, not static placement).
AGENTS = {"deco_bird", "deco_butterfly"}

# Items mounted on the front wall / roof — they lift away with the facade and the
# bird perches on it, so they move (and fade) with the facade when the house opens.
FACADE_ATTACHED = {"deco_satellite"}   # the bird agent is handled separately

# Agent behaviour tuning.
AGENT_MS = 60                 # update tick (frame-rate independent via dt)
BIRD_SPEED = 55               # px/s in flight
BIRD_PERCH = (12.0, 35.0)     # seconds perched before flying off
BIRD_GONE = (5.0, 14.0)       # seconds off-screen before returning

# Buddy the pig — always present, wanders the front yard. sPet_Buddy_* is a
# 4-direction walk cycle (0-3 back, 4-7 front, 8-11 left, 12-15 right).
BUDDY_SPEED = 22              # px/s walk
BUDDY_WALK_MS = 150           # ms per walk frame
BUDDY_X, BUDDY_Y = (135, 300), (170, 182)   # yard ground Buddy roams
BUDDY_START = (262, 178)      # initial spawn — a clear patch of lawn (off the hot tub)
BUDDY_PAUSE = (1.5, 5.0)      # seconds idle between strolls
BUDDY_WALK_LEFT = (8, 9, 10, 11)
BUDDY_WALK_RIGHT = (12, 13, 14, 15)
BUDDY_IDLE = 4                # front-facing standing frame

# Items Buddy can use: id -> the matching Buddy animation (sPet_Buddy{anim}_*.png),
# the sound to play when he starts, and how long (sec) the action lasts. He picks
# one at random now and then (ambient), or the player can click an item to send
# him to it. Only EXTERIOR yard items for now (he already roams the yard); indoor
# interactions wait on the house-entry choreography.
BUDDY_INTERACTIONS = {
    # --- Exterior (Buddy already roams the yard) ---
    "deco_hottub":     {"anim": "Bath",     "sound": SOUND_PET_SPLASH, "dur": (4.0, 7.0)},
    # "deco_picnic" (Eat) disabled for now — left out of interactions on purpose.
    "deco_easel":      {"anim": "Paint",    "sound": None,             "dur": (4.0, 7.0)},
    "deco_gardenplot": {"anim": "Harvest",  "sound": SOUND_PET_WATER,  "dur": (3.0, 6.0)},
    "deco_jumprope":   {"anim": "JumpRope", "sound": SOUND_PET_JUMP,   "dur": (3.0, 6.0),
                        "hide_item": True},   # the rope is part of the Buddy animation
    "deco_lilypad":    {"anim": "Fish",     "sound": SOUND_PET_FISH,   "dur": (4.0, 7.0)},
    # --- Interior (Buddy enters the house and navigates the floors/stairs) ---
    "deco_tv":         {"anim": "TV",        "sound": SOUND_PET_TV,     "dur": (5.0, 9.0)},
    "deco_desk":       {"anim": "Desk",      "sound": SOUND_PET_DESK,   "dur": (4.0, 7.0)},
    "deco_guitar":     {"anim": "Guitar",    "sound": SOUND_PET_GUITAR, "dur": (4.0, 7.0),
                        "hide_item": True},   # the guitar is part of the Buddy animation
    "deco_fridge":     {"anim": "Fridge",    "sound": SOUND_PET_FRIDGE, "dur": (3.0, 5.0)},
    "deco_books":      {"anim": "Read",      "sound": SOUND_PET_BOOK,   "dur": (5.0, 8.0)},
    "deco_stove":      {"anim": "Cook",      "sound": SOUND_PET_COOK,   "dur": (4.0, 7.0)},
    "deco_bed":        {"anim": "SleepBed",  "sound": SOUND_PET_SLEEP,  "dur": (8.0, 8.0),
                        "seq": [(0, 3.0), (1, 2.0), (0, 3.0)]},   # 8s nap: frame 0 (3s), 1 (2s), 0 (3s) -- QA-tuned breath
    "deco_telescope":  {"anim": "Telescope", "sound": None,             "dur": (4.0, 7.0)},
    # Added with their item-clip animations. Chest has no Buddy pose ("Chest" has
    # no sprite), so Buddy stands idle while the lid opens; the others reuse their
    # purpose-built poses (BuddyBath/BuddyLX/BuddyBlend).
    "deco_chest":      {"anim": "Chest",     "sound": None,             "dur": (3.0, 5.0)},
    "deco_tub":        {"anim": "Bath",      "sound": SOUND_PET_SPLASH, "dur": (4.0, 7.0)},
    "deco_computer":   {"anim": "LX",        "sound": SOUND_PET_DESK,   "dur": (4.0, 7.0)},
    "deco_blender":    {"anim": "Blend",     "sound": SOUND_PET_COOK,   "dur": (3.0, 5.0)},
}
BUDDY_ACT_FRAME_MS = 200      # ms per frame while performing an interaction
BUDDY_INTERACT_CHANCE = 0.4   # odds an idle Buddy uses an item instead of strolling

# ---- Interior navigation graph (authored with tools/nav_editor.py) ----------
# Walkable floors, GROUND FIRST -> attic last. Each: feet Y + walkable x-range.
HOUSE_FLOORS = [
    {"y": 163, "x0": 186, "x1": 320},   # ground (kitchen + door)
    {"y": 122, "x0": 186, "x1": 320},   # living
    {"y": 82,  "x0": 186, "x1": 320},   # bed/bath
    {"y": 43,  "x0": 186, "x1": 320},   # attic
]
# A staircase between floor i and i+1: Buddy walks to x_lo on the lower floor and
# climbs to x_hi on the upper floor. One per gap (HOUSE_STAIRS[i] joins i and i+1).
HOUSE_STAIRS = [
    {"x_lo": 194, "x_hi": 194},   # ground -> living
    {"x_lo": 306, "x_hi": 306},   # living -> bed/bath
    {"x_lo": 210, "x_hi": 210},   # bed/bath -> attic
]
HOUSE_DOOR_X = 311            # entry x (ground floor); Buddy enters/exits here
BUDDY_DOOR_LAWN_Y = 176      # the lawn spot in front of the door he approaches

# Where Buddy's interaction sprite is drawn (native top-left), per item. Items not
# listed fall back to a computed default (centred over the item, feet at its base).
# Dial these in with tools/animation_placer.py and paste the export back here.
BUDDY_ACT_PLACEMENT = {
    # Exterior
    "deco_easel": (42, 156),
    "deco_gardenplot": (331, 175),
    "deco_hottub": (150, 164),
    "deco_jumprope": (219, 163),
    "deco_lilypad": (110, 163),
    "deco_picnic": (79, 146),
    # Interior
    "deco_bed": (268, 50),
    "deco_blender": (232, 144),
    "deco_books": (265, 143),
    "deco_chest": (205, 20),   # Buddy stands idle by the chest (anim has no pose sprite)
    "deco_computer": (276, 107),
    "deco_desk": (231, 101),
    "deco_fridge": (209, 146),
    "deco_guitar": (308, 106),
    "deco_stove": (231, 143),
    "deco_telescope": (305, 65),
    "deco_tub": (231, 51),
    "deco_tv": (288, 104),
}

_TICK_MS = 16
_ANIM_MS = 360   # ambient animation frame rate (matches the gallery 3x speed)


def _garden_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets" / "garden"
    return Path(__file__).resolve().parents[3] / "assets" / "garden"


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


class GardenScene(QWidget):
    """The clickable house/yard scene. Click the house to open/close the front."""

    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(NATIVE_W, NATIVE_H)
        # Hand cursor only over clickable things (set live in mouseMoveEvent).
        self.setMouseTracking(True)

        d = _garden_dir()
        self._bg = self._load(d / "sPet_BG_0.png")
        self._facade = self._load(d / "sPet_HouseFG_0.png")
        # Background-switcher arrow sprites (white = best contrast on the dark
        # pill), pre-scaled crisp. Fall back to drawn triangles if missing.
        self._arrow_l = self._scaled_arrow(self._load(d / "ui_arrow_left.png"))
        self._arrow_r = self._scaled_arrow(self._load(d / "ui_arrow_right.png"))
        # The wallpaper behind the floating yard/house island (shows through BG_0's
        # transparent corners). Equippable; defaults to sLibraryBG_4.
        self._bg_name = None
        self._background = None
        self._bg_scaled = None        # cache: wallpaper pre-scaled to the blit factor
        self._bg_scaled_key = None
        self._name_pm = None          # current background's name, sprite-font pixmap
        # Friendly names for the background switcher (default + catalog backgrounds).
        from techdeck.ui.pages.emporium_page import CATALOG
        self._bg_names = {"sLibraryBG_4.png": "Red Check"}
        for c in CATALOG:
            if c.get("kind") == "background":
                self._bg_names[c["sprite"]] = c["name"]
        # Fixed name-slot width (widest name) so the arrows stay locked in place
        # regardless of the current background's name length.
        self._name_slot_w = max(
            (_sf().render(n.upper(), 3, "#ffffff").width()
             for n in self._bg_names.values()), default=80)
        self._load_background()
        self._tree = [self._load(d / f"sPet_Tree_{i}.png") for i in range(6)]
        self._tree_stage = self._tree_stage_from_settings()
        self._furniture = []          # interior — behind the facade
        self._furniture_ext = []      # exterior — in front of the facade
        self._load_furniture()
        self._bird = None             # moving agents
        self._butterfly = None
        self._buddy = None            # the pig
        self._load_agents()

        # Reveal state: progress 0 = closed, 1 = fully open; animates toward target.
        self._open_progress = 0.0
        self._open_target = 0.0

        # Cached blit geometry (filled each paint) so mouse hit-test can map
        # widget coords back to native coords.
        self._scale = 1
        self._origin = QPoint(0, 0)

        self._timer = QTimer(self)
        self._timer.setInterval(_TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._anim_timer = QTimer(self)          # ambient item animations
        self._anim_timer.setInterval(_ANIM_MS)
        self._anim_timer.timeout.connect(self._anim_tick)
        self._agent_timer = QTimer(self)         # moving agents (bird/butterfly)
        self._agent_timer.setInterval(AGENT_MS)
        self._agent_timer.timeout.connect(self._agent_tick)

    # ---- assets --------------------------------------------------------------
    @staticmethod
    def _load(path: Path):
        pm = QPixmap(str(path))
        return None if pm.isNull() else pm

    @staticmethod
    def _scaled_arrow(pm):
        """Integer-scale a tiny arrow sprite up to ~22px tall, crisp."""
        if pm is None:
            return None
        scale = max(1, round(22 / pm.height()))
        return pm.scaled(pm.width() * scale, pm.height() * scale,
                         Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.FastTransformation)

    def _load_background(self) -> bool:
        """(Re)load the equipped wallpaper. Returns True if it changed."""
        name = "sLibraryBG_4.png"
        if self.settings is not None and hasattr(self.settings, "get_equipped_background"):
            name = self.settings.get_equipped_background()
        if name == self._bg_name:
            return False
        self._bg_name = name
        self._background = self._load(_garden_dir() / name)
        self._name_pm = _sf().render(self._bg_names.get(name, "?").upper(), 3, "#ffffff")
        return True

    # ---- background switcher -------------------------------------------------
    def _owned_backgrounds(self):
        """Sprite filenames of the backgrounds the player can switch between:
        the free default plus any bought at Woogy's."""
        from techdeck.ui.pages.emporium_page import CATALOG
        owned = ["sLibraryBG_4.png"]
        if self.settings is not None:
            for c in CATALOG:
                if (c.get("kind") == "background"
                        and self.settings.is_unlocked(c["id"])):
                    owned.append(c["sprite"])
        return owned

    def _switch_bg(self, delta):
        owned = self._owned_backgrounds()
        if len(owned) <= 1:
            return
        cur = self._bg_name if self._bg_name in owned else owned[0]
        nxt = owned[(owned.index(cur) + delta) % len(owned)]
        get_audio_manager().play(SOUND_UI_FILTER)
        if self.settings is not None and hasattr(self.settings, "set_equipped_background"):
            self.settings.set_equipped_background(nxt)
        self._load_background()
        self._load_furniture()   # day/night swap (sun <-> moon) tracks the bg
        self.update()

    def _switcher_layout(self):
        """Rects for the top background switcher (◀ name ▶), or None when the
        player owns only the default (nothing to switch between)."""
        if self._name_pm is None or len(self._owned_backgrounds()) <= 1:
            return None
        aw = ah = 34
        gap = 12
        slot = self._name_slot_w          # fixed -> arrows never move
        total = aw + gap + slot + gap + aw
        x0 = (self.width() - total) // 2
        y = 14
        left = QRect(x0, y, aw, ah)
        slot_x = x0 + aw + gap
        right = QRect(slot_x + slot + gap, y, aw, ah)
        pill = QRect(x0 - 12, y - 6, total + 24, ah + 12)
        # Name centred within its fixed slot.
        name_x = slot_x + (slot - self._name_pm.width()) // 2
        return left, right, name_x, y, ah, pill

    # ---- lifecycle (only animate while the tab is visible) -------------------
    def showEvent(self, e):
        super().showEvent(e)
        self._reset_frog()          # navigated back -> frog returns to its pad
        self._reset_ghost()         # ...and the bookshelf is back in its place
        self._anim_timer.start()
        self._agent_timer.start()
        self.update()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()
        self._anim_timer.stop()
        self._agent_timer.stop()

    def _anim_tick(self):
        changed = False
        for rec in (*self._furniture, *self._furniture_ext):
            if rec["anim"]:
                rec["idx"] = (rec["idx"] + 1) % len(rec["frames"])
                changed = True
        if changed:
            self.update()

    # ---- animation -----------------------------------------------------------
    def _tick(self):
        # Ease the facade toward its target a step at a time; stop the timer once
        # it settles so a static scene doesn't repaint at 60fps.
        if abs(self._open_progress - self._open_target) <= 0.001:
            self._open_progress = self._open_target
            self._timer.stop()
            return
        # Slow reveal on click so the exterior front lingers. (The pig walking
        # through the door later will use a faster step ~0.06.)
        step = 0.025
        if self._open_progress < self._open_target:
            self._open_progress = min(self._open_target, self._open_progress + step)
        else:
            self._open_progress = max(self._open_target, self._open_progress - step)
        self.update()

    def toggle_house(self):
        opening = self._open_target <= 0.5
        self._open_target = 1.0 if opening else 0.0
        get_audio_manager().play(SOUND_PET_DOOR_OPEN if opening else SOUND_PET_DOOR_CLOSE)
        if not self._timer.isActive():
            self._timer.start()

    # ---- input ---------------------------------------------------------------
    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        # Background switcher arrows take priority over the house toggle.
        sw = self._switcher_layout()
        if sw is not None:
            left, right = sw[0], sw[1]
            if left.contains(pos):
                self._switch_bg(-1)
                return
            if right.contains(pos):
                self._switch_bg(+1)
                return
        # Map the click back into native coords.
        if self._scale > 0:
            nx = (e.position().x() - self._origin.x()) / self._scale
            ny = (e.position().y() - self._origin.y()) / self._scale
            # Clicking an interactive item sends Buddy to use it (indoor items only
            # count once the house is open — a closed-house click just opens it).
            rec = self._clickable_item_at(nx, ny)
            if rec is not None:
                self._buddy_go_use(rec)
                super().mousePressEvent(e)
                return
            if self._open_target > 0.5:
                # House is open: any click that isn't on an item drops the front
                # back down — unless Buddy is inside, then it stays open for him.
                if not self._buddy_is_inside():
                    self.toggle_house()
            elif HOUSE_RECT.contains(int(nx), int(ny)):
                self.toggle_house()        # closed: click the house to open it
        super().mousePressEvent(e)

    def _clickable_item_at(self, nx, ny):
        """The interactive item rec under a native point, or None. Indoor items are
        only clickable while the house is open."""
        if self._buddy is None:
            return None
        recs = self._interactive_ext()
        if self._house_open():
            recs = recs + self._interactive_int()
        for rec in recs:
            f = rec["frames"][0]
            if QRect(rec["x"], rec["y"], f.width(), f.height()).contains(int(nx), int(ny)):
                return rec
        return None

    def mouseMoveEvent(self, e):
        """Show the hand cursor only over clickable things: the switcher arrows,
        an interactive item, or the closed house."""
        pos = e.position().toPoint()
        pointer = False
        sw = self._switcher_layout()
        if sw is not None and (sw[0].contains(pos) or sw[1].contains(pos)):
            pointer = True
        elif self._scale > 0:
            nx = (e.position().x() - self._origin.x()) / self._scale
            ny = (e.position().y() - self._origin.y()) / self._scale
            if self._clickable_item_at(nx, ny) is not None:
                pointer = True
            elif self._open_target <= 0.5 and HOUSE_RECT.contains(int(nx), int(ny)):
                pointer = True
        self.setCursor(Qt.CursorShape.PointingHandCursor if pointer
                       else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(e)

    # ---- rendering -----------------------------------------------------------
    def _draw_buddy(self, p):
        """Draw Buddy in his current state (walk cycle / idle / interaction)."""
        bu = self._buddy
        if bu["state"] == "act" and bu["act_frames"]:
            # Drawn at the interaction's tuned position (set when he set off).
            af = bu["act_frames"][bu["act_idx"] % len(bu["act_frames"])]
            p.drawPixmap(bu["act_pos"][0], bu["act_pos"][1], af)
        elif bu["state"] == "walk":
            seq = BUDDY_WALK_LEFT if bu["facing"] == "left" else BUDDY_WALK_RIGHT
            p.drawPixmap(int(bu["x"]), int(bu["y"]), bu["frames"][seq[bu["fidx"]]])
        else:
            p.drawPixmap(int(bu["x"]), int(bu["y"]), bu["frames"][BUDDY_IDLE])

    def _item_draw(self, rec):
        """(x, y, pixmap) args for p.drawPixmap: the playing clip frame at the clip
        origin when a Buddy-triggered clip is active, else the still/ambient frame
        at the item placement."""
        ci = rec.get("clip_idx")
        if ci is not None:
            return rec["clip_xy"][0], rec["clip_xy"][1], rec["clip"][ci]
        return rec["x"], rec["y"], rec["frames"][rec["idx"]]

    def _compose_native(self) -> QPixmap:
        """Draw every layer at native 384x216 into one buffer."""
        # Transparent base: the island's see-through corners let the tiled
        # wallpaper (painted across the whole widget in paintEvent) show through.
        buf = QPixmap(NATIVE_W, NATIVE_H)
        buf.fill(Qt.GlobalColor.transparent)
        p = QPainter(buf)
        if self._bg is not None:
            p.drawPixmap(0, 0, self._bg)
        st = self._tree_stage
        if 1 <= st < len(self._tree) and self._tree[st] is not None:
            tx, ty = TREE_PLACEMENT.get(st, TREE_POS)
            p.drawPixmap(tx, ty, self._tree[st])
        hidden = self._hidden_item()           # item Buddy is currently 'wearing'
        for rec in self._furniture:            # interior — behind the facade
            if rec["id"] == hidden:
                continue
            if rec["id"] == GHOST_HOST and self._ghost is not None:
                self._draw_haunted_shelf(p, rec)
            else:
                p.drawPixmap(*self._item_draw(rec))
        if self._buddy is not None and self._buddy["inside"]:
            self._draw_buddy(p)                # indoors — drawn among the interior
        self._draw_roaming_ghost(p)            # loose in the house: in front of it all
        # The facade and anything mounted on it (satellite, perched bird) lift up
        # and fade together when the house opens.
        eased = _ease_out_cubic(self._open_progress)
        facade_dy = -int(FACADE_LIFT * eased)
        facade_op = 1.0 - eased
        if self._facade is not None and facade_op > 0.0:
            p.setOpacity(facade_op)
            p.drawPixmap(0, facade_dy, self._facade)
            p.setOpacity(1.0)
        for rec in self._furniture_ext:        # exterior — in front
            if rec["id"] in FACADE_ATTACHED:
                if facade_op > 0.0:
                    p.setOpacity(facade_op)
                    p.drawPixmap(rec["x"], rec["y"] + facade_dy, rec["frames"][rec["idx"]])
                    p.setOpacity(1.0)
            elif rec["id"] != hidden:
                p.drawPixmap(*self._item_draw(rec))
        if self._butterfly is not None:        # butterfly on the lawn — behind Buddy
            b = self._butterfly
            p.drawPixmap(int(b["x"]), int(b["y"]), b["frames"][b["idx"]])
        if self._buddy is not None and not self._buddy["inside"]:
            self._draw_buddy(p)                # out in the yard — in front of butterfly
        if self._bird is not None and facade_op > 0.0:   # perches on the roof -> lifts with it
            bd = self._bird
            frame = bd["perch"] if bd["state"] == "perch" else bd["fly"][bd["fidx"]]
            p.setOpacity(facade_op)
            p.drawPixmap(int(bd["x"]), int(bd["y"]) + facade_dy, frame)
            p.setOpacity(1.0)
        p.end()
        return buf

    def _scaled_background(self, scale):
        """Wallpaper pre-scaled by the blit factor (nearest-neighbour), cached.
        Used as the repeating tile that fills the whole window."""
        if self._background is None:
            return None
        key = (self._bg_name, scale)
        if self._bg_scaled_key != key:
            self._bg_scaled = self._background.scaled(
                self._background.width() * scale, self._background.height() * scale,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.FastTransformation)
            self._bg_scaled_key = key
        return self._bg_scaled

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        # Wallpaper tiles at the integer fit (crisp + unchanged); the diorama is
        # blitted DIORAMA_ZOOM larger over it, centred.
        wscale = max(1, min(self.width() // NATIVE_W, self.height() // NATIVE_H))
        self._scale = wscale * DIORAMA_ZOOM            # diorama scale (for hit-test)
        dw, dh = int(NATIVE_W * self._scale), int(NATIVE_H * self._scale)
        self._origin = QPoint((self.width() - dw) // 2, (self.height() - dh) // 2)
        tile = self._scaled_background(wscale)
        if tile is not None and tile.width() > 0 and tile.height() > 0:
            p.drawTiledPixmap(self.rect(), tile)
        else:
            p.fillRect(self.rect(), QColor("#12121c"))
        p.drawPixmap(QRect(self._origin.x(), self._origin.y(), dw, dh),
                     self._compose_native())
        self._draw_switcher(p)
        p.end()

    def _draw_switcher(self, p):
        sw = self._switcher_layout()
        if sw is None:
            return
        left, right, name_x, y, ah, pill = sw
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 160))
        p.drawRoundedRect(pill, 9, 9)
        self._draw_arrow(p, left, self._arrow_l, -1)
        self._draw_arrow(p, right, self._arrow_r, +1)
        p.drawPixmap(name_x, y + (ah - self._name_pm.height()) // 2, self._name_pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def _draw_arrow(self, p, rect, pm, d):
        """Draw the arrow sprite centred in its button (triangle fallback)."""
        if pm is not None:
            p.drawPixmap(rect.center().x() - pm.width() // 2,
                         rect.center().y() - pm.height() // 2, pm)
        else:
            self._draw_tri(p, rect, d)

    @staticmethod
    def _draw_tri(p, rect, d):
        cx, cy = rect.center().x(), rect.center().y()
        s = 8
        if d < 0:   # left-pointing
            pts = [QPoint(cx + 4, cy - s), QPoint(cx + 4, cy + s), QPoint(cx - 5, cy)]
        else:       # right-pointing
            pts = [QPoint(cx - 4, cy - s), QPoint(cx - 4, cy + s), QPoint(cx + 5, cy)]
        p.setBrush(QColor("#ffffff"))
        p.drawPolygon(QPolygon(pts))

    def _load_frames(self, sprite):
        """Load an item's whole frame sequence (sPet_X_0.png, _1, _2, ...)."""
        d = _garden_dir()
        if sprite.endswith("_0.png"):
            base = sprite[:-len("_0.png")]
            frames, i = [], 0
            while True:
                pm = self._load(d / f"{base}_{i}.png")
                if pm is None:
                    break
                frames.append(pm)
                i += 1
            if frames:
                return frames
        pm = self._load(d / sprite)
        return [pm] if pm is not None else []

    def _load_clip(self, names):
        """Load an explicit, ordered ITEM_ANIM_FRAMES file list to pixmaps."""
        d = _garden_dir()
        return [pm for pm in (self._load(d / n) for n in names) if pm is not None]

    def _attach_clip(self, rec, item_id, x, y):
        """Give a furniture record a Buddy-TRIGGERED animation clip (plays while
        Buddy uses the item, then reverts to the still). Skipped for ambient items
        (their clip is the ambient loop) and for deferred center/zoom clips."""
        if (item_id not in ITEM_ANIM_FRAMES or item_id in AMBIENT_ANIM
                or item_id in ITEM_ANIM_CENTER):
            return
        clip = self._load_clip(ITEM_ANIM_FRAMES[item_id])
        if len(clip) < 2:
            return
        rec["clip"] = clip
        rec["clip_xy"] = ITEM_ANIM_PLACEMENT.get(item_id, (x, y))
        rec["clip_mode"] = "hold" if item_id in ITEM_ANIM_HOLD else "loop"
        rec["clip_idx"] = None        # None = idle (draw the still); int = playing
        rec["clip_wt"] = 0.0

    def _rec_by_id(self, item_id):
        for rec in (*self._furniture, *self._furniture_ext):
            if rec["id"] == item_id:
                return rec
        return None

    def _advance_clip(self, rec, dt):
        """Step a playing item clip by dt. HOLD freezes on the last frame; LOOP
        cycles the 'on' frames (1..N-1) after the first pass."""
        rec["clip_wt"] -= dt
        if rec["clip_wt"] > 0:
            return
        rec["clip_wt"] += ITEM_ANIM_FRAME_MS / 1000.0
        n = len(rec["clip"])
        nxt = rec["clip_idx"] + 1
        if rec["clip_mode"] == "hold":
            rec["clip_idx"] = min(nxt, n - 1)
        else:
            rec["clip_idx"] = nxt if nxt < n else 1

    def _load_furniture(self):
        """Build the placed-furniture lists (interior + exterior) from the items
        the player owns. Each record is {frames, x, y, anim, idx}."""
        from techdeck.ui.pages.emporium_page import CATALOG
        by_id = {c["id"]: c for c in CATALOG}
        night = (self.settings is not None
                 and hasattr(self.settings, "get_equipped_background")
                 and self.settings.get_equipped_background() in NIGHT_BACKGROUNDS)
        interior, exterior = [], []
        self._frog = None            # the lily-pad rec, driven by its own state machine
        for item_id, (x, y) in PLACEMENT.items():
            if item_id in AGENTS:        # bird/butterfly handled as moving agents
                continue
            c = by_id.get(item_id)
            if c is None or self.settings is None or not self.settings.is_unlocked(item_id):
                continue
            # Day/night: the moon replaces the sun on starry backgrounds.
            if (item_id == "deco_sun" and night) or (item_id == "deco_moon" and not night):
                continue
            anim = item_id in AMBIENT_ANIM
            if anim:
                # An ambient item with a hand-authored clip loops THAT (e.g. the
                # lily-pad frog hop); otherwise its plain _0.._N run.
                if item_id in ITEM_ANIM_FRAMES:
                    frames = self._load_clip(ITEM_ANIM_FRAMES[item_id])
                else:
                    frames = self._load_frames(c["sprite"])
            else:
                pm = self._load(_garden_dir() / c["sprite"])
                frames = [pm] if pm is not None else []
            if not frames:
                continue
            rec = {"id": item_id, "frames": frames, "x": x, "y": y,
                   "anim": anim and len(frames) > 1, "idx": 0}
            self._attach_clip(rec, item_id, x, y)
            if item_id == "deco_lilypad":
                self._init_frog(rec)
            (exterior if item_id in EXTERIOR else interior).append(rec)
        self._furniture = interior
        self._furniture_ext = exterior
        self._init_ghost()

    # ---- the Ghost: he haunts the bookshelf ----------------------------------
    def _init_ghost(self):
        """Arm the haunt if the player owns the Ghost AND the shelf he hides
        behind is placed; otherwise there is simply no ghost."""
        self._ghost = None
        if not self._owned(GHOST_ITEM) or self._rec_by_id(GHOST_HOST) is None:
            return
        try:
            from techdeck.ui import pixel_art
            sprites = _garden_dir().parent / "sprites"
            pm = pixel_art.render(pixel_art.load(sprites / GHOST_SPRITE), scale=1)
            passage = pixel_art.render(
                pixel_art.load(sprites / GHOST_PASSAGE_SPRITE), scale=1)
        except Exception:
            return                  # a build without his art: no ghost, no crash
        self._ghost = {"pm": pm, "passage": passage, "state": "idle", "t": 0.0,
                       "slide": 0.0, "fade": 0, "wt": 0.0, "hold": 0.0,
                       "age": 0.0, "seen": False}
        self._reset_ghost()

    def _reset_ghost(self):
        """Shelf home, ghost gone, a fresh wait. Called when the scene is shown."""
        g = getattr(self, "_ghost", None)
        if g is None:
            return
        g.update(state="idle", slide=0.0, fade=0, seen=False,
                 t=random.uniform(*GHOST_FIRST_DELAY_S))

    def _ghost_busy(self):
        g = getattr(self, "_ghost", None)
        return g is not None and g["state"] != "idle"

    def _shelf_open(self):
        """Is the bookshelf out of place (or about to be)? Only THEN is it off
        limits to Buddy - while the ghost is merely roaming, he may read."""
        g = getattr(self, "_ghost", None)
        return g is not None and (g["slide"] > 0.0
                                  or g["state"] in ("out", "emerge", "linger"))

    def _passage_rect(self, rec):
        """Where the hidden passage sits: on the shelf's RESTING spot, under its
        black shadow. It never moves."""
        pas = self._ghost["passage"]
        return QRect(rec["x"], rec["y"], pas.width(), pas.height())

    def _ghost_pos(self, rec):
        """His top-left: centred in the passage, his bottom on its bottom."""
        r, pm = self._passage_rect(rec), self._ghost["pm"]
        return (r.x() + (r.width() - pm.width()) // 2,
                r.y() + r.height() - pm.height())

    def _buddy_wants(self, item_id):
        """Is Buddy on his way to, or busy at, this item?"""
        bu = self._buddy
        if bu is None:
            return False
        for key in ("goal", "act_rec"):
            rec = bu.get(key)
            if isinstance(rec, dict) and rec.get("id") == item_id:
                return True
        return False

    def _update_ghost(self, dt):
        """Advance the haunt. Returns True if anything moved (needs a repaint).
        idle -> out (shelf slides right, uncovering the passage) -> emerge (he
        fades in) -> linger -> roam (floats off, shelf shuts, other floors,
        home to the front of the shelf) -> idle."""
        g = getattr(self, "_ghost", None)
        if g is None:
            return False
        st = g["state"]
        if st == "idle":
            # the clock only runs while the interior can actually be SEEN
            if self._open_progress < 0.999:
                return False
            g["t"] -= dt
            if g["t"] > 0 or self._buddy_wants(GHOST_HOST):
                return False        # never move the shelf while Buddy is using it
            g.update(state="out", slide=0.0)
            return True
        if st == "out":
            g["slide"] = min(1.0, g["slide"] + dt / GHOST_SLIDE_S)
            if g["slide"] >= 1.0:
                g.update(state="emerge", fade=0, wt=GHOST_FADE_STEP_MS / 1000.0)
            return True
        if st == "emerge":
            if self._fade_step(g, dt, +1):
                g.update(state="linger", hold=GHOST_HOLD_S, age=0.0)
            return True
        if st == "linger":
            g["age"] += dt
            g["hold"] -= dt
            if g["hold"] <= 0:
                self._plan_roam(self._rec_by_id(GHOST_HOST))
                g.update(state="roam", age=0.0)
            return True             # he bobs, so keep repainting
        return self._update_roam(dt)

    @staticmethod
    def _fade_step(g, dt, direction):
        """One hard opacity step per GHOST_FADE_STEP_MS. True once he is fully
        in (direction +1) or fully gone (-1)."""
        top = len(GHOST_FADE) - 1
        g["wt"] -= dt
        if g["wt"] <= 0:
            g["wt"] = GHOST_FADE_STEP_MS / 1000.0
            g["fade"] = max(0, min(top, g["fade"] + direction))
        return g["fade"] >= top if direction > 0 else g["fade"] <= 0

    def _plan_roam(self, rec):
        """Lay out this haunt: out of the passage, a few other floors, home."""
        g = self._ghost
        gw, gh = g["pm"].width(), g["pm"].height()
        gx, gy = self._ghost_pos(rec)

        def leg(x, y, dx, fade_in, hold, floor):
            return {"x": float(x), "y": float(y), "dx": float(dx),
                    "fade_in": fade_in, "hold": hold, "floor": floor,
                    # he hovers where he appeared before setting off (leg 0 has
                    # already lingered in the passage, so it just goes)
                    "settle": random.uniform(*GHOST_SETTLE_S) if fade_in else 0.0,
                    "speed": random.uniform(*GHOST_DRIFT_SPEED)}

        # 1. out of the passage and away to the left; the shelf shuts behind him
        path = [leg(gx, gy, -random.uniform(*GHOST_LEAVE_PX), False,
                    random.uniform(*GHOST_REST_S), 0)]
        # 2. other levels - each somewhere different
        others = list(range(1, len(HOUSE_FLOORS)))
        random.shuffle(others)
        for fi in others[:random.randint(*GHOST_VISITS)]:
            f = HOUSE_FLOORS[fi]
            fx0, fx1 = GHOST_FLOOR_X.get(fi, (f["x0"], f["x1"]))
            lo, hi = fx0 + 4, fx1 - gw - 4
            x0 = random.uniform(lo, hi)
            dist = random.uniform(*GHOST_VISIT_DRIFT_PX) * random.choice((-1, 1))
            x1 = max(lo, min(hi, x0 + dist))
            if abs(x1 - x0) < GHOST_VISIT_DRIFT_PX[0] * 0.6:     # pinned at a wall:
                x1 = max(lo, min(hi, x0 - dist))                 # drift the other way
            y = f["y"] - gh - random.randint(*GHOST_HOVER_PX)
            path.append(leg(x0, y, x1 - x0, True, random.uniform(*GHOST_REST_S), fi))
        # 3. home: he reappears on the shelf's floor and drifts over to stand IN
        #    FRONT of the (shut) shelf, where he fades - it does not open again
        back = random.uniform(*GHOST_RETURN_PX)
        path.append(leg(gx - back, gy, back, True, GHOST_FAREWELL_S, 0))
        g.update(path=path, seg=0, phase="drift", moved=0.0,
                 x=float(gx), y=float(gy))

    def _update_roam(self, dt):
        g = self._ghost
        leg = g["path"][g["seg"]]
        g["age"] += dt
        # the shelf slides shut behind him once he is clear of the passage
        if g["slide"] > 0.0 and (g["seg"] > 0 or g["moved"] >= GHOST_CLEAR_PX):
            g["slide"] = max(0.0, g["slide"] - dt / GHOST_SLIDE_S)
        ph = g["phase"]
        if ph == "in":
            if self._fade_step(g, dt, +1):
                g.update(phase="settle", hold=leg["settle"])
        elif ph == "settle":        # floating in place where he appeared
            g["hold"] -= dt
            if g["hold"] <= 0:
                g["phase"] = "drift"
        elif ph == "drift":
            step = leg["speed"] * dt
            g["moved"] = min(abs(leg["dx"]), g["moved"] + step)
            g["x"] = leg["x"] + math.copysign(g["moved"], leg["dx"])
            if g["moved"] >= abs(leg["dx"]):
                g.update(phase="hold", hold=leg["hold"])
        elif ph == "hold":
            g["hold"] -= dt
            if g["hold"] <= 0:
                g.update(phase="out", wt=GHOST_FADE_STEP_MS / 1000.0)
        elif ph == "out":
            if self._fade_step(g, dt, -1):
                g.update(phase="gap", hold=random.uniform(*GHOST_GAP_S))
        else:                       # gap: unseen, between appearances
            g["hold"] -= dt
            if g["hold"] <= 0 and g["slide"] <= 0.0:
                if g["seg"] + 1 < len(g["path"]):
                    nxt = g["path"][g["seg"] + 1]
                    g.update(seg=g["seg"] + 1, phase="in", moved=0.0, fade=0,
                             x=nxt["x"], y=nxt["y"], age=0.0,
                             wt=GHOST_FADE_STEP_MS / 1000.0)
                else:
                    g.update(state="idle", seen=True, fade=0, slide=0.0,
                             t=random.uniform(*GHOST_DELAY_S))
        return True

    def _draw_haunted_shelf(self, p, rec):
        """Back to front: the passage (fixed), the ghost while he is still IN it,
        then the bookshelf at its slid position on top."""
        g = self._ghost
        x, y, pm = self._item_draw(rec)
        s = g["slide"]
        shelf_x = x + int(round(GHOST_SHELF_SLIDE * s * s * (3 - 2 * s)))
        passage = self._passage_rect(rec)
        p.drawPixmap(passage.topLeft(), g["passage"])
        if g["fade"] > 0 and g["state"] in ("emerge", "linger"):
            gx, gy = self._ghost_pos(rec)
            if g["state"] == "linger":
                gy -= int(round(GHOST_BOB_PX * abs(math.sin(g["age"] * 2.6))))
            p.save()
            p.setClipRect(passage)      # he is IN the passage, never outside it
            p.setOpacity(GHOST_FADE[g["fade"]])
            p.drawPixmap(gx, gy, g["pm"])
            p.restore()
        p.drawPixmap(shelf_x, y, pm)

    def _draw_roaming_ghost(self, p):
        """Once he has left the passage he is IN FRONT of everything indoors -
        furniture, Buddy, and the shelf he finally fades out before."""
        g = getattr(self, "_ghost", None)
        if g is None or g["state"] != "roam" or g["fade"] <= 0:
            return
        bob = int(round(math.sin(g["age"] * 2.6)))
        p.setOpacity(GHOST_FADE[g["fade"]])
        p.drawPixmap(int(round(g["x"])), int(round(g["y"])) + bob, g["pm"])
        p.setOpacity(1.0)

    def _init_frog(self, rec):
        """Take the lily pad off the generic ambient loop and onto its own rare-hop
        state machine (idle -> hop once -> gone; reset on showEvent)."""
        rec["anim"] = False          # not the generic _anim_tick cycler
        self._frog = rec
        self._reset_frog()

    def _reset_frog(self):
        """Frog back on its pad, idle, with a fresh random wait before it hops.
        Called when the scene is (re)shown — i.e. the user navigated back."""
        rec = self._frog
        if rec is None:
            return
        rec["idx"] = 0
        rec["frog_state"] = "idle"
        rec["frog_t"] = random.uniform(*FROG_HOP_DELAY_S)
        rec["frog_wt"] = FROG_HOP_MS / 1000.0

    def _update_frog(self, dt):
        """Advance the frog. Returns True if its frame changed (needs repaint).
        Idle: wait out frog_t, then leap. Hop: step to the empty pad and stay
        'gone' (no loop) until _reset_frog."""
        rec = self._frog
        if rec is None or rec["frog_state"] == "gone":
            return False
        if rec["frog_state"] == "idle":
            rec["frog_t"] -= dt
            if rec["frog_t"] > 0:
                return False
            rec["frog_state"] = "hop"
            rec["idx"] = FROG_HOP_START
            rec["frog_wt"] = FROG_HOP_MS / 1000.0
            return True
        rec["frog_wt"] -= dt          # hopping
        if rec["frog_wt"] > 0:
            return False
        rec["frog_wt"] = FROG_HOP_MS / 1000.0
        if rec["idx"] < len(rec["frames"]) - 1:
            rec["idx"] += 1
        else:
            rec["frog_state"] = "gone"   # landed on the empty pad; hold it
        return True

    # ---- moving agents (bird + butterfly) ------------------------------------
    def _owned(self, item_id):
        return self.settings is not None and self.settings.is_unlocked(item_id)

    def _load_agents(self):
        """Set up the moving agents: Buddy the pig (if bought at Woogy's), plus
        the bird + butterfly if owned."""
        d = _garden_dir()
        self._butterfly = None
        self._bird = None
        self._buddy = None
        self._buddy_acts = {}         # item id -> Buddy interaction frame sequence
        if self._owned("friend_buddy"):
            frames = [self._load(d / f"sPet_Buddy_{i}.png") for i in range(16)]
            if all(f is not None for f in frames):
                bx, by = BUDDY_START
                self._buddy = {"x": float(bx), "y": float(by), "frames": frames, "facing": "right",
                               "state": "idle", "fidx": 0, "wt": 0.0,
                               "t": random.uniform(*BUDDY_PAUSE), "inside": False,
                               "path": [], "goal": None, "act_frames": None,
                               "act_idx": 0, "act_wt": 0.0, "act_t": 0.0,
                               "act_pos": (0, 0), "act_rec": None}
                # Preload the interaction animations (only for items he can own).
                for iid, spec in BUDDY_INTERACTIONS.items():
                    seq = self._load_frames(f"sPet_Buddy{spec['anim']}_0.png")
                    if seq:
                        self._buddy_acts[iid] = seq
        if self._owned("deco_butterfly") and "deco_butterfly" in PLACEMENT:
            x, y = PLACEMENT["deco_butterfly"]
            frames = [self._load(d / f"sPet_ItemButterfly_{i}.png") for i in range(2)]
            frames = [f for f in frames if f is not None]
            if frames:
                self._butterfly = {"x": float(x), "y": float(y), "frames": frames,
                                   "idx": 0, "flutter": 0.6}
        if self._owned("deco_bird") and "deco_bird" in PLACEMENT:
            x, y = PLACEMENT["deco_bird"]
            perch = self._load(d / "sPet_ItemBird_0.png")
            fly = [self._load(d / f"sPet_ItemBirdFly_{i}.png") for i in range(2)]
            fly = [f for f in fly if f is not None]
            if perch is not None and fly:
                self._bird = {"x": float(x), "y": float(y), "hx": float(x),
                              "hy": float(y), "tx": float(x), "ty": float(y),
                              "perch": perch, "fly": fly, "fidx": 0, "state": "perch",
                              "t": random.uniform(*BIRD_PERCH), "flap": 0.12}

    def _agent_tick(self):
        moved = False
        if self._butterfly is not None:
            self._update_butterfly(AGENT_MS / 1000.0)
            moved = True
        if self._bird is not None:
            self._update_bird(AGENT_MS / 1000.0)
            moved = True
        if self._buddy is not None:
            self._update_buddy(AGENT_MS / 1000.0)
            moved = True
        if self._update_frog(AGENT_MS / 1000.0):
            moved = True
        if self._update_ghost(AGENT_MS / 1000.0):
            moved = True
        if moved:
            self.update()

    def _update_butterfly(self, dt):
        # Sits in one place: mostly wings DOWN (frame 0), opening up (frame 1) now
        # and then for a brief flutter, always settling back down.
        b = self._butterfly
        b["flutter"] -= dt
        if b["flutter"] <= 0:
            if b["idx"] == 0:         # down -> flutter up briefly
                b["idx"], b["flutter"] = 1, random.uniform(0.10, 0.25)
            else:                     # up -> settle back down, sit a while
                b["idx"], b["flutter"] = 0, random.uniform(1.5, 4.0)

    def _update_bird(self, dt):
        bd = self._bird
        bd["t"] -= dt
        st = bd["state"]
        if st == "perch":
            if bd["t"] <= 0:         # take off, up and away
                bd["state"] = "away"
                bd["tx"] = bd["x"] + random.uniform(-30, 30)
                bd["ty"] = -24.0
            return
        if st == "gone":
            if bd["t"] <= 0:         # re-enter from the top, head home
                bd["state"] = "return"
                bd["x"] = bd["hx"] + random.uniform(-30, 30)
                bd["y"] = -24.0
            return
        # away / return: move toward the target, wings flapping
        tx, ty = (bd["tx"], bd["ty"]) if st == "away" else (bd["hx"], bd["hy"])
        dx, dy = tx - bd["x"], ty - bd["y"]
        dist = math.hypot(dx, dy)
        step = BIRD_SPEED * dt
        if dist <= step:
            bd["x"], bd["y"] = tx, ty
            if st == "away":
                bd["state"], bd["t"] = "gone", random.uniform(*BIRD_GONE)
            else:
                bd["state"], bd["t"] = "perch", random.uniform(*BIRD_PERCH)
        else:
            bd["x"] += dx / dist * step
            bd["y"] += dy / dist * step
        bd["flap"] -= dt
        if bd["flap"] <= 0:
            bd["fidx"] ^= 1
            bd["flap"] = 0.12

    def _buddy_size(self):
        """Walk-frame size — the anchor box Buddy's other sprites align their feet to."""
        f = self._buddy["frames"][0]
        return f.width(), f.height()

    def _house_open(self):
        return self._open_target > 0.5

    def _buddy_is_inside(self):
        return self._buddy is not None and self._buddy["inside"]

    def _hidden_item(self):
        """The item id Buddy is currently 'wearing' (its sprite is part of his
        interaction animation, e.g. the jump rope), so the placed item is hidden."""
        bu = self._buddy
        if bu is not None and bu["state"] == "act" and bu["goal"]:
            iid = bu["goal"].get("id")
            if iid and BUDDY_INTERACTIONS.get(iid, {}).get("hide_item"):
                return iid
        return None

    def _can_use(self, r):
        """Buddy can use a placed item if it's an interaction with either a Buddy
        pose OR an item clip (a clip-only item, e.g. the chest, plays its own
        animation while Buddy stands idle by it)."""
        if r["id"] == GHOST_HOST and self._shelf_open():
            return False            # the shelf is out of place: not now, Buddy
        return r["id"] in BUDDY_INTERACTIONS and (r["id"] in self._buddy_acts
                                                  or r.get("clip"))

    def _interactive_ext(self):
        """Placed yard items Buddy can use (always reachable — he roams the yard).
        The garden plot's Harvest only counts once the tree is fully grown — no
        sense harvesting an empty patch."""
        return [r for r in self._furniture_ext
                if self._can_use(r)
                and (r["id"] != "deco_gardenplot"
                     or self._tree_stage >= TREE_STAGE_FULL)]

    def _interactive_int(self):
        """Placed indoor items Buddy can use (only while the house is open)."""
        return [r for r in self._furniture if self._can_use(r)]

    def _act_sprite0(self, rec):
        """First frame of Buddy's interaction pose for an item, or his idle frame
        for a clip-only item with no pose (the chest)."""
        seq = self._buddy_acts.get(rec["id"])
        return seq[0] if seq else self._buddy["frames"][BUDDY_IDLE]

    def _act_pos(self, rec):
        """Native top-left where the interaction sprite is drawn: the tuned override
        if any, else centred over the item with its feet at the item's base."""
        if rec["id"] in BUDDY_ACT_PLACEMENT:
            return BUDDY_ACT_PLACEMENT[rec["id"]]
        af = self._act_sprite0(rec)
        item = rec["frames"][0]
        return (rec["x"] + item.width() // 2 - af.width() // 2,
                rec["y"] + item.height() - af.height())

    def _stand_pos(self, rec):
        """Where Buddy's feet end up to use an item (derived from the act sprite pos)."""
        ax, ay = self._act_pos(rec)
        af = self._act_sprite0(rec)
        bw, bh = self._buddy_size()
        return float(ax + af.width() // 2 - bw // 2), float(ay + af.height() - bh)

    # ---- interior navigation -------------------------------------------------
    # HOUSE_FLOORS[i]["y"] is the floor SURFACE — where Buddy's feet (the bottom of
    # his sprite) rest. His position anchor is his top-left, so a floor's top-left
    # y is the surface minus his sprite height.
    def _floor_for_y(self, feet_y):
        """Index of the floor whose surface (feet line) is nearest feet_y."""
        return min(range(len(HOUSE_FLOORS)),
                   key=lambda i: abs(HOUSE_FLOORS[i]["y"] - feet_y))

    def _floor_top(self, i):
        """Top-left y that lands Buddy's feet on floor i's surface."""
        return float(HOUSE_FLOORS[i]["y"] - self._buddy_size()[1])

    def _interior_path(self, from_f, from_x, to_f, to_x):
        """Waypoints (top-left) from one floor to another, routed up/down the stairs."""
        pts, cur = [], from_f
        while cur != to_f:
            if to_f > cur:                       # climb: walk to stair base, go up
                st = HOUSE_STAIRS[cur]
                pts.append((float(st["x_lo"]), self._floor_top(cur)))
                pts.append((float(st["x_hi"]), self._floor_top(cur + 1)))
                cur += 1
            else:                                # descend: walk to stair top, go down
                st = HOUSE_STAIRS[cur - 1]
                pts.append((float(st["x_hi"]), self._floor_top(cur)))
                pts.append((float(st["x_lo"]), self._floor_top(cur - 1)))
                cur -= 1
        pts.append((float(to_x), self._floor_top(to_f)))
        return pts

    # ---- sending Buddy to an interaction -------------------------------------
    def _buddy_go_use(self, rec):
        """Dispatch Buddy to use an item, routing from wherever he currently is —
        outside or already indoors — so re-targeting mid-trip doesn't teleport him
        out to the lawn and back."""
        bu = self._buddy
        iid = rec["id"]
        bh = self._buddy_size()[1]
        bu["act_pos"] = self._act_pos(rec)
        sx, sy = self._stand_pos(rec)
        if iid in EXTERIOR:
            if bu["inside"]:
                # leave the house first, then cross the yard to the item
                bu["goal"] = {"kind": "ext_act", "id": iid, "phase": "exiting", "stand": (sx, sy)}
                bu["path"] = self._path_to_door()
            else:
                bu["goal"] = {"kind": "ext_act", "id": iid, "phase": "go", "stand": (sx, sy)}
                bu["path"] = [(sx, sy)]
        else:
            tf = self._floor_for_y(sy + bh)
            if bu["inside"]:
                # already indoors — walk straight to the new item via the stairs
                cf = self._floor_for_y(bu["y"] + bh)
                bu["goal"] = {"kind": "int_act", "id": iid, "phase": "inside", "stand": (sx, sy)}
                bu["path"] = self._interior_path(cf, bu["x"], tf, sx)
            else:
                bu["goal"] = {"kind": "int_act", "id": iid, "phase": "approach", "stand": (sx, sy)}
                bu["path"] = [(float(HOUSE_DOOR_X), float(BUDDY_DOOR_LAWN_Y))]
        bu["state"], bu["fidx"], bu["wt"] = "walk", 0, 0.0
        if not bu["path"]:                       # already standing on the target
            self._buddy_arrived()

    def _begin_act(self, iid):
        bu = self._buddy
        spec = BUDDY_INTERACTIONS[iid]
        bu["state"] = "act"
        bu["act_frames"] = self._buddy_acts.get(iid) or [bu["frames"][BUDDY_IDLE]]
        # Frame timing: an interaction may define an explicit (frame, seconds)
        # sequence (SleepBed's hand-tuned breath), else a uniform frame_ms with
        # an optional start frame. Painting/advance mod by frame count, so an
        # out-of-range frame index is harmless.
        bu["act_seq"] = spec.get("seq")
        if bu["act_seq"]:
            bu["act_seq_i"] = 0
            bu["act_idx"], bu["act_wt"] = bu["act_seq"][0][0], bu["act_seq"][0][1]
        else:
            bu["act_frame_ms"] = spec.get("frame_ms", BUDDY_ACT_FRAME_MS)
            bu["act_idx"], bu["act_wt"] = spec.get("start_frame", 0), bu["act_frame_ms"] / 1000.0
        bu["act_t"] = random.uniform(*spec["dur"])
        # If the item has a triggered clip, start it playing from frame 0.
        rec = self._rec_by_id(iid)
        bu["act_rec"] = rec if (rec is not None and rec.get("clip")) else None
        if bu["act_rec"] is not None:
            rec["clip_idx"], rec["clip_wt"] = 0, ITEM_ANIM_FRAME_MS / 1000.0
        if spec.get("sound"):
            get_audio_manager().play(spec["sound"])

    def _current_floor(self):
        return self._floor_for_y(self._buddy["y"] + self._buddy_size()[1])

    def _path_to_door(self):
        """Waypoints from Buddy's current floor down to the ground-floor door."""
        bu = self._buddy
        return (self._interior_path(self._current_floor(), bu["x"], 0, float(HOUSE_DOOR_X))
                + [(float(HOUSE_DOOR_X), self._floor_top(0))])

    def _step_outside(self):
        """Cross the threshold back to the yard (door sfx + reposition)."""
        bu = self._buddy
        get_audio_manager().play(SOUND_PET_DOOR_CLOSE)
        bu["inside"] = False
        bu["x"], bu["y"] = float(HOUSE_DOOR_X), float(BUDDY_DOOR_LAWN_Y)

    def _buddy_wander_inside(self):
        """Amble to a random spot on the current floor (stays indoors)."""
        bu = self._buddy
        fl = HOUSE_FLOORS[self._current_floor()]
        bu["goal"] = None
        bu["path"] = [(random.uniform(fl["x0"], fl["x1"]), self._floor_top(self._current_floor()))]
        bu["state"], bu["fidx"], bu["wt"] = "walk", 0, 0.0

    def _buddy_leave_house(self):
        """Head down the stairs and out the front door."""
        bu = self._buddy
        bu["goal"] = {"kind": "leave"}
        bu["path"] = self._path_to_door()
        bu["state"], bu["fidx"], bu["wt"] = "walk", 0, 0.0

    def _update_buddy(self, dt):
        bu = self._buddy
        bu["t"] -= dt
        state = bu["state"]
        if state == "act":                       # performing an interaction in place
            bu["act_t"] -= dt
            bu["act_wt"] -= dt
            if bu["act_wt"] <= 0 and bu["act_frames"]:
                if bu.get("act_seq"):
                    bu["act_seq_i"] = (bu["act_seq_i"] + 1) % len(bu["act_seq"])
                    step = bu["act_seq"][bu["act_seq_i"]]
                    bu["act_idx"], bu["act_wt"] = step[0], step[1]
                else:
                    bu["act_idx"] = (bu["act_idx"] + 1) % len(bu["act_frames"])
                    bu["act_wt"] = bu.get("act_frame_ms", BUDDY_ACT_FRAME_MS) / 1000.0
            if bu.get("act_rec") is not None:    # animate the item alongside Buddy
                self._advance_clip(bu["act_rec"], dt)
            if bu["act_t"] <= 0:
                self._buddy_act_done()
            return
        if state == "idle":
            if bu["t"] <= 0:
                self._buddy_decide()
            return
        # walking: follow the waypoint queue, then resolve what's next
        if not bu["path"]:
            self._buddy_arrived()
            return
        tx, ty = bu["path"][0]
        dx, dy = tx - bu["x"], ty - bu["y"]
        dist = math.hypot(dx, dy)
        step = BUDDY_SPEED * dt
        if abs(dx) > 0.5:
            bu["facing"] = "left" if dx < 0 else "right"
        if dist <= step:
            bu["x"], bu["y"] = tx, ty
            bu["path"].pop(0)
            if not bu["path"]:
                self._buddy_arrived()
        else:
            bu["x"] += dx / dist * step
            bu["y"] += dy / dist * step
            bu["wt"] -= dt
            if bu["wt"] <= 0:
                bu["fidx"] = (bu["fidx"] + 1) % 4
                bu["wt"] = BUDDY_WALK_MS / 1000.0

    def _buddy_decide(self):
        """Idle Buddy picks his next move based on where he is. Indoors he does
        another indoor item, potters around, or heads out — he never strolls to a
        yard spot while inside (that would walk him through the walls). Outdoors he
        uses a yard item (or an open-house indoor item) or strolls the lawn."""
        bu = self._buddy
        if bu["inside"]:
            indoor = self._interactive_int()
            r = random.random()
            if indoor and r < BUDDY_INTERACT_CHANCE:
                self._buddy_go_use(random.choice(indoor))
            elif r < 0.65:
                self._buddy_wander_inside()
            else:
                self._buddy_leave_house()
        else:
            usable = self._interactive_ext() + (self._interactive_int() if self._house_open() else [])
            if usable and random.random() < BUDDY_INTERACT_CHANCE:
                self._buddy_go_use(random.choice(usable))
            else:
                bu["goal"] = None
                bu["path"] = [(random.uniform(*BUDDY_X), random.uniform(*BUDDY_Y))]
                bu["state"], bu["fidx"], bu["wt"] = "walk", 0, 0.0

    def _buddy_arrived(self):
        """A walk finished — figure out the next phase from the current goal."""
        bu = self._buddy
        g = bu["goal"]
        if g is None:                            # finished a stroll / indoor amble
            bu["state"] = "idle"
            bu["t"] = random.uniform(*BUDDY_PAUSE)
            return
        if g["kind"] == "leave":                 # reached the door from inside -> out
            self._step_outside()
            bu["goal"], bu["state"] = None, "idle"
            bu["t"] = random.uniform(*BUDDY_PAUSE)
            return
        if g["kind"] == "ext_act":
            if g.get("phase") == "exiting":      # was indoors -> step out, cross yard
                self._step_outside()
                g["phase"] = "go"
                bu["path"] = [g["stand"]]
                bu["state"], bu["fidx"], bu["wt"] = "walk", 0, 0.0
            else:                                # reached a yard item
                self._begin_act(g["id"])
            return
        # interior interaction
        if g["phase"] == "approach":             # at the door on the lawn -> step inside
            get_audio_manager().play(SOUND_PET_DOOR_OPEN)
            bu["inside"] = True
            bu["x"], bu["y"] = float(HOUSE_DOOR_X), self._floor_top(0)
            sx, sy = g["stand"]
            feet = sy + self._buddy_size()[1]
            # End on the item's floor; the interaction sprite (drawn at its own tuned
            # position) takes over from there, so no floating final step.
            bu["path"] = self._interior_path(0, bu["x"], self._floor_for_y(feet), sx)
            g["phase"] = "inside"
            bu["state"], bu["fidx"], bu["wt"] = "walk", 0, 0.0
            if not bu["path"]:
                self._begin_act(g["id"])
        elif g["phase"] == "inside":             # reached the indoor item
            self._begin_act(g["id"])

    def _buddy_act_done(self):
        """Interaction finished — go idle right where he is (indoors or out) and let
        _buddy_decide choose the next thing, so he doesn't march out and back in
        between two indoor tasks."""
        bu = self._buddy
        rec = bu.get("act_rec")              # let the item settle back to its still
        if rec is not None:
            rec["clip_idx"] = None
        bu["act_rec"] = None
        bu["goal"] = None
        bu["state"] = "idle"
        bu["t"] = random.uniform(*BUDDY_PAUSE)

    def _tree_stage_from_settings(self):
        """Current tree growth stage (0 = none .. 5 = full). Falls back to full
        when there's no settings (tests)."""
        if self.settings is not None and hasattr(self.settings, "get_tree_stage"):
            return self.settings.get_tree_stage()
        return TREE_STAGE_FULL

    def refresh(self):
        """Re-read the equipped wallpaper + owned furniture + agents + tree growth."""
        self._load_background()
        self._load_furniture()
        self._load_agents()
        prev_stage = self._tree_stage
        self._tree_stage = self._tree_stage_from_settings()
        # Chime when the tree has grown a stage since we last looked (and we're
        # actually on-screen to see it).
        if prev_stage is not None and self._tree_stage > prev_stage and self.isVisible():
            get_audio_manager().play(SOUND_PET_VOICE)
        self.update()
