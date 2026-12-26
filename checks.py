"""Checks on deliverables that need no model and know nothing about the task.

- `problems`: does a file open, are its formulas calculated, is placeholder
  text left in it
- `named_files`: the files an assignment names, to see which are not there
- `template_for` and `gaps`: does a deliverable still have the sheets, columns,
  keys, layers and headings of the project's own template or schema for it
- `revisions`: project files that look like issues of one document

They say nothing about the engineering, which is the reviewer's job.
"""

from __future__ import annotations

import csv
import io
import json
import posixpath
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

import documents

PLACEHOLDER = re.compile(
    r"\b(TBD|TODO|FIXME|XXX+|lorem ipsum)\b|\[(insert|your|enter|add)\b[^\]]*\]",
    re.I,
)
XLSX_ERROR = re.compile(r"^#(REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!|NULL!)")


def problems(path: str, data: bytes, depth: int = 0) -> list[str]:
  """Finds defects a reviewer would reject a deliverable for on sight.

  These are format-level checks only: whether the file opens, whether a
  workbook's formulas were calculated or show errors, whether placeholder text
  was left in. They say nothing about the engineering, which is the reviewer
  agent's job.
  """
  if not data:
    return [f"{path} is empty"]
  found: list[str] = []
  ext = posixpath.splitext(path.lower())[1]
  what = documents.kind(path, data)
  expected = {".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx", ".pptx": "pptx", ".zip": "zip"}
  if ext in expected and what != expected[ext]:
    # an Office file renamed to .zip is still a zip, so only flag the reverse
    if not (ext == ".zip" and what in ("docx", "xlsx", "pptx")):
      return [f"{path} is named {ext} but its content is {what}"]
  try:
    if what == "zip" and depth < 2:
      with zipfile.ZipFile(io.BytesIO(data)) as archive:
        bad = archive.testzip()
        if bad:
          return [f"{path} is a damaged archive (first bad entry: {bad})"]
        entries = [i for i in archive.infolist() if not i.is_dir()]
        if not entries:
          return [f"{path} is an archive with no files in it"]
        tops = {i.filename.split("/")[0] for i in entries}
        if len(tops) == 1 and all("/" in i.filename for i in entries):
          found.append(f"{path} holds everything inside one folder, {tops.pop()}/, instead of at its top level")
        for info in entries:
          if info.file_size <= 60_000_000:
            inner = problems(info.filename, archive.read(info), depth + 1)
            found += [f"{path} > {p}" for p in inner]
      return found
    if what == "xlsx":
      import openpyxl  # pylint: disable=g-import-not-at-top

      formulas = openpyxl.load_workbook(io.BytesIO(data))
      values = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
      errors, blank = [], []
      for ws in formulas.worksheets:
        for row in ws.iter_rows():
          for cell in row:
            result = values[ws.title][cell.coordinate].value
            where = f"{ws.title}!{cell.coordinate}"
            if isinstance(result, str) and XLSX_ERROR.match(result):
              errors.append(f"{where} {result}")
            elif (
                isinstance(cell.value, str)
                and cell.value.startswith("=")
                and result is None
            ):
              blank.append(where)
      if errors:
        found.append(f"{path} has error cells: {', '.join(errors[:8])}")
      if blank:
        found.append(
            f"{path} has {len(blank)} formulas with no stored result (first:"
            f" {', '.join(blank[:4])}), so a reader that does not recalculate"
            " sees blanks; recalculate and save it (for example with"
            " libreoffice --headless --convert-to xlsx), or also write the"
            " values"
        )
    if ext == ".json":
      json.loads(documents.decode(data))
    if ext == ".xml":
      ET.fromstring(data)
    if ext == ".py":
      compile(documents.decode(data), path, "exec")
    if ext in (".csv", ".tsv"):
      rows = [r for r in csv.reader(io.StringIO(documents.decode(data)), delimiter="\t" if ext == ".tsv" else ",") if r]
      widths = {len(r) for r in rows}
      if len(rows) < 2:
        found.append(f"{path} has no data rows")
      elif len(widths) > 1:
        found.append(f"{path} has rows of different lengths: {sorted(widths)[:6]}")
    if ext in (".ifc",) and b"ENDSEC;" not in data[-4000:]:
      found.append(f"{path} does not end like a complete IFC file")
    if what in ("docx", "xlsx", "pptx", "pdf") or ext in (".md", ".txt", ".html"):
      hits = [m.group(0) for m in PLACEHOLDER.finditer(documents.text(path, data))]
      if hits:
        sample = ", ".join(dict.fromkeys(hits[:5]))
        found.append(f"{path} still contains placeholder text: {sample}")
  except documents.DocumentError as exc:
    found.append(f"{path}: {exc}")
  except Exception as exc:  # pylint: disable=broad-exception-caught
    # the libraries raise many unrelated types on damaged files
    found.append(f"{path} does not parse: {type(exc).__name__}: {str(exc)[:200]}")
  return found


def unpack(path: str, data: bytes) -> list[tuple[str, bytes]]:
  """Returns the files inside a zip archive, or nothing for other files."""
  try:
    if documents.kind(path, data) != "zip":
      return []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
      return [
          (i.filename, archive.read(i)) for i in archive.infolist() if not i.is_dir() and i.file_size <= 60_000_000
      ]
  except Exception:  # pylint: disable=broad-exception-caught
    return []  # problems() reports what is wrong with it


# ------------------------------------------------- what was asked for

FILE_NAME = re.compile(
    r"(?<![\w./\\:-])(/?(?:[\w.\-]+/)*\w[\w.\-]*\.(?:docx|xlsx|pptx|pdf|csv|tsv|json|xml|md|txt|html|py|ifc|dxf|zip"
    r"|png|jpe?g|svg))(?![\w/])",
    re.I,
)


def named_files(text: str) -> list[str]:
  """Lists the files an assignment names, as it writes them."""
  return list(dict.fromkeys(FILE_NAME.findall(text)))


# ------------------------------------------------ templates and schemas

TEMPLATE = re.compile(r"template|schema|blank|(^|[/_\- ])forms?([/_\- .]|$)", re.I)
# words that say what kind of copy a file is, not which document
NOISE = {"template", "templates", "schema", "blank", "form", "forms", "draft", "final", "rev", "copy", "the", "of"}
HOLE = re.compile(r"<[^<>\n]{3,90}>")  # <what goes here>


def _words(path: str) -> set[str]:
  return set(re.findall(r"[a-z]+|\d+", posixpath.basename(path).lower().split(".")[0])) - NOISE


def is_template(path: str) -> bool:
  return bool(TEMPLATE.search("/".join(path.split("/")[-2:])))


def template_for(path: str, templates: list[str]) -> str:
  """Picks the template a deliverable was made from, going by the names."""
  ext, words = posixpath.splitext(path.lower())[1], _words(path)
  best, chosen = 0.6, ""
  for template in templates:
    name = template.lower()
    fits = name.endswith(ext) or (name.endswith(".json") and "schema" in name and ext in (".csv", ".xlsx"))
    wanted = _words(template)
    if fits and wanted and len(wanted & words) / len(wanted) >= best:
      best, chosen = len(wanted & words) / len(wanted) + 0.001, template
  return chosen


def _plain(label: Any) -> str:
  return re.sub(r"[\W_]+", " ", str(label)).strip().lower()


def _sheets(data: bytes) -> dict[str, list[list[Any]]]:
  import openpyxl  # pylint: disable=g-import-not-at-top

  book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
  try:
    return {ws.title: [list(row) for row in ws.iter_rows(max_row=200, values_only=True)] for ws in book.worksheets}
  finally:
    book.close()


def _keys(value: Any, prefix: str = "") -> dict[str, None]:
  """Lists a JSON document's keys as paths, in order."""
  found: dict[str, None] = {}
  if isinstance(value, dict):
    for key, inner in value.items():
      found[prefix + key] = None
      found.update(_keys(inner, f"{prefix}{key}."))
  elif isinstance(value, list):
    for inner in value[:200]:
      found.update(_keys(inner, prefix))
  return found


def _labels(path: str, data: bytes) -> dict[str, list[str]]:
  """Returns the fixed parts of a structured file: `{part: [labels]}`."""
  ext = posixpath.splitext(path.lower())[1]
  if ext == ".json":
    value = json.loads(documents.decode(data))
    if "schema" in path.lower() and isinstance(value, dict):
      columns = value.get("columns") or value.get("required") or list(value.get("properties") or {})
      return {"columns": [c if isinstance(c, str) else str(c.get("name", "")) for c in columns]}
    return {"keys": list(_keys(value))}
  if ext in (".csv", ".tsv"):
    rows = csv.reader(io.StringIO(documents.decode(data)), delimiter="\t" if ext == ".tsv" else ",")
    return {"columns": next(rows, [])}
  if ext == ".xlsx":
    out = {}
    for sheet, rows in _sheets(data).items():
      head = next((r for r in rows if sum(isinstance(c, str) for c in r) > 1), [])
      out[f"sheet {sheet}"] = [c for c in head if isinstance(c, str)]
    return out
  if ext == ".dxf":
    layers = re.findall(r"(?m)^  (.+?): \d+ [A-Z]", documents.text(path, data))
    return {"layers": [l for l in layers if l not in ("0", "Defpoints")]}
  if ext in (".docx", ".md"):
    lines = documents.text(path, data).splitlines()
    return {"headings": [l.lstrip("# ") for l in lines if re.match(r"#+ ", l)]}
  return {}


def gaps(template_path: str, template: bytes, path: str, data: bytes) -> list[str]:
  """Says what a project template or schema has and the deliverable lacks."""
  try:
    wanted, here = _labels(template_path, template), _labels(path, data)
    source = posixpath.basename(template_path)
    found = []
    if list(wanted) == ["columns"] and "columns" not in here:  # a schema for a workbook
      here = {"columns": [label for labels in here.values() for label in labels]}
    parts = {_plain(part): labels for part, labels in here.items()}
    for part, labels in wanted.items():
      if _plain(part) not in parts:
        found.append(f"{path} has no {part}, which {source} has")
        continue
      have = {_plain(label) for label in parts[_plain(part)]}
      missing = [l for l in labels if _plain(l) and not HOLE.search(l) and "[" not in l and _plain(l) not in have]
      if missing:
        more = f" and {len(missing) - 12} more" if len(missing) > 12 else ""
        where = "" if part in ("columns", "keys", "layers", "headings") else f"in {part}, "
        what = part if not where else "columns"
        found.append(f"{path}: {where}these {what} of {source} are missing: {', '.join(missing[:12])}{more}")
    holes = set(HOLE.findall(documents.text(template_path, template)))
    left = [h for h in dict.fromkeys(HOLE.findall(documents.text(path, data))) if h in holes]
    if left:
      found.append(f"{path} still has unfilled fields of {source}: {', '.join(left[:6])}")
    return found
  except Exception:  # pylint: disable=broad-exception-caught
    return []  # a file that does not open is reported by problems()


# ----------------------------------------------------------- revisions

ISSUE = re.compile(
    r"[\s_\-.(]*(?:superseded|void|obsolete|archived?|(?:rev(?:ision)?|issue|ver(?:sion)?)[\s_\-.]?(?:\d{1,2}|[a-z])|v\d{1,2})"
    r"(?=[\s_\-.)]|$)",
    re.I,
)


def revisions(paths: list[str]) -> list[list[str]]:
  """Groups files that look like different issues of the same document."""
  groups: dict[tuple[str, str], list[str]] = {}
  marked = set()
  for path in paths:
    stem, ext = posixpath.splitext(posixpath.basename(path))
    bare = ISSUE.sub("", stem)
    key = (_plain(bare), ext.lower())
    if not key[0]:
      continue
    groups.setdefault(key, []).append(path)
    if bare != stem:
      marked.add(key)
  return [sorted(group) for key, group in groups.items() if key in marked and len(group) > 1]
