"""The floor lock: outlines follow a nudged camera, matched to a reference
picture with no tags."""

import math

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
ImageDraw = pytest.importorskip("PIL.ImageDraw")

from robogame_sim import floor_lock, vision  # noqa: E402

WIDTH, HEIGHT = 640, 360
FLOOR = [[0.25, 0.2], [0.78, 0.22], [0.8, 0.85], [0.22, 0.8], [0.18, 0.5]]
ZONE = [[0.4, 0.4], [0.5, 0.4], [0.5, 0.5], [0.4, 0.5]]


def arena_picture(seed=3):
    """A made-up arena seen from above: busy walls round a dark floor with
    lines and a few pucks, BGR uint8."""
    rng = np.random.default_rng(seed)
    image = Image.new("RGB", (WIDTH, HEIGHT), (150, 140, 130))
    pen = ImageDraw.Draw(image)
    for _ in range(140):
        x, y = rng.integers(0, WIDTH), rng.integers(0, HEIGHT)
        w, h = rng.integers(6, 40), rng.integers(6, 40)
        shade = tuple(int(v) for v in rng.integers(0, 255, 3))
        if rng.random() < 0.5:
            pen.rectangle([x, y, x + w, y + h], fill=shade)
        else:
            pen.ellipse([x, y, x + w, y + h], fill=shade)
    pen.polygon([(u * WIDTH, v * HEIGHT) for u, v in FLOOR], fill=(40, 40, 45))
    for i in range(1, 6):
        x = (0.25 + 0.09 * i) * WIDTH
        pen.line([(x, 0.25 * HEIGHT), (x + 8, 0.78 * HEIGHT)],
                 fill=(220, 220, 220), width=2)
    for u, v, colour in ((0.45, 0.45, (0, 0, 220)), (0.6, 0.6, (0, 200, 0)),
                         (0.35, 0.7, (220, 0, 0))):
        pen.ellipse([u * WIDTH - 9, v * HEIGHT - 9, u * WIDTH + 9,
                     v * HEIGHT + 9], fill=colour)
    return np.asarray(image)[:, :, ::-1].copy()


def nudge(degrees, dx, dy):
    """The px move of a camera turned degrees about the picture's centre
    and slid (dx, dy) px: a 3x3 matrix, reference px to live px."""
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    cx, cy = WIDTH / 2, HEIGHT / 2
    return np.array([[c, -s, cx - c * cx + s * cy + dx],
                     [s, c, cy - s * cx - c * cy + dy],
                     [0, 0, 1.0]])


def nudged(picture, matrix):
    """picture as the camera sees it after the move matrix."""
    back = np.linalg.inv(matrix)
    data = tuple((back[:2] / back[2, 2]).ravel())
    image = Image.fromarray(picture[:, :, ::-1].copy())
    moved = image.transform((WIDTH, HEIGHT), Image.AFFINE, data,
                            resample=Image.BILINEAR, fillcolor=(90, 90, 90))
    return np.asarray(moved)[:, :, ::-1].copy()


def worst_px(found, truth, points):
    """The furthest any of points (shares) lands from where it should, px."""
    px = [[u * WIDTH, v * HEIGHT] for u, v in points]
    want = floor_lock.move(truth, px)
    got = [[u * WIDTH, v * HEIGHT] for u, v in floor_lock.move(found, points)]
    return max(math.hypot(a[0] - b[0], a[1] - b[1])
               for a, b in zip(want, got))


@pytest.mark.parametrize("degrees, dx, dy", [
    (0, 14, -9), (3, -6, 10), (-4.5, 18, 6)])
def test_edges_realign_a_shifted_and_turned_picture(degrees, dx, dy):
    """The backup, numpy only: within 3 px of where the floor went."""
    reference = arena_picture()
    truth = nudge(degrees, dx, dy)
    ref_small = floor_lock.grey_small(reference, floor_lock.EDGE_DIM)
    live_small = floor_lock.grey_small(nudged(reference, truth),
                                       floor_lock.EDGE_DIM)
    matrix, peak = floor_lock.match_edges(floor_lock.edges(ref_small),
                                          live_small)
    assert matrix is not None, peak
    size = (ref_small.shape[1], ref_small.shape[0])
    shares = floor_lock.to_shares(matrix, size, size)
    assert floor_lock.sane(shares)
    assert worst_px(shares, truth, FLOOR + ZONE) < 3.0


@pytest.mark.parametrize("degrees, dx, dy", [
    (0, 14, -9), (3, -6, 10), (-4.5, 18, 6)])
def test_features_realign_a_shifted_and_turned_picture(degrees, dx, dy):
    pytest.importorskip("cv2")
    reference = arena_picture()
    truth = nudge(degrees, dx, dy)
    lock = floor_lock.FloorLock()
    key = floor_lock.outline_key([{"kind": "floor", "points": FLOOR}], None)
    lock.check(reference, key)
    shift = lock.check(nudged(reference, truth), key)
    assert lock.method == "features", lock.detail
    assert lock.state == "following"
    assert worst_px(shift, truth, FLOOR + ZONE) < 3.0


def test_lock_follows_then_takes_a_new_reference(monkeypatch, tmp_path):
    """Through FloorLock with features off: edges carry it, a still camera
    reads as locked, new outlines take a new reference, and the reference
    is kept on disk for the next start."""
    monkeypatch.setattr(floor_lock, "cv2", None)
    reference = arena_picture()
    path = str(tmp_path / "floor_reference.npz")
    lock = floor_lock.FloorLock(path)
    key = floor_lock.outline_key([{"kind": "floor", "points": FLOOR}], None)
    assert lock.check(reference, key) is None
    assert lock.state == "locked" and lock.status()["reference"]
    lock.check(reference, key)
    assert lock.state == "locked" and lock.method == "edges"
    truth = nudge(2, 12, -7)
    shift = lock.check(nudged(reference, truth), key)
    assert lock.state == "following"
    assert worst_px(shift, truth, FLOOR) < 3.0
    # A fresh start finds the reference kept for these outlines...
    again = floor_lock.FloorLock(path)
    shift = again.check(nudged(reference, truth), key)
    assert again.detail == "reference picture loaded"
    shift = again.check(nudged(reference, truth), key)
    assert worst_px(shift, truth, FLOOR) < 3.0
    # ...but new outlines are taken on the picture as it is now.
    new_key = floor_lock.outline_key([{"kind": "floor", "points": ZONE}],
                                     None)
    assert lock.check(nudged(reference, truth), new_key) is None
    # No outlines: nothing to lock.
    lock.check(reference, floor_lock.outline_key([], None))
    assert lock.state == "no floor"


def test_lost_keeps_the_last_place_and_tags_can_step_in(monkeypatch):
    monkeypatch.setattr(floor_lock, "cv2", None)
    reference = arena_picture()
    key = floor_lock.outline_key([{"kind": "floor", "points": FLOOR}], None)
    tags = [(500, 300), (500, 60), (140, 60), (140, 300)]
    lock = floor_lock.FloorLock()
    lock.check(reference, key, tags)
    truth = nudge(0, 10, 5)
    shift = lock.check(nudged(reference, truth), key)
    noise = np.random.default_rng(1).integers(0, 255, reference.shape,
                                              np.uint8)
    assert lock.check(noise, key, use_tags=False) is shift
    assert lock.state == "lost"
    moved = [(x + 10, y + 5) for x, y in tags]
    found = lock.check(noise, key, moved, use_tags=True)
    assert lock.method == "tags" and lock.state == "following"
    assert worst_px(found, truth, FLOOR) < 0.5


def test_a_wild_match_is_not_taken():
    assert floor_lock.sane(np.eye(3))
    flipped = np.diag([-1.0, 1.0, 1.0])
    flipped[0, 2] = 1.0
    assert not floor_lock.sane(flipped)
    far = np.eye(3)
    far[0, 2] = 0.4
    assert not floor_lock.sane(far)
    assert not floor_lock.sane(np.diag([2.0, 2.0, 1.0]))


def test_vision_moves_outlines_and_arena_with_the_camera(monkeypatch):
    """The Vision tab gives the outlines and the corners as they are on
    the picture now, while what is saved stays put."""
    monkeypatch.setattr(floor_lock, "cv2", None)
    seen = vision.Vision()
    seen.set_outlines({"outlines": [
        {"kind": "floor", "points": FLOOR},
        {"kind": "zone", "id": "zone-1", "points": ZONE}]})
    saved = [list(map(list, o["points"])) for o in seen.outlines]
    reference = arena_picture()
    seen.check_lock(reference)
    assert seen.state()["lock"]["state"] == "locked"
    truth = nudge(-2, 15, 8)
    seen.check_lock(nudged(reference, truth))
    state = seen.state()
    assert state["lock"]["state"] == "following"
    assert state["lock"]["moved_px"] > 10
    zone = next(o for o in state["outlines"] if o["id"] == "zone-1")
    want = floor_lock.move(truth, [[u * WIDTH, v * HEIGHT] for u, v in ZONE])
    for (u, v), (x, y) in zip(zone["points"], want):
        assert math.hypot(u * WIDTH - x, v * HEIGHT - y) < 3.0
    assert [o["points"] for o in seen.outlines] == saved
    corners = state["hand_corners"]
    want = floor_lock.move(truth, [[u * WIDTH, v * HEIGHT]
                                   for u, v in seen.hand_corners])
    for (u, v), (x, y) in zip(corners, want):
        assert math.hypot(u * WIDTH - x, v * HEIGHT - y) < 3.0
    # Saving the outlines as they are now takes a new reference there.
    seen.set_outlines({"outlines": state["outlines"]})
    seen.check_lock(nudged(reference, truth))
    assert seen.floor_shift is None
    assert seen.state()["lock"]["state"] == "locked"
    # Turned off, nothing moves.
    seen.change({"floor_lock": False})
    seen.check_lock(reference)
    assert seen.state()["lock"]["state"] == "off"
    assert seen.floor_shift is None
