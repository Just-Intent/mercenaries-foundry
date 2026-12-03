"""Placement helpers (0.441): where things can stand on a map, and the ways
between them, as a mod's own generators work them out (a mod's tools/make_missions.py
Ground): the nearest open ground to a point (off buildings, trees, the drawn
roads and water), whether a sight line between two points is clear (no
footprint across it, no hill), a path along the drawn roads from one point to
another, and a building of an unnamed layer (GIS buildings: no names in game)
moved to a named layer so missions can target it.

Footprints are each model's own box (the game model's bounds, or the mod's
.glb), turned by the object's yaw; every object of the map's layers with a
model counts (buildings, walls, trees, parked vehicles), people don't."""

import heapq
import json
import math
import re
import struct
from pathlib import Path

MARGIN = 1.5           # metres kept off a footprint
ROAD_PAD = 2.0         # metres kept off a road's tarmac
ASPHALT = 0.44         # a road decal's tarmac, as a share of its span (content.ASPHALT)
CELL = 50.0


def _glb_box(path):
    """((minx, miny, minz), (maxx, maxy, maxz)) over a .glb's meshes (POSITION accessors' min/max)."""
    b = path.read_bytes()
    jl = struct.unpack_from("<I", b, 12)[0]
    doc = json.loads(b[20:20 + jl])
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for me in doc.get("meshes", []):
        for prim in me.get("primitives", []):
            a = doc["accessors"][prim["attributes"]["POSITION"]]
            if "min" in a:
                lo = [min(x, y) for x, y in zip(lo, a["min"])]
                hi = [max(x, y) for x, y in zip(hi, a["max"])]
    return None if lo[0] == math.inf else (tuple(lo), tuple(hi))


def _inside(poly, x, z):
    inside = False
    for (ax, az), (bx, bz) in zip(poly, poly[1:] + poly[:1]):
        if (az > z) != (bz > z) and x < ax + (z - az) * (bx - ax) / (bz - az):
            inside = not inside
    return inside


class Placement:
    """One map's footprints, roads and water (built once; Scene keeps it until the map's files change)."""

    def __init__(self, scene, map_name):
        self.scene, self.map = scene, map_name.lower()
        self.mod = Path(scene.mod)
        self._boxes = {}
        self.objs = []            # (x, z, yaw radians, (minx, minz, maxx, maxz), name, layer)
        self.water = []           # (polygon [(x, z)], height)
        self._footprints()
        self.roads = self._roads()
        self.cells = {}
        for ob in self.objs:
            r = max(abs(v) for v in ob[3]) + MARGIN
            for cx in range(int((ob[0] - r) // CELL), int((ob[0] + r) // CELL) + 1):
                for cz in range(int((ob[1] - r) // CELL), int((ob[1] + r) // CELL) + 1):
                    self.cells.setdefault((cx, cz), []).append(ob)

    # ------------------------------------------------------------ what's there
    def box(self, model):
        """A model's (minx, minz, maxx, maxz): the mod's .glb, a re-skin's base, or the game's."""
        key = model.lower()
        if key in self._boxes:
            return self._boxes[key]
        got = None
        own = self.mod / "models" / f"{model}.glb"
        spec = self.mod / "models" / f"{model}.new.json"
        try:
            if own.is_file():
                got = _glb_box(own)
            elif spec.is_file():
                base = json.loads(spec.read_text(encoding="utf-8")).get("base")
                if base:
                    self._boxes[key] = self.box(str(base))
                    return self._boxes[key]
            if got is None:
                from .. import model as mdl
                got = mdl.decode(*mdl.find(self.scene.archives, model)).bounds
        except Exception:                  # noqa: BLE001 - a model it can't read: no footprint
            got = None
        self._boxes[key] = None if got is None else (got[0][0], got[0][2], got[1][0], got[1][2])
        return self._boxes[key]

    def _layers(self):
        """The mod's layer files on this map (encounters/*.json with "map")."""
        d = self.mod / "encounters"
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if isinstance(doc, dict) and str(doc.get("map", "")).lower() == self.map:
                yield f, doc

    def _footprints(self):
        for f, doc in self._layers():
            for o in doc.get("objects") or []:
                pos = o.get("position")
                geo = (o.get("set") or {}).get("GeometryFile")
                frm = str(o.get("from") or "")
                # models only: a template's object (a vehicle, an aircraft, someone) moves
                model = (geo or frm[6:]) if frm.startswith("model:") else None
                if not pos or not model:
                    continue
                b = self.box(model)
                if b:
                    self.objs.append((float(pos[0]), float(pos[2]), math.radians(float(o.get("yaw") or 0)), b,
                                      o.get("name"), f.stem))
            for name, z in (doc.get("boundaries") or {}).items():
                self._water(z)
        try:
            game = self.scene.objects(self.map)
        except Exception:                  # noqa: BLE001 - a new map: none of the game's
            game = []
        for o in game:
            if not o.get("model"):
                continue
            b = self.box(o["model"])
            if b:
                rot = o.get("rotation") or [1, 0, 0, 0, 1, 0, 0, 0, 1]
                self.objs.append((o["position"][0], o["position"][2], math.atan2(rot[2], rot[0]), b, o.get("name"),
                                  o.get("layer")))
        bf = self.mod / "maps" / self.map / "boundaries.json"
        if bf.is_file():
            for z in (json.loads(bf.read_text(encoding="utf-8")).get("boundaries") or {}).values():
                self._water(z)

    def _water(self, z):
        props = z.get("properties") or {}
        if str(props.get("type", "")).lower() == "water" and props.get("height") is not None and z.get("points"):
            self.water.append(([(float(p[0]), float(p[2])) for p in z["points"]], float(props["height"])))

    def _roads(self):
        p = self.mod / "terrain" / f"{self.map}.decals.json"
        if not p.is_file():
            return []
        doc = json.loads(p.read_text(encoding="utf-8"))
        # 0.442: "ribbons" (mesh-only roads) are roads too
        return [(float(r.get("span") or 8), [(float(q[0]), float(q[1])) for q in r["points"]], r.get("texture", ""))
                for r in (doc.get("roads") or []) + (doc.get("ribbons") or [])
                if len(r.get("points") or []) >= 2 and float(r.get("priority", 0)) >= 0]

    # ------------------------------------------------------------ tests
    def y(self, x, z):
        """The ground's height (bilinear, as Scene.height_at, with the heights unpacked once)."""
        if not hasattr(self, "_h"):
            try:
                meta, raw = self.scene.terrain(self.map)
                self._h = (meta, struct.unpack(f"<{meta['size'] ** 2}f", raw))
            except Exception:              # noqa: BLE001 - no ground to read: Scene's own answer
                self._h = None
        if self._h is None:
            return self.scene.height_at(self.map, x, z)
        meta, heights = self._h
        n, sp = meta["size"], meta["spacing"]
        fx, fz = (x - meta["x0"]) / sp, (z - meta["z0"]) / sp
        ix, iz = max(0, min(n - 2, int(fx))), max(0, min(n - 2, int(fz)))
        tx, tz = min(1.0, max(0.0, fx - ix)), min(1.0, max(0.0, fz - iz))
        h = lambda c, r: heights[r * n + c]
        top = h(ix, iz) * (1 - tx) + h(ix + 1, iz) * tx
        bot = h(ix, iz + 1) * (1 - tx) + h(ix + 1, iz + 1) * tx
        return top * (1 - tz) + bot * tz

    def blocked(self, x, z, margin=MARGIN):
        """The footprint (name, layer) at (x, z), or None. Tried with the yaw both ways round, as a mod's tools do."""
        for ox, oz, yaw, (x0, z0, x1, z1), name, layer in self.cells.get((int(x // CELL), int(z // CELL)), ()):
            dx, dz = x - ox, z - oz
            for a in (yaw, -yaw):
                c, s = math.cos(a), math.sin(a)
                lx, lz = dx * c - dz * s, dx * s + dz * c
                if x0 - margin <= lx <= x1 + margin and z0 - margin <= lz <= z1 + margin:
                    return name or "(unnamed)", layer
        return None

    def wet(self, x, z):
        return any(_inside(poly, x, z) and self.y(x, z) < h for poly, h in self.water)

    def on_road(self, x, z, pad=ROAD_PAD):
        for span, pts, _ in self.roads:
            half = span * ASPHALT / 2 + pad
            for (ax, az), (bx, bz) in zip(pts, pts[1:]):
                if min(ax, bx) - half <= x <= max(ax, bx) + half and min(az, bz) - half <= z <= max(az, bz) + half:
                    vx, vz = bx - ax, bz - az
                    t = max(0.0, min(1.0, ((x - ax) * vx + (z - az) * vz) / ((vx * vx + vz * vz) or 1.0)))
                    if math.hypot(x - ax - vx * t, z - az - vz * t) <= half:
                        return True
        return False

    def free(self, x, z, r=1.5, roads=True):
        return not any(self.blocked(x + dx, z + dz) or self.wet(x + dx, z + dz)
                       for dx in (-r, 0, r) for dz in (-r, 0, r)) and not (roads and self.on_road(x, z, ROAD_PAD + r))

    # ------------------------------------------------------------ the helpers
    def open_ground(self, x, z, near=0.0, far=60.0, clear=1.5, roads=True, step=3.0):
        """The nearest open point to (x, z), between near and far metres away, [x, y, z] on the ground."""
        if far > 500 or clear > 30:
            raise ValueError("far is at most 500 m and clear at most 30 m")
        r = float(near)
        while r <= far:
            n = max(1, int(2 * math.pi * r / step)) if r else 1
            for k in range(n):
                a = k * 2 * math.pi / n
                px, pz = x + r * math.cos(a), z + r * math.sin(a)
                if self.free(px, pz, clear, roads):
                    return [round(px, 2), round(self.y(px, pz) + 0.2, 2), round(pz, 2)]
            r += step
        raise ValueError(f"no open ground within {far:g} m of ({x:.0f}, {z:.0f})"
                         + (" off the roads" if roads else ""))

    def sight(self, a, b, eye=1.7, step=1.0):
        """Whether a sight line from a to b ([x, y, z], eye metres above each) is clear:
        {"clear", "blocked_by" (a footprint's name, or "the ground"), "at" [x, z], "distance"}."""
        ax, ay, az = a[0], (a[1] if a[1] is not None else self.y(a[0], a[2])) + eye, a[2]
        bx, by, bz = b[0], (b[1] if b[1] is not None else self.y(b[0], b[2])) + eye, b[2]
        d = math.dist((ax, az), (bx, bz))
        n = max(1, int(d / step))
        for k in range(1, n):
            t = k / n
            x, z, h = ax + (bx - ax) * t, az + (bz - az) * t, ay + (by - ay) * t
            hit = self.blocked(x, z, margin=0.0)
            if hit:
                return {"clear": False, "blocked_by": hit[0], "layer": hit[1], "at": [round(x, 2), round(z, 2)],
                        "distance": round(d, 1)}
            if self.y(x, z) > h:
                return {"clear": False, "blocked_by": "the ground", "at": [round(x, 2), round(z, 2)],
                        "distance": round(d, 1)}
        return {"clear": True, "distance": round(d, 1)}

    def _graph(self, join=None):
        """The roads as a graph (built once): points about 6 m apart along each
        road, joined to their neighbours, and to another road's points within
        its tarmac's half width (+3 m) where two roads meet."""
        if getattr(self, "_g", None) and self._g[0] == join:
            return self._g[1], self._g[2]
        nodes, road_of, spans, edges = [], [], [], {}

        def link(i, j):
            w = math.dist(nodes[i], nodes[j])
            edges.setdefault(i, []).append((j, w))
            edges.setdefault(j, []).append((i, w))
        for r, (span, pts, _) in enumerate(self.roads):
            first = len(nodes)
            for (x0, z0), (x1, z1) in zip(pts, pts[1:]):
                k = max(1, int(math.hypot(x1 - x0, z1 - z0) / 6.0))
                for s in range(k):
                    nodes.append((x0 + (x1 - x0) * s / k, z0 + (z1 - z0) * s / k))
            nodes.append(pts[-1])
            road_of += [r] * (len(nodes) - first)
            spans += [span] * (len(nodes) - first)
            for i in range(first, len(nodes) - 1):
                link(i, i + 1)
        G = 10.0
        grid = {}
        for i, (x, z) in enumerate(nodes):
            grid.setdefault((int(x // G), int(z // G)), []).append(i)
        for (cx, cz), here in grid.items():
            near = [j for dx in (-1, 0, 1) for dz in (-1, 0, 1) for j in grid.get((cx + dx, cz + dz), ())]
            for i in here:
                best = {}
                for j in near:
                    if road_of[j] == road_of[i] or j < i:
                        continue
                    d = math.dist(nodes[i], nodes[j])
                    if d <= (join or max(spans[i], spans[j]) * ASPHALT / 2 + 3) and d < best.get(road_of[j], (math.inf,))[0]:
                        best[road_of[j]] = (d, j)
                for d, j in best.values():
                    link(i, j)
        self._g = (join, nodes, edges)
        return nodes, edges

    def road_path(self, a, b, step=12.0, join=None):
        """[x, y, z] points along the drawn roads from the road point nearest a to
        the one nearest b, about step apart (Dijkstra over the roads, joined
        where one road's line comes within its width of another's)."""
        if not self.roads:
            raise ValueError(f"the map {self.map} has no drawn roads (terrain/{self.map}.decals.json)")
        nodes, edges = self._graph(join)
        near = lambda p: min(range(len(nodes)), key=lambda i: (nodes[i][0] - p[0]) ** 2 + (nodes[i][1] - p[2]) ** 2)
        s, t = near(a), near(b)
        dist, prev, todo = {s: 0.0}, {}, [(0.0, s)]
        while todo:
            d, i = heapq.heappop(todo)
            if i == t:
                break
            if d > dist.get(i, math.inf):
                continue
            for j, w in edges.get(i, ()):
                if d + w < dist.get(j, math.inf):
                    dist[j], prev[j] = d + w, i
                    heapq.heappush(todo, (d + w, j))
        if t not in dist:
            raise ValueError("those two points' nearest roads aren't joined")
        chain = [t]
        while chain[-1] != s:
            chain.append(prev[chain[-1]])
        chain.reverse()
        out, carry = [nodes[chain[0]]], 0.0
        for i, j in zip(chain, chain[1:]):
            (x0, z0), (x1, z1) = nodes[i], nodes[j]
            seg = math.hypot(x1 - x0, z1 - z0)
            pos = step - carry
            while pos <= seg:
                out.append((x0 + (x1 - x0) * pos / seg, z0 + (z1 - z0) * pos / seg))
                pos += step
            carry = seg - (pos - step)
        if math.dist(out[-1], nodes[t]) > 1.0:
            out.append(nodes[t])
        return {"points": [[round(x, 2), round(self.y(x, z) + 0.2, 2), round(z, 2)] for x, z in out],
                "length": round(dist[t], 1), "from_road": round(math.dist(nodes[s], (a[0], a[2])), 1),
                "to_road": round(math.dist(nodes[t], (b[0], b[2])), 1)}


def name_building(scene, map_name, name, obj=None, at=None, layer=None, radius=15.0):
    """Move one object of an unnamed layer (GIS buildings: their names aren't
    in the game) to a named layer, under `name`, so missions can target it:
    `obj` its current name, or `at` [x, z] (the nearest object with a model
    within radius). The layer (default <map>_targets) loads with the map.
    Returns {"name", "layer", "from_layer", "position"}."""
    mod = Path(scene.mod)
    m = map_name.lower()
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", name or ""):
        raise ValueError("the name uses letters, digits, _ and - only")
    if obj is None and at is None:
        raise ValueError('give "object" (its name) or "at" [x, z]')
    layer = layer or f"{m}_targets"
    if not re.fullmatch(r"[A-Za-z0-9_]+", layer):
        raise ValueError(f"layer names use letters, digits and _ only: {layer!r}")
    taken = {str(o.get("name") or "").lower() for o in scene.all_objects()}
    files = {}
    for f in sorted((mod / "encounters").glob("*.json")) if (mod / "encounters").is_dir() else []:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(doc, dict):
            files[f] = doc
            taken |= {str(o.get("name") or "").lower() for o in doc.get("objects") or []}
    if name.lower() in taken:
        raise ValueError(f"the name {name!r} is already used")
    best = None
    for f, doc in files.items():
        if str(doc.get("map", "")).lower() != m or not doc.get("unnamed"):
            continue
        for i, o in enumerate(doc.get("objects") or []):
            if not o.get("position"):
                continue
            if obj is not None:
                if str(o.get("name") or "").lower() == str(obj).lower():
                    best = (0.0, f, i)
            elif at is not None:
                d = math.dist((o["position"][0], o["position"][2]), (float(at[0]), float(at[-1])))
                geo = (o.get("set") or {}).get("GeometryFile") or str(o.get("from") or "").startswith("model:")
                if geo and d <= radius and (best is None or d < best[0]):
                    best = (d, f, i)
    if best is None:
        raise ValueError(f"no object {obj!r} in the map's unnamed layers" if obj is not None
                         else f"no building of an unnamed layer within {radius:g} m of there")
    _, src, i = best
    sdoc = files[src]
    o = sdoc["objects"].pop(i)
    o = {**o, "name": name}
    tpath = mod / "encounters" / f"{layer}.json"
    tdoc = files.get(tpath) or {"map": m.upper(), "load": "map"}
    if tdoc.get("unnamed"):
        raise ValueError(f"encounters/{layer}.json is an unnamed layer: pick a named one")
    if str(tdoc.get("map", "")).lower() != m:
        raise ValueError(f"encounters/{layer}.json is on the map {tdoc.get('map')}, not {map_name}")
    tdoc.setdefault("objects", []).append(o)
    for p, doc in ((src, sdoc), (tpath, tdoc)):
        crlf = p.exists() and b"\r\n" in p.read_bytes()[:4096]
        text = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
    return {"name": name, "layer": layer, "from_layer": src.stem, "position": o["position"],
            "model": (o.get("set") or {}).get("GeometryFile") or o.get("from")}
