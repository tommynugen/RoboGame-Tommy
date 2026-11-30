"""Robots from CAD files, for the 2D match sim. No ROS.

A robot is a small JSON (RobotSpec) plus, when you have one, its CAD file:

    name, drivetrain ("differential" or "mecanum"), wheel_diameter (m),
    track_width (m), mass (kg), length and width (m), max_rpm,
    drive_force (N), axle_offset (m), units, up, forward

The footprint is made from the STL: every vertex dropped flat onto the
floor, then the convex hull of those points, in metres, with the origin on
the drive axle (the middle between the wheels) and the robot facing +x.
That outline is what the sim uses for walls, other robots and pucks. A hull
is a safe stand-in: a robot with a notch for pucks counts as filled in. With
no STL, the footprint is a length x width box.

File formats are modular: a reader is a function from file bytes to
triangles, registered in READERS under its file extension: STL, OBJ, 3MF
and STEP (STEP needs the optional cadquery package). The arena editor can
use the same readers.

Units: metres, kilograms, radians; heading 0 is +x, counter-clockwise.
"""

import base64
import json
import math
import os
import re

import numpy as np

from robogame_sim import arena_layout
from robogame_sim.terrain import parse_stl

# Biggest CAD file taken, in bytes.
MAX_FILE = 64 * 1024 * 1024
# A footprint has at most this many corners, so the sim stays quick.
MAX_CORNERS = 24
UNITS = {"mm": 0.001, "cm": 0.01, "inch": 0.0254, "m": 1.0}
DRIVETRAINS = ("differential", "mecanum")
FORWARD = {"+x": 0.0, "+y": math.pi / 2, "-x": math.pi, "-y": -math.pi / 2}
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}$")

# Formats still to add, and what to read them with.
README_FORMATS = {
    ".iges": "cadquery, if anyone needs it",
}

STEP_HELP = ("STEP files need the cadquery package (pip install cadquery); "
             "until it is installed, export the robot as STL, OBJ or 3MF")
# 3MF unit names, in mm. Triangles from a 3MF are given in mm.
MF_UNITS = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0,
            "inch": 25.4, "foot": 304.8, "meter": 1000.0}


def read_stl(data):
    """Triangles, shape (n, 3, 3), of STL bytes (binary or ASCII)."""
    try:
        return parse_stl(data)
    except ValueError:
        return np.zeros((0, 3, 3))


def read_obj(data):
    """Triangles of OBJ bytes (a text file: v lines and f lines). Faces with
    more than 3 corners are cut into triangles. OBJ has no units."""
    verts, faces = [], []
    for line in data.decode("utf-8", "replace").splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == "v" and len(words) >= 4:
            try:
                verts.append([float(w) for w in words[1:4]])
            except ValueError:
                return np.zeros((0, 3, 3))
        elif words[0] == "f" and len(words) >= 4:
            try:
                # "3", "3/1" or "3//2"; negative counts back from the end.
                idx = [int(w.split("/")[0]) for w in words[1:]]
            except ValueError:
                return np.zeros((0, 3, 3))
            idx = [i - 1 if i > 0 else len(verts) + i for i in idx]
            for k in range(1, len(idx) - 1):
                faces.append((idx[0], idx[k], idx[k + 1]))
    if not verts or not faces:
        return np.zeros((0, 3, 3))
    verts = np.array(verts)
    faces = np.array(faces)
    if faces.min() < 0 or faces.max() >= len(verts):
        return np.zeros((0, 3, 3))
    return verts[faces]


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _mf_matrix(text):
    """A 3MF transform (12 numbers, row-vector form) as a 4 x 4 matrix."""
    m = np.eye(4)
    if text:
        v = [float(x) for x in text.split()]
        if len(v) == 12:
            m[:3, :3] = np.array(v[:9]).reshape(3, 3).T
            m[:3, 3] = v[9:]
    return m


def read_3mf(data):
    """Triangles of 3MF bytes (a zip of XML), in mm: the file's unit is
    read, so there is no guess. Build items and components are placed with
    their transforms."""
    import io
    import xml.etree.ElementTree as ET
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".model")]
            if not names:
                return np.zeros((0, 3, 3))
            root = ET.fromstring(z.read(
                next((n for n in names if n.lower() == "3d/3dmodel.model"),
                     names[0])))
    except (zipfile.BadZipFile, ET.ParseError, ValueError, KeyError):
        return np.zeros((0, 3, 3))
    scale = MF_UNITS.get(root.get("unit", "millimeter"), 1.0)
    objects, build = {}, []
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "object":
            objects[el.get("id")] = el
        elif tag == "item":
            build.append(el)

    def triangles(obj, matrix, depth=0):
        out = []
        if depth > 8:
            return out
        for el in obj.iter():
            tag = _local(el.tag)
            if tag == "mesh":
                verts = np.array([[float(v.get(a)) for a in "xyz"]
                                  for v in el.iter() if _local(v.tag)
                                  == "vertex"]).reshape(-1, 3)
                tris = np.array([[int(t.get(a)) for a in ("v1", "v2", "v3")]
                                 for t in el.iter() if _local(t.tag)
                                 == "triangle"]).reshape(-1, 3)
                if len(tris) and (tris.min() < 0 or tris.max() >= len(verts)):
                    raise ValueError("bad triangle index")
                if len(tris):
                    flat = verts[tris].reshape(-1, 3)
                    flat = flat @ matrix[:3, :3].T + matrix[:3, 3]
                    out.append(flat.reshape(-1, 3, 3))
            elif tag == "component" and el.get("objectid") in objects:
                out += triangles(objects[el.get("objectid")],
                                 matrix @ _mf_matrix(el.get("transform")),
                                 depth + 1)
        return out

    try:
        parts = []
        for item in build or objects.values():
            obj = objects.get(item.get("objectid")) if build else item
            if obj is not None:
                matrix = _mf_matrix(item.get("transform")) if build \
                    else np.eye(4)
                parts += triangles(obj, matrix)
    except (ValueError, TypeError):
        return np.zeros((0, 3, 3))
    return np.concatenate(parts) * scale if parts else np.zeros((0, 3, 3))


def read_step(data):
    """Triangles of STEP bytes, in mm, with cadquery (OpenCascade) cutting
    the surfaces into triangles. Not installed: a clear error."""
    try:
        import cadquery as cq
    except ImportError:
        raise ValueError(STEP_HELP) from None
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "robot.step")
        with open(path, "wb") as file:
            file.write(data)
        try:
            shape = cq.importers.importStep(path).val()
            verts, tris = shape.tessellate(0.1)
        except Exception as err:
            raise ValueError(f"could not read that STEP file: {err}") from None
    if not tris:
        return np.zeros((0, 3, 3))
    verts = np.array([[v.x, v.y, v.z] for v in verts])
    return verts[np.array(tris)]


# extension -> reader(bytes) -> triangles in the file's own units (3MF and
# STEP: in mm).
READERS = {".stl": read_stl, ".obj": read_obj, ".3mf": read_3mf,
           ".step": read_step, ".stp": read_step}


def formats():
    return sorted(READERS)


def read_triangles(filename, data):
    """The triangles in a CAD file's bytes, by its extension."""
    ext = os.path.splitext(filename or "")[1].lower() or ".stl"
    if len(data) > MAX_FILE:
        raise ValueError(f"that file is over {MAX_FILE // 2 ** 20} MB")
    reader = READERS.get(ext)
    if reader is None:
        hint = README_FORMATS.get(ext)
        raise ValueError(
            f"{ext} files are not read (only {', '.join(formats())}): "
            "export the robot as STL, OBJ, 3MF or STEP from Onshape or "
            "Inventor" + (f"; to come: {hint}" if hint else ""))
    faces = reader(data)
    if not len(faces) or not np.isfinite(faces).all():
        raise ValueError("that file has no triangles in it")
    return faces


def guess_units(extent):
    """Units from a robot's largest size in the file: robots are a few
    inches to a foot or so, which is over 30 in mm, 1 to 30 in inches and
    under 1 in metres."""
    if extent > 30:
        return "mm"
    if extent > 1:
        return "inch"
    return "m"


# The footprint

def convex_hull(points):
    """The convex hull of (x, y) points, counter-clockwise, as a list of
    (x, y). Andrew's monotone chain."""
    pts = sorted(set((round(float(x), 6), round(float(y), 6))
                     for x, y in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def area(poly):
    return 0.5 * sum(a[0] * b[1] - b[0] * a[1]
                     for a, b in zip(poly, poly[1:] + poly[:1]))


def simplify(poly, corners=MAX_CORNERS):
    """Fewer corners: drop the one whose removal loses the least area,
    until there are at most `corners`. The outline stays convex."""
    poly = list(poly)
    while len(poly) > corners:
        n = len(poly)
        loss = [abs(area([poly[i - 1], poly[i], poly[(i + 1) % n]]))
                for i in range(n)]
        del poly[loss.index(min(loss))]
    return poly


def box_outline(length, width):
    h, w = length / 2, width / 2
    return [(-h, -w), (h, -w), (h, w), (-h, w)]


def footprint(faces, units="auto", up="z", forward="+x", axle_offset=0.0):
    """The outline of triangles (n, 3, 3) as a dict: "outline" (corners in
    metres, origin on the axle, facing +x), "units" used, and the size
    ("length", "width", "height")."""
    if up not in ("z", "y"):
        raise ValueError("up must be z or y")
    if forward not in FORWARD:
        raise ValueError(f"forward must be one of {', '.join(FORWARD)}")
    faces = np.asarray(faces, dtype=float)
    if up == "y":
        faces = faces[..., [0, 2, 1]] * np.array([1.0, -1.0, 1.0])
    pts = faces.reshape(-1, 3)
    if units == "auto":
        units = guess_units(float(np.ptp(pts, axis=0).max()))
    if units not in UNITS:
        raise ValueError(f"units must be auto or one of {', '.join(UNITS)}")
    pts = pts * UNITS[units]
    height = float(np.ptp(pts[:, 2]))
    turn = -FORWARD[forward]
    c, s = math.cos(turn), math.sin(turn)
    flat = [(c * x - s * y, s * x + c * y) for x, y in pts[:, :2]]
    hull = convex_hull(flat)
    if len(hull) < 3 or abs(area(hull)) < 1e-6:
        raise ValueError("that file has no area seen from above: "
                         "try up = y, or other units")
    xs, ys = [p[0] for p in hull], [p[1] for p in hull]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    outline = simplify([(x - cx - axle_offset, y - cy) for x, y in hull])
    return {"outline": [[round(x, 5), round(y, 5)] for x, y in outline],
            "units": units, "height": round(height, 4),
            "length": round(max(xs) - min(xs), 4),
            "width": round(max(ys) - min(ys), 4)}


# The robot

class RobotSpec:
    """A robot's config. Missing values get defaults; check() says what is
    wrong. as_dict() is what is saved."""

    FIELDS = {"name": "robot", "drivetrain": "differential",
              "wheel_diameter": 0.065, "track_width": 0.14, "mass": 1.5,
              "length": 0.18, "width": 0.16, "max_rpm": 150.0,
              "drive_force": 4.0, "axle_offset": 0.0, "units": "auto",
              "up": "z", "forward": "+x", "source": "", "outline": None,
              "height": 0.0}

    def __init__(self, **values):
        unknown = set(values) - set(self.FIELDS)
        if unknown:
            raise ValueError(f"unknown robot setting: {sorted(unknown)[0]}")
        for key, default in self.FIELDS.items():
            setattr(self, key, values.get(key, default))
        self.check()

    def check(self):
        if not NAME.match(str(self.name)):
            raise ValueError("the name is 1 to 40 letters, digits, spaces, "
                             "- _ .")
        if self.drivetrain not in DRIVETRAINS:
            raise ValueError("drivetrain must be "
                             + " or ".join(DRIVETRAINS))
        for key, low, high in (("wheel_diameter", 0.01, 0.3),
                               ("track_width", 0.03, 0.6),
                               ("mass", 0.05, 30), ("length", 0.03, 0.9),
                               ("width", 0.03, 0.9), ("max_rpm", 5, 2000),
                               ("drive_force", 0.1, 200),
                               ("axle_offset", -0.3, 0.3)):
            try:
                value = float(getattr(self, key))
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a number") from None
            if not low <= value <= high:
                raise ValueError(f"{key} must be between {low} and {high}")
            setattr(self, key, value)
        if self.outline is not None and len(self.outline) < 3:
            raise ValueError("the outline needs 3 corners or more")

    @property
    def top_speed(self):
        """Wheel rim speed at full rpm, m/s."""
        return math.pi * self.wheel_diameter * self.max_rpm / 60

    @property
    def top_turn(self):
        """Fastest turn on the spot, rad/s."""
        reach = (self.track_width if self.drivetrain == "differential"
                 else (self.length + self.width) / 2)
        return 2 * self.top_speed / max(reach, 0.01)

    @property
    def accel(self):
        return min(3.0, self.drive_force / self.mass)

    def corners(self):
        if self.outline:
            return [tuple(p) for p in self.outline]
        return box_outline(self.length, self.width)

    def as_dict(self):
        return {key: getattr(self, key) for key in self.FIELDS}

    def summary(self):
        data = self.as_dict()
        data.update(top_speed=round(self.top_speed, 3),
                    top_turn=round(self.top_turn, 3),
                    accel=round(self.accel, 3), corners=self.corners())
        return data


def from_cad(filename, data, **config):
    """A RobotSpec from a CAD file's bytes and the config's values.
    Returns (spec, notes): notes are things worth telling the person, such
    as a size that does not match what they typed."""
    config = {k: v for k, v in config.items() if v not in (None, "")}
    wanted = {k: config.pop(k) for k in ("length", "width") if k in config}
    faces = read_triangles(filename, data)
    shape = footprint(
        faces, config.get("units", "auto"), config.get("up", "z"),
        config.get("forward", "+x"),
        float(config.get("axle_offset", 0.0) or 0.0))
    notes = []
    for key in ("length", "width"):
        if key in wanted and abs(float(wanted[key]) - shape[key]) > (
                0.25 * shape[key]):
            notes.append(f"the file is {shape[key] * 100:.1f} cm {key} but "
                         f"you said {float(wanted[key]) * 100:.1f} cm; the "
                         f"file wins (units {shape['units']}): change the "
                         "units if that is wrong")
    config.update(units=shape["units"], outline=shape["outline"],
                  height=shape["height"], length=shape["length"],
                  width=shape["width"], source=os.path.basename(filename))
    return RobotSpec(**config), notes


# Saved robots: robots/NAME.json beside the layouts, and NAME.stl if there
# is a file to keep.

def robot_dir():
    if os.environ.get("ROBOGAME_ROBOTS"):
        return os.environ["ROBOGAME_ROBOTS"]
    return os.path.join(arena_layout.layout_dirs()[0], "robots")


def file_stem(name):
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", name.strip()).strip("-.")


def save(spec, original=None, folder=None):
    folder = folder or robot_dir()
    os.makedirs(folder, exist_ok=True)
    stem = file_stem(spec.name)
    if not stem:
        raise ValueError("pick another name")
    with open(os.path.join(folder, stem + ".json"), "w") as file:
        json.dump(spec.as_dict(), file, indent=1)
    if original:
        with open(os.path.join(folder, stem + ".cad"), "wb") as file:
            file.write(original)
    return stem


def names(folder=None):
    folder = folder or robot_dir()
    if not os.path.isdir(folder):
        return []
    return sorted(f[:-5] for f in os.listdir(folder) if f.endswith(".json"))


def load(stem, folder=None):
    folder = folder or robot_dir()
    if file_stem(stem) != stem:
        raise ValueError("no such robot")
    try:
        with open(os.path.join(folder, stem + ".json")) as file:
            return RobotSpec(**json.load(file))
    except FileNotFoundError:
        raise ValueError("no such robot") from None


def delete(stem, folder=None):
    folder = folder or robot_dir()
    load(stem, folder)
    for ext in (".json", ".cad"):
        try:
            os.remove(os.path.join(folder, stem + ext))
        except FileNotFoundError:
            pass


def decode(text):
    """File bytes from the page's base64."""
    try:
        return base64.b64decode(text or "", validate=False)
    except ValueError:
        raise ValueError("could not read the file") from None
