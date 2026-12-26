"""Reads and renders project files for the agent.

Everything here works on raw bytes inside the serve container, so it does not
depend on which tools a task's own container happens to have. It covers the
formats engineering project folders are made of:

- PDF: text by page, review comments, and page images with a zoom region; on
  drawing sheets every note comes with its position
- DXF drawings: layers, notes, shapes and dimensions, and a picture
- Word: body text and tables in order, headers, footnotes, comments, and
  tracked insertions and deletions (which plain text extraction loses)
- Excel: values next to the formulas behind them, hidden sheets, merged cells,
  cell comments, and error cells
- PowerPoint, email, images, zip archives, and any text format

`card` describes a file in one line, for the index the agent starts from.
"""

from __future__ import annotations

import collections
import functools
import io
import posixpath
import re
import threading
from typing import Any, Callable
import xml.etree.ElementTree as ET
import zipfile

import drawings

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"}
# a page with fewer characters than this is probably a scan or a drawing
SPARSE_PAGE_CHARS = 200
SHEET_POINTS = 1200  # a page longer than this (16.7 in) is a drawing sheet
# refuse to decode images that would not fit in the serve container's memory
MAX_IMAGE_PIXELS = 220_000_000
MAX_XLSX_CELLS = 60_000


class DocumentError(Exception):
  """Raised when a file cannot be read as the format it claims to be."""


def _explained(function: Callable[..., Any]) -> Callable[..., Any]:
  """Reports whatever goes wrong while a file is read as a `DocumentError`.

  The libraries raise many unrelated types on damaged files.
  """

  @functools.wraps(function)
  def run(*args: Any, **kwargs: Any) -> Any:
    try:
      return function(*args, **kwargs)
    except DocumentError:
      raise
    except Exception as exc:
      raise DocumentError(f"could not be read: {type(exc).__name__}: {str(exc)[:200]}") from exc

  return run


PDFIUM = threading.RLock()


def _alone(function: Callable[..., Any]) -> Callable[..., Any]:
  """Lets only one thread at a time into the functions that use PDFium.

  Documents are read in threads. When two of them use PDFium at once it breaks,
  and from then on it opens no PDF in this process.
  """

  @functools.wraps(function)
  def run(*args: Any, **kwargs: Any) -> Any:
    with PDFIUM:
      return function(*args, **kwargs)

  return run


def kind(path: str, data: bytes) -> str:
  """Identifies a file from its content first and its extension second."""
  ext = posixpath.splitext(path.lower())[1]
  if data[:5] == b"%PDF-" or b"%PDF-" in data[:1024]:
    return "pdf"
  if data[:4] in (b"PK\x03\x04", b"PK\x05\x06"):  # the second is an empty zip
    try:
      names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    except zipfile.BadZipFile:
      return "binary"
    if any(n.startswith("word/") for n in names):
      return "docx"
    if any(n.startswith("xl/") for n in names):
      return "xlsx"
    if any(n.startswith("ppt/") for n in names):
      return "pptx"
    return "zip"
  if ext in IMAGE_TYPES:
    return "image"
  if ext in (".eml", ".dxf"):
    return ext[1:]
  if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
    return "ole"  # legacy .doc / .xls / .msg
  if b"\0" in data[:8192]:
    return "binary"
  return "csv" if ext in (".csv", ".tsv") else "text"


# ---------------------------------------------------------------- PDF


def _pdf(data: bytes) -> Any:
  import pypdfium2 as pdfium  # pylint: disable=g-import-not-at-top

  try:
    return pdfium.PdfDocument(data)
  except pdfium.PdfiumError as exc:
    raise DocumentError(f"not a readable PDF: {exc}") from exc


@_alone
def pdf_page_count(data: bytes) -> int:
  doc = _pdf(data)
  try:
    return len(doc)
  finally:
    doc.close()


def _fractions(page: Any, x: float, y: float) -> tuple[float, float]:
  """Turns a point in PDF space into fractions from the left and top as seen."""
  width, height = page.get_size()  # as seen, so swapped on a sideways page
  turn = page.get_rotation()
  if turn in (90, 270):
    across, down = y / width, x / height
    return (across, down) if turn == 90 else (1 - across, 1 - down)
  across, down = x / width, 1 - y / height
  return (across, down) if turn == 0 else (1 - across, 1 - down)


def _placed_text(page: Any) -> str:
  """Lists a sheet's notes with their positions, so they can be zoomed to."""
  textpage = page.get_textpage()
  lines = []
  for i in range(textpage.count_rects()):
    left, bottom, right, top = textpage.get_rect(i)
    said = re.sub(r"\s+", " ", textpage.get_text_bounded(left, bottom, right, top)).strip()
    if said:
      a, b = _fractions(page, left, top), _fractions(page, right, bottom)
      lines.append(f"{min(a[0], b[0]):.2f},{min(a[1], b[1]):.2f} {said}")
  return "\n".join(lines)


MARKUP = {1: "note", 3: "text box", 4: "line", 5: "box", 6: "circle", 7: "polygon", 8: "polyline", 9: "highlight",
          10: "underline", 11: "squiggle", 12: "strike-out", 13: "stamp", 14: "caret", 15: "ink"}


def _markups(page: Any) -> list[str]:
  """Reads the review comments placed on a page, which its text layer lacks."""
  import ctypes  # pylint: disable=g-import-not-at-top
  import pypdfium2.raw as raw  # pylint: disable=g-import-not-at-top

  def string(annotation: Any, key: bytes) -> str:
    size = raw.FPDFAnnot_GetStringValue(annotation, key, None, 0)
    if size <= 2:
      return ""
    buffer = (ctypes.c_ushort * (size // 2 + 1))()
    raw.FPDFAnnot_GetStringValue(annotation, key, buffer, size)
    return bytes(buffer)[: size - 2].decode("utf-16-le", "replace").strip()

  found = []
  for i in range(raw.FPDFPage_GetAnnotCount(page)):
    annotation = raw.FPDFPage_GetAnnot(page, i)
    if not annotation:
      continue
    try:
      what = MARKUP.get(raw.FPDFAnnot_GetSubtype(annotation))
      said = string(annotation, b"Contents")
      if not what or not said:
        continue
      rect = raw.FS_RECTF()
      where = ""
      if raw.FPDFAnnot_GetRect(annotation, rect):
        (a, b), (c, d) = _fractions(page, rect.left, rect.top), _fractions(page, rect.right, rect.bottom)
        where = f" at [{min(a, c):.2f}, {min(b, d):.2f}, {max(a, c):.2f}, {max(b, d):.2f}]"
      author = string(annotation, b"T")
      found.append(f"[{what}{where}{', by ' + author if author else ''}] {said}")
    finally:
      raw.FPDFPage_CloseAnnot(annotation)
  return found


@_alone
def pdf_text(data: bytes, pages: list[int]) -> str:
  """Extracts text of 1-based `pages`, flagging pages that need to be viewed."""
  import pypdfium2 as pdfium  # pylint: disable=g-import-not-at-top

  doc = _pdf(data)
  try:
    out = []
    for number in pages:
      try:
        page = doc[number - 1]
      except pdfium.PdfiumError as exc:  # the other pages may well be sound
        out.append(f"=== page {number} of {len(doc)} is damaged and could not be read: {exc} ===")
        continue
      width, height = page.get_size()
      text = page.get_textpage().get_text_bounded().replace("\r\n", "\n")
      note = ""
      if len(text.strip()) < SPARSE_PAGE_CHARS:
        note = " - almost no text layer: use view to look at this page"
      elif max(width, height) > SHEET_POINTS:
        note = (
            " - large sheet, likely a drawing: use view, then zoom in. Each note"
            " starts with its position, as fractions from the left and top"
        )
        text = _placed_text(page)
      out.append(
          f"=== page {number} of {len(doc)} ({width / 72:.1f} x"
          f" {height / 72:.1f} in){note} ===\n{text.strip()}"
      )
      markups = _markups(page)
      if markups:
        out[-1] += "\n--- comments placed on this page (position as fractions, for view) ---\n" + "\n".join(markups)
    return "\n\n".join(out)
  finally:
    doc.close()


def parse_pages(spec: str, count: int) -> list[int]:
  """Parses `"3"`, `"1-4,9"` or `""` (all pages) into valid 1-based numbers."""
  if not str(spec or "").strip():
    return list(range(1, count + 1))
  pages: list[int] = []
  for part in str(spec).split(","):
    match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
    if not match:
      raise DocumentError(f"pages must look like '3' or '1-4,9', not {spec!r}")
    first = int(match[1])
    last = int(match[2] or first)
    pages += range(first, min(last, count) + 1)
  pages = [p for p in dict.fromkeys(pages) if 1 <= p <= count]
  if not pages:
    raise DocumentError(f"no such page; the document has {count}")
  return pages


# -------------------------------------------------------------- images


def _region(region: Any) -> tuple[float, float, float, float]:
  """Validates a fractional `[left, top, right, bottom]` crop region."""
  if not region:
    return 0.0, 0.0, 1.0, 1.0
  try:
    left, top, right, bottom = (min(1.0, max(0.0, float(v))) for v in region)
  except (TypeError, ValueError) as exc:
    raise DocumentError(
        "region is four fractions of the page: [left, top, right, bottom]"
    ) from exc
  if right - left < 0.005 or bottom - top < 0.005:
    raise DocumentError("region must have left < right and top < bottom")
  return left, top, right, bottom


def _jpeg(image: Any, max_px: int) -> tuple[bytes, int, int]:
  image = image.convert("RGB")
  if max(image.size) > max_px:
    image.thumbnail((max_px, max_px))
  buffer = io.BytesIO()
  image.save(buffer, "JPEG", quality=88)
  return buffer.getvalue(), image.size[0], image.size[1]


@_explained
@_alone
def render(
    path: str, data: bytes, page: int = 1, region: Any = None, max_px: int = 1568
) -> tuple[bytes, str]:
  """Renders one PDF page or image, cropped to `region`, as a JPEG.

  A crop is rendered at a higher resolution rather than enlarged, so zooming
  into a callout on a full-size sheet stays sharp.

  Returns:
    The JPEG bytes and a one-line description for the model.
  """
  left, top, right, bottom = _region(region)
  what = kind(path, data)
  if what == "pdf":
    doc = _pdf(data)
    try:
      if not 1 <= page <= len(doc):
        raise DocumentError(f"no page {page}; the document has {len(doc)}")
      sheet = doc[page - 1]
      width, height = sheet.get_size()
      scale = min(
          max_px / max(width * (right - left), height * (bottom - top)), 8.0
      )
      crop = (
          width * left,
          height * (1 - bottom),
          width * (1 - right),
          height * top,
      )
      image = sheet.render(scale=scale, crop=crop).to_pil()
      jpeg, w, h = _jpeg(image, max_px)
      place = f"page {page} of {len(doc)}"
    finally:
      doc.close()
  elif what == "image":
    from PIL import Image  # pylint: disable=g-import-not-at-top

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
      image = Image.open(io.BytesIO(data))
      width, height = image.size
      image = image.crop((
          int(width * left),
          int(height * top),
          max(int(width * right), int(width * left) + 1),
          max(int(height * bottom), int(height * top) + 1),
      ))
      jpeg, w, h = _jpeg(image, max_px)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
      raise DocumentError(f"not a readable image: {exc}") from exc
    place = f"image, {width} x {height} px"
  elif what == "dxf":
    try:
      image, place = drawings.picture(data, (left, top, right, bottom), max_px)
    except ValueError as exc:
      raise DocumentError(str(exc)) from exc
    jpeg, w, h = _jpeg(image, max_px)
  else:
    raise DocumentError(
        f"view shows PDF pages, images and DXF drawings; this is {what}. Convert it to PDF"
        " first (for example with libreoffice, if the container has it)"
    )
  zoom = (
      ""
      if (left, top, right, bottom) == (0.0, 0.0, 1.0, 1.0)
      else f", region [{left:g}, {top:g}, {right:g}, {bottom:g}]"
  )
  return jpeg, f"{path} ({place}{zoom}) shown at {w} x {h} px"


# ---------------------------------------------------------------- Word


def _runs(node: ET.Element) -> str:
  """Joins a paragraph's text, marking tracked changes and comment anchors."""
  out: list[str] = []

  def walk(element: ET.Element) -> None:
    for child in element:
      tag = child.tag
      if tag == MC + "Fallback":
        continue  # repeats the text box in the sibling mc:Choice
      if tag == W + "txbxContent":
        boxed: list[str] = []
        _blocks(child, boxed)
        if boxed:
          out.append("[text box: " + " / ".join(boxed) + "]")
      elif tag == W + "ins":
        inner: list[str] = []
        _collect(child, inner)
        if "".join(inner).strip():
          out.append("[inserted: " + "".join(inner) + "]")
      elif tag == W + "del":
        inner = []
        _collect(child, inner)
        if "".join(inner).strip():
          out.append("[deleted: " + "".join(inner) + "]")
      elif tag == W + "commentReference":
        out.append(f"[comment {child.get(W + 'id')}]")
      elif tag in (W + "t", W + "delText"):
        out.append(child.text or "")
      elif tag == W + "tab":
        out.append("\t")
      elif tag in (W + "br", W + "cr"):
        out.append("\n")
      else:
        walk(child)

  walk(node)
  return "".join(out)


def _collect(element: ET.Element, out: list[str]) -> None:
  for child in element.iter():
    if child.tag in (W + "t", W + "delText"):
      out.append(child.text or "")


def _blocks(parent: ET.Element, out: list[str]) -> None:
  for child in parent:
    if child.tag == W + "p":
      style = child.find(f"{W}pPr/{W}pStyle")
      name = style.get(W + "val", "") if style is not None else ""
      text = _runs(child).strip()
      if text:
        level = re.fullmatch(r"[Hh]eading ?(\d)", name)
        out.append(("#" * int(level[1]) + " " if level else "") + text)
    elif child.tag == W + "tbl":
      for row in child.iter(W + "tr"):
        cells = []
        for cell in row.findall(W + "tc"):
          inner: list[str] = []
          _blocks(cell, inner)
          cells.append(" / ".join(inner))
        out.append("| " + " | ".join(cells) + " |")
      out.append("")
    elif child.tag in (W + "sdt", W + "sdtContent"):
      _blocks(child, out)


def docx_text(data: bytes) -> str:
  """Extracts a Word file's content in reading order, with review markup."""
  try:
    archive = zipfile.ZipFile(io.BytesIO(data))
    root = ET.fromstring(archive.read("word/document.xml"))
  except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
    raise DocumentError(f"not a readable Word file: {exc}") from exc
  out: list[str] = []
  body = root.find(W + "body")
  if body is not None:
    _blocks(body, out)
  names = archive.namelist()
  for label, pattern in (
      ("header", r"word/header\d*\.xml"),
      ("footer", r"word/footer\d*\.xml"),
      ("footnotes", r"word/footnotes\.xml"),
  ):
    for name in sorted(n for n in names if re.fullmatch(pattern, n)):
      inner: list[str] = []
      part = ET.fromstring(archive.read(name))
      _blocks(part, inner)
      for note in part.findall(W + "footnote"):
        _blocks(note, inner)
      if any(line.strip() for line in inner):
        out.append(f"--- {label} ---\n" + "\n".join(inner))
  if "word/comments.xml" in names:
    part = ET.fromstring(archive.read("word/comments.xml"))
    notes = []
    for comment in part.findall(W + "comment"):
      inner = []
      _blocks(comment, inner)
      notes.append(
          f"[comment {comment.get(W + 'id')}] {comment.get(W + 'author', '')}:"
          f" {' '.join(inner)}"
      )
    if notes:
      out.append("--- review comments ---\n" + "\n".join(notes))
  return "\n".join(out)


# --------------------------------------------------------------- Excel


def xlsx_text(data: bytes, sheet: str = "") -> str:
  """Lists a workbook's sheets with each cell's value and its formula."""
  import openpyxl  # pylint: disable=g-import-not-at-top

  try:
    formulas = openpyxl.load_workbook(io.BytesIO(data))
    values = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
  except Exception as exc:  # openpyxl raises many types on damaged files
    raise DocumentError(f"not a readable Excel file: {exc}") from exc
  names = formulas.sheetnames
  if sheet and sheet not in names:
    raise DocumentError(f"no sheet {sheet!r}; the sheets are {names}")
  out = [f"sheets: {', '.join(names)}"]
  seen = 0
  for name in [sheet] if sheet else names:
    ws, computed = formulas[name], values[name]
    if not hasattr(ws, "iter_rows"):
      out.append(f"=== {name} (chart sheet) ===")
      continue
    state = "" if ws.sheet_state == "visible" else f", {ws.sheet_state}"
    out.append(f"=== {name} ({ws.dimensions}{state}) ===")
    if ws.merged_cells.ranges:
      merged = ", ".join(str(r) for r in list(ws.merged_cells.ranges)[:20])
      out.append(f"merged: {merged}")
    for row in ws.iter_rows():
      cells = []
      for cell in row:
        if cell.value is None:
          continue
        seen += 1
        if isinstance(cell.value, str) and cell.value.startswith("="):
          result = computed[cell.coordinate].value
          shown = "not calculated" if result is None else result
          cells.append(f"{cell.coordinate}={shown} <{cell.value}>")
        else:
          cells.append(f"{cell.coordinate}={cell.value}")
        if cell.comment:
          cells.append(f"[note on {cell.coordinate}: {cell.comment.text}]")
      if cells:
        out.append(" | ".join(cells))
      if seen > MAX_XLSX_CELLS:
        out.append("[too many cells to list: read one sheet, or use bash]")
        return "\n".join(out)
  return "\n".join(out)


# ----------------------------------------------------- everything else


def eml_text(data: bytes) -> str:
  """Shows an email's headers, body and the names of its attachments."""
  import email  # pylint: disable=g-import-not-at-top
  import email.policy  # pylint: disable=g-import-not-at-top

  message = email.message_from_bytes(data, policy=email.policy.default)
  out = [f"{key}: {message[key]}" for key in ("From", "To", "Cc", "Date", "Subject") if message[key]]
  body = message.get_body(preferencelist=("plain", "html"))
  if body is not None:
    said = body.get_content()
    if body.get_content_subtype() == "html":
      said = re.sub(r"(?s)<(style|script).*?</\1>|<[^>]+>", " ", said)
    out.append("\n" + said.strip())
  for part in message.iter_attachments():
    size = len(part.get_payload(decode=True) or b"")
    out.append(f"[attachment: {part.get_filename() or part.get_content_type()}, {size} bytes]")
  return "\n".join(out)


def pptx_text(data: bytes) -> str:
  try:
    archive = zipfile.ZipFile(io.BytesIO(data))
  except zipfile.BadZipFile as exc:
    raise DocumentError(f"not a readable PowerPoint file: {exc}") from exc

  def order(name: str) -> int:
    return int(re.findall(r"\d+", name)[-1])

  slides = [n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
  out = []
  for name in sorted(slides, key=order):
    lines = []
    for paragraph in ET.fromstring(archive.read(name)).iter(A + "p"):
      text = "".join(t.text or "" for t in paragraph.iter(A + "t")).strip()
      if text:
        lines.append(text)
    out.append(f"=== slide {order(name)} ===\n" + "\n".join(lines))
  return "\n\n".join(out)


def decode(data: bytes) -> str:
  for encoding in ("utf-8-sig", "cp1252"):
    try:
      return data.decode(encoding)
    except UnicodeDecodeError:
      continue
  return data.decode("utf-8", "replace")


@_explained
def text(path: str, data: bytes, pages: str = "", sheet: str = "") -> str:
  """Returns the readable content of any supported file."""
  what = kind(path, data)
  if what == "pdf":
    return pdf_text(data, parse_pages(pages, pdf_page_count(data)))
  if what == "docx":
    return docx_text(data)
  if what == "xlsx":
    return xlsx_text(data, sheet)
  if what == "pptx":
    return pptx_text(data)
  if what == "eml":
    return eml_text(data)
  if what == "dxf":
    try:
      return drawings.text(data)
    except ValueError as exc:
      raise DocumentError(str(exc)) from exc
  if what == "zip":
    infos = zipfile.ZipFile(io.BytesIO(data)).infolist()
    return "zip archive:\n" + "\n".join(
        f"{i.file_size:>10}  {i.filename}" for i in infos
    )
  if what == "image":
    return "[an image: use view to look at it]"
  if what in ("ole", "binary"):
    raise DocumentError(
        f"a {'legacy Office' if what == 'ole' else 'binary'} file"
        f" ({len(data)} bytes); inspect it with bash"
    )
  return decode(data)


# --------------------------------------------------------- index cards


IFC_PARTS = {
    b"IFC" + name.encode() for name in (
        "BUILDINGSTOREY", "SPACE", "WALL", "WALLSTANDARDCASE", "SLAB", "BEAM", "COLUMN", "MEMBER", "PLATE", "FOOTING",
        "PILE", "ROOF", "DOOR", "WINDOW", "RAILING", "STAIR", "PIPESEGMENT", "DUCTSEGMENT", "CABLECARRIERSEGMENT",
        "FLOWSEGMENT", "FLOWTERMINAL", "FLOWFITTING", "BUILDINGELEMENTPROXY",
    )
}


def _opening(lines: Any, limit: int = 110) -> str:
  """Joins a text's first lines, as a title would read."""
  title = ""
  for line in lines:
    line = re.sub(r"\s+", " ", str(line)).strip(" |#*-=_\t")
    if re.search(r"\w{2}", line):
      title = f"{title} / {line}" if title else line
    if len(title) >= limit * 0.6:
      break
  return title if len(title) <= limit else title[: limit - 3].rstrip() + "..."


@_alone
def _pdf_card(data: bytes) -> tuple[str, bool]:
  doc = _pdf(data)
  try:
    sheets = scans = notes = 0
    title = ""
    for number in range(min(len(doc), 40)):
      page = doc[number]
      words = page.get_textpage().get_text_bounded()
      title = title or _opening(words.splitlines()[:12])
      sheets += max(page.get_size()) > SHEET_POINTS
      scans += len(words.strip()) < SPARSE_PAGE_CHARS
      notes += len(_markups(page))
    facts = [f"PDF, {len(doc)} page{'s' if len(doc) > 1 else ''}"]
    facts += [f"{sheets} drawing sheets"] * bool(sheets) + [f"{scans} pages with hardly any text"] * bool(scans)
    facts += [f"{notes} review comments"] * bool(notes)
    return f"{', '.join(facts)}: {title}", bool(sheets or scans)
  finally:
    doc.close()


def card(path: str, data: bytes) -> tuple[str, bool]:
  """Describes a file in one line, and says if it has to be looked at.

  Returns:
    `(description, is_picture)`. A picture is an image, a drawing sheet or a
    scan: text extraction alone misses what it shows.
  """
  what = kind(path, data)
  if what == "pdf":
    return _pdf_card(data)
  if what == "docx":
    said = docx_text(data)
    facts = ["Word"]
    if "[inserted:" in said or "[deleted:" in said:
      facts.append("tracked changes")
    if "--- review comments ---" in said:
      facts.append("review comments")
    return f"{', '.join(facts)}: {_opening(said.splitlines()[:20])}", False
  if what == "xlsx":
    import openpyxl  # pylint: disable=g-import-not-at-top

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    try:
      sheets_ = [
          f"{ws.title}{'' if getattr(ws, 'sheet_state', 'visible') == 'visible' else ' (hidden)'}"
          f"{' ' + ws.calculate_dimension(force=True) if hasattr(ws, 'calculate_dimension') else ''}"
          for ws in (book[n] for n in book.sheetnames[:12])
      ]
    finally:
      book.close()
    more = f" and {len(book.sheetnames) - 12} more" if len(book.sheetnames) > 12 else ""
    return f"Excel, sheets: {', '.join(sheets_)}{more}", False
  if what == "eml":
    lines = dict(line.split(": ", 1) for line in eml_text(data).splitlines()[:5] if ": " in line)
    return f"email {lines.get('Date', '')} from {lines.get('From', '?')}: {lines.get('Subject', '')}"[:220], False
  if what == "image":
    from PIL import Image  # pylint: disable=g-import-not-at-top

    with Image.open(io.BytesIO(data)) as image:
      return f"image, {image.width} x {image.height}", True
  if what == "dxf":
    count, titles = drawings.titles(data)
    return f"CAD drawing, {count} notes: {_opening(titles[:3])}", True
  if path.lower().endswith(".ifc"):
    schema = re.search(rb"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", data[:5000])
    counts = collections.Counter(re.findall(rb"=\s*(IFC[A-Z]+)\s*\(", data))
    parts = [
        f"{n} {name.decode()[3:].lower()}" for name, n in counts.most_common()
        if name in IFC_PARTS or name.endswith(b"ELEMENT")
    ]
    return f"{schema[1].decode() if schema else 'IFC'} building model: {', '.join(parts[:9])}", False
  if what in ("csv", "text"):
    lines = decode(data).splitlines()
    return f"{len(lines)} lines: {_opening(lines[:8])}", False
  return {"ole": "legacy Office file, open it with bash", "zip": "archive"}.get(what, "binary file"), False
