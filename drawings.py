"""Reads and draws DXF files, the format CAD drawings are handed over in.

A DXF holds the drawing at true scale, so the listing gives coordinates in
drawing units: dimensions can be measured instead of read off a picture. The
picture is for what a listing cannot show, such as which note points at what.
"""

from __future__ import annotations

import collections
import io
import math
from typing import Any

UNITS = {0: "not stated", 1: "inches", 2: "feet", 4: "millimetres", 5: "centimetres", 6: "metres"}
MAX_TEXTS, MAX_SHAPES = 1500, 500
MAX_SHAPE_POINTS = 12


def _open(data: bytes) -> Any:
  from ezdxf import recover  # pylint: disable=g-import-not-at-top

  try:
    return recover.read(io.BytesIO(data))[0]
  except Exception as exc:  # ezdxf raises several unrelated types
    raise ValueError(f"not a readable DXF file: {exc}") from exc


def _parts(layout: Any) -> list[Any]:
  """Returns a layout's entities with blocks and dimensions taken apart."""
  from ezdxf import disassemble  # pylint: disable=g-import-not-at-top

  return list(disassemble.recursive_decompose(layout))


def _said(entity: Any) -> str:
  if entity.dxftype() in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF"):
    return " / ".join(line.strip() for line in entity.plain_text().splitlines() if line.strip())
  return ""


def _number(value: float) -> str:
  return f"{value:.3f}".rstrip("0").rstrip(".") if abs(value) < 1e7 else f"{value:g}"


def _shape(entity: Any) -> str:
  """Describes a line, polyline or circle by its coordinates."""
  what = entity.dxftype()
  if what == "LINE":
    points, note = [entity.dxf.start, entity.dxf.end], "line"
  elif what == "LWPOLYLINE":
    points = [(x, y) for x, y, *_ in entity.get_points("xy")]
    note = "closed polyline" if entity.closed else "polyline"
  elif what in ("CIRCLE", "ARC"):
    points, note = [entity.dxf.center], f"{what.lower()} radius {_number(entity.dxf.radius)}"
  elif what == "POINT":
    points, note = [entity.dxf.location], "point"
  else:
    return ""
  if len(points) > MAX_SHAPE_POINTS:
    return f"{note} with {len(points)} vertices"
  return note + " " + " ".join(f"({_number(p[0])}, {_number(p[1])})" for p in points)


def titles(data: bytes) -> tuple[int, list[str]]:
  """Returns how many texts a drawing has, and them all, largest first."""
  found = []
  for entity in _parts(_open(data).modelspace()):
    said = _said(entity)
    if said:
      height = entity.dxf.char_height if entity.dxftype() == "MTEXT" else entity.dxf.height
      found.append((-height, len(found), said))
  return len(found), [said for _, _, said in sorted(found)]


def text(data: bytes) -> str:
  """Lists a drawing's layers, texts and shapes with their coordinates."""
  doc = _open(data)
  out = [f"DXF drawing, units {UNITS.get(doc.units, doc.units)}. Coordinates are x, y in drawing units."]
  for layout in doc.layouts:
    parts = _parts(layout)
    if not parts:
      continue
    layers: dict[str, collections.Counter] = {}
    texts, shapes = [], []
    for entity in parts:
      layer = entity.dxf.layer
      layers.setdefault(layer, collections.Counter())[entity.dxftype()] += 1
      said = _said(entity)
      if said:
        at = entity.dxf.insert
        texts.append((-at[1], at[0], f"{layer} | {_number(at[0])}, {_number(at[1])} | {said}"))
        continue
      shape = _shape(entity)
      if shape:
        shapes.append(f"{layer} | {shape}")
    out.append(f"\n=== {layout.name} ({len(parts)} entities) ===\nlayers:")
    out += [f"  {name}: {', '.join(f'{n} {t}' for t, n in c.most_common())}" for name, c in sorted(layers.items())]
    if texts:
      out.append("texts, from the top down (layer | x, y | text):")
      out += [line for _, _, line in sorted(texts)[:MAX_TEXTS]]
    for dimension in layout.query("DIMENSION"):
      try:
        out.append(f"dimension | {dimension.dxf.layer} | measures {_number(float(dimension.get_measurement()))}"
                   f" | text {dimension.dxf.text or '(as measured)'}")
      except (TypeError, ValueError):
        continue
    if shapes:
      out.append("shapes (layer | shape):")
      out += shapes[:MAX_SHAPES]
    left = max(0, len(texts) - MAX_TEXTS) + max(0, len(shapes) - MAX_SHAPES)
    if left:
      out.append(f"[{left} more entities not listed; read them with ezdxf in Python]")
  return "\n".join(out)


def _colour(entity: Any, doc: Any) -> tuple[int, int, int]:
  from ezdxf import colors  # pylint: disable=g-import-not-at-top

  index = entity.dxf.color
  if index == 256 and entity.dxf.layer in doc.layers:
    index = abs(doc.layers.get(entity.dxf.layer).color)
  if index in (0, 7, 255, 256) or not 0 < index < 256:
    return 0, 0, 0
  rgb = colors.aci2rgb(index)
  # the page is white, so light colours are darkened until they can be read
  brightness = 0.3 * rgb[0] + 0.59 * rgb[1] + 0.11 * rgb[2]
  dim = min(1.0, 100 / max(1.0, brightness))
  return tuple(int(c * dim) for c in rgb)  # type: ignore[return-value]


def _anchor(entity: Any) -> tuple[Any, float, float, float]:
  """Returns a text's anchor point, its place in the text box, and its angle."""
  if entity.dxftype() == "MTEXT":
    row, column = divmod(entity.dxf.attachment_point - 1, 3)
    return entity.dxf.insert, column / 2, row / 2, entity.get_rotation()
  align, point, _ = entity.get_placement()
  name = align.name
  across = 0.5 if "CENTER" in name or name == "MIDDLE" else 1.0 if "RIGHT" in name else 0.0
  down = 0.0 if name.startswith("TOP") else 0.5 if name.startswith("MIDDLE") else 1.0
  return point, across, down, entity.dxf.rotation


def picture(data: bytes, region: tuple[float, float, float, float], max_px: int) -> tuple[Any, str]:
  """Draws the model space, cropped to `region`, on a white page.

  Returns:
    The image, and a note with the extents that the region's fractions refer to.
  """
  from ezdxf import bbox, path  # pylint: disable=g-import-not-at-top
  from PIL import Image, ImageDraw, ImageFont  # pylint: disable=g-import-not-at-top

  doc = _open(data)
  parts = _parts(doc.modelspace())
  box = bbox.extents(parts, fast=True)
  if not box.has_data:
    raise ValueError("the drawing's model space is empty")
  pad = 0.01 * max(box.size.x, box.size.y, 1e-6)
  x0, y1 = box.extmin.x - pad, box.extmax.y + pad
  width, height = box.size.x + 2 * pad, box.size.y + 2 * pad
  left, top, right, bottom = region
  scale = max_px / max(width * (right - left), height * (bottom - top))
  size = max(1, round(width * (right - left) * scale)), max(1, round(height * (bottom - top) * scale))
  image = Image.new("RGB", size, "white")
  draw = ImageDraw.Draw(image)

  def place(point: Any) -> tuple[float, float]:
    return (point[0] - x0 - left * width) * scale, (y1 - point[1] - top * height) * scale

  for entity in parts:
    colour, said = _colour(entity, doc), _said(entity)
    if said:
      point, across, down, angle = _anchor(entity)
      tall = entity.dxf.char_height if entity.dxftype() == "MTEXT" else entity.dxf.height
      font = ImageFont.load_default(size=max(5.0, tall * scale * 1.35))
      lines = entity.plain_text() if entity.dxftype() == "MTEXT" else said
      l, t, r, b = draw.multiline_textbbox((0, 0), lines, font=font)
      w, h = max(1, round(r - l)), max(1, round(b - t))
      x, y = place(point)
      if not (-w - h < x < size[0] + w + h and -w - h < y < size[1] + w + h):
        continue
      mask = Image.new("L", (w, h), 0)
      ImageDraw.Draw(mask).multiline_text((-l, -t), lines, font=font, fill=255)
      mask = mask.rotate(angle, expand=True)
      dx, dy = (0.5 - across) * w, (0.5 - down) * h
      cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
      corner = x + dx * cos + dy * sin - mask.width / 2, y - dx * sin + dy * cos - mask.height / 2
      image.paste(colour, (round(corner[0]), round(corner[1])), mask)
      continue
    if entity.dxftype() == "POINT":
      x, y = place(entity.dxf.location)
      draw.line([(x - 4, y), (x + 4, y)], colour, 1)
      draw.line([(x, y - 4), (x, y + 4)], colour, 1)
      continue
    try:
      outlines = path.from_hatch(entity) if entity.dxftype() == "HATCH" else [path.make_path(entity)]
      for outline in outlines:
        points = [place(p) for p in outline.flattening(max(0.5 / scale, 1e-9))]
        if len(points) > 1:
          draw.line(points, colour, 1 if max_px < 1200 else 2)
    except (TypeError, ValueError):
      continue  # a kind of entity that has no outline
  note = f"drawing, x {_number(x0)} to {_number(x0 + width)}, y {_number(y1 - height)} to {_number(y1)}"
  return image, note
