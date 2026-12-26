"""Compares a register of requirements with the documents it cites.

Many assignments ask for a register, matrix or log of requirements: one row for
each, with the document and clause that sets it. A row that names the wrong
clause, or a number the clause does not give, is hard to see by eye among a
hundred others. `report` finds such rows without a model. It can only say that
something was not found where the row says it is, so the engineer decides what
that means.
"""

from __future__ import annotations

import collections
import csv
import io
import itertools
import math
import posixpath
import re
from typing import Any, Iterable

import checks
import documents

HEADER_ROWS = 15  # a register's header is among the first rows of its table
MIN_ROWS = 3  # a shorter table is not taken for a register
IDENTITY_CHARS = 700  # the start of a document, where it says what it is
READABLE_CHARS = 300  # with less text than this, a document is a picture

DOCUMENT = re.compile(r"^(source |governing |reference )?(documents?|doc|standard|source)( (title|name|no|number|id))?$")
CLAUSE = re.compile(r"clause|section|paragraph|provision")
VALUE = re.compile(r"^(governing |required )?(value|limit)s?( used)?$")

# the issue of a document, which is written after its name in many ways
MONTH = r"(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec)[a-z]*\.?"
MARK = r"\b(rev(?:ision)?|issue|change|chg|amd|amendment|edition|ver(?:sion)?)[\s_.\-]*(\d+|[a-z]\b)"
ISSUE = re.compile(
    rf"{MARK}|\b\d{{1,2}} {MONTH},? (?:19|20)\d\d\b|\b{MONTH} (?:\d{{1,2}},? )?(?:19|20)\d\d\b"
    r"|(?<![\w\-])(?:19|20)\d\d(?:-\d\d-\d\d)?(?![\w\-])",
    re.I,
)
SPACED = re.compile(r"\b(\d\d)[ _](\d\d)[ _](\d\d)(?:\.(\d\d))?(?:[ _](\d\d))?\b")  # 26 05 33.00 10
COMMON = set("the and for of to in on an with by from section document standard drawing sheet".split())
DEAD = re.compile(r"\b(superseded|cancelled|canceled|withdrawn|rescinded|obsolete|void)\b", re.I)

DASHES = "-\u2010\u2011\u2012\u2013"  # goes first in a [set], where a hyphen stands for itself
LONG_NUMBER = re.compile(rf"(?<![\w.\-])(?:[A-Z]{{1,2}}[\-.]?)?\d+(?:[{DASHES}.]\d+)+(?!\d)", re.I)
SHORT_NUMBER = re.compile(
    r"(?:§+|\b(?:section|sec|s|part|note|para(?:graph)?|item|table|figure|fig|chapter|art(?:icle)?)\.?)\s*(\d+)\b", re.I
)
NUMBER = re.compile(r"(?<![\w.])(?:(?:(\d+)[ \-])?(\d+)/([1-9]\d*)(?![\w/])|(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+))")
WORDS = {w: float(n) for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}

Row = dict[str, str]


# ------------------------------------------------------- the register


def _plain(label: Any) -> str:
  return re.sub(r"[\W_]+", " ", str(label or "")).strip().lower()


def _tables(path: str, data: bytes) -> Iterable[tuple[str, list[list[str]]]]:
  ext = posixpath.splitext(path.lower())[1]
  if ext in (".csv", ".tsv"):
    rows = csv.reader(io.StringIO(documents.decode(data)), delimiter="\t" if ext == ".tsv" else ",")
    yield posixpath.basename(path), list(rows)
  elif ext == ".xlsx":
    import openpyxl  # pylint: disable=g-import-not-at-top

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
      for sheet in book.worksheets:
        rows = [["" if c is None else str(c) for c in row] for row in sheet.iter_rows(max_row=5000, values_only=True)]
        yield f"{posixpath.basename(path)}, sheet {sheet.title}", rows
    finally:
      book.close()


def _rows(table: list[list[str]]) -> list[Row]:
  """Returns a table's rows if its header has a document and a clause column."""
  for start, header in enumerate(table[:HEADER_ROWS]):
    labels = [_plain(c) for c in header]
    document = next((i for i, l in enumerate(labels) if DOCUMENT.search(l)), None)
    clause = next((i for i, l in enumerate(labels) if CLAUSE.search(l) and i != document), None)
    if document is None or clause is None:
      continue
    value = next((i for i, l in enumerate(labels) if VALUE.search(l)), len(labels))
    found = []
    for number, cells in enumerate(table[start + 1 :], start + 2):
      cells = [c.strip() for c in cells] + [""] * (len(labels) + 1)
      if cells[document] or cells[clause]:
        found.append({
            "row": str(number), "document": cells[document], "clause": cells[clause], "value": cells[value],
            "all": " | ".join(c for c in cells if c),
        })
    return found
  return []


def registers(path: str, data: bytes) -> dict[str, list[Row]]:
  """Finds the registers in a deliverable, also inside an archive: `{table: rows}`."""
  found = {}
  for name, content in [(path, data), *((f"{path} > {n}", d) for n, d in checks.unpack(path, data))]:
    try:
      for table, cells in _tables(name, content):
        rows = _rows(cells)
        if len(rows) >= MIN_ROWS:
          found[f"{posixpath.dirname(name)}/{table}".lstrip("/")] = rows
    except Exception:  # pylint: disable=broad-exception-caught
      continue  # a file that does not open is reported by checks.problems
  return found


# ------------------------------------------------------ the documents


def _names(text: str) -> set[str]:
  """Splits a name into the words and codes that tell documents apart."""
  text = SPACED.sub(lambda m: "".join(g or "" for g in m.groups()), text.replace("_", " ").lower())
  words = {w.strip(".-") for w in re.findall(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", text)}
  words |= {part for w in words for part in re.findall(r"[a-z]{4,}|(?<=[a-z]-)\d+-\d[\d\-]*", w)}  # also "ufc-3-301-01"
  return words - COMMON - {""}


def _issues(text: str) -> set[str]:
  """Returns the revision marks in a name, such as `rev c` and `cha 3`."""
  marks = re.findall(MARK, text.replace("_", " "), re.I)
  return {f"{kind[:3].lower().replace('chg', 'cha')} {mark.lower()}" for kind, mark in marks}


def _numbers(text: str) -> set[float]:
  """Returns every number in a text, with fractions and percentages worked out."""
  found = set()
  for whole, top, bottom, plain in NUMBER.findall(text):
    if plain:
      value = float(plain.replace(",", ""))
      found |= {value, value / 100}
    else:
      found |= {int(whole or 0) + int(top) / int(bottom), int(top) / int(bottom), float(top), float(bottom)}
  return {float(f"{v:.6g}") for v in found}


def _pattern(number: str) -> str:
  return "".join(f"[{DASHES}]" if c in DASHES else re.escape(c) for c in number)


class Library:
  """The project's documents, to look up what a register cites.

  A document whose text could not be read is `None`: it is known to be there,
  and nothing can be said about what is in it.
  """

  def __init__(self, texts: dict[str, str | None]):
    self.texts = {p: t if t and len(t) >= READABLE_CHARS else None for p, t in texts.items()}
    self.start = {p: (t or "")[:IDENTITY_CHARS] for p, t in texts.items()}
    self.identity = {
        p: (_names(posixpath.splitext("/".join(p.split("/")[-2:]))[0]), _names(start)) for p, start in self.start.items()
    }
    count = collections.Counter(w for name, start in self.identity.values() for w in name | start)
    self.unknown = math.log(1 + len(texts))
    self.weight = {w: math.log(1 + len(texts) / n) * (2 if re.search(r"\d", w) else 1) for w, n in count.items()}
    self._found: dict[str, list[str]] = {}
    self._known: dict[str, set[float]] = {}

  def find(self, cited: str) -> list[str]:
    """Returns the files a citation may mean, the likeliest first."""
    if cited not in self._found:
      self._found[cited] = self._find(cited)
    return self._found[cited]

  def _find(self, cited: str) -> list[str]:
    words = _names(ISSUE.sub(" ", cited.replace("_", " "))) or _names(cited)
    total = sum(self.weight.get(w, self.unknown * (2 if re.search(r"\d", w) else 1)) for w in words)
    issues, scores = _issues(cited), {}
    for path, (name, start) in self.identity.items():
      score = sum(self.weight[w] * (1 if w in name else 0.8) for w in words & (name | start))
      if total and score / total >= 0.3:
        same = 0.05 * len(issues & _issues(posixpath.basename(path))) + 0.02 * len(issues & _issues(self.start[path]))
        scores[path] = score / total + same - 0.001 * self.dead(path)
    best = max(scores.values(), default=0)
    return [p for p in sorted(scores, key=scores.get, reverse=True) if scores[p] >= 0.75 * best][:6]

  def dead(self, path: str) -> bool:
    """Says whether a file's own name marks it as no longer valid."""
    return bool(DEAD.search(posixpath.basename(path).replace("_", " ")))

  def has_clause(self, path: str, clause: str) -> bool:
    """Says whether a number the clause is cited by appears in a document."""
    text = self.texts[path]
    if text is None:
      return True
    if long := LONG_NUMBER.findall(clause):
      return any(re.search(rf"(?<![\d.]){_pattern(n)}(?!\d)", text, re.I) for n in long)
    short = SHORT_NUMBER.findall(clause) or re.findall(r"^\W*(\d+)\W*$", clause)
    # a clause named in words leaves nothing to look up
    return not short or any(re.search(rf"(?m)(?:^|[\W_])0*{n}(?!\d)", text) for n in short)

  def places(self, path: str, clause: str) -> list[int]:
    """Returns where a document sets out a clause, not where its contents list it."""
    text, found = self.texts[path] or "", []
    for number in LONG_NUMBER.findall(clause):
      line = rf"(?mi)^[ \t]*(?:(?:section|table|figure|paragraph|§)[ \t]*)?{_pattern(number)}(?!\d).*$"
      heads = [m.start() for m in re.finditer(line, text) if not re.search(r"\.{4}|(\. ){3}", m[0])]
      anywhere = (m.start() for m in re.finditer(rf"(?i)(?<![\d.]){_pattern(number)}(?!\d)", text))
      found += heads[:3] or list(itertools.islice(anywhere, 3))
    return found

  def gives(self, path: str, number: str) -> bool:
    """Says whether a document contains a number, in whatever form."""
    text = self.texts[path]
    if text is None or number in text:
      return True
    if path not in self._known:
      self._known[path] = _numbers(text) | {n for w, n in WORDS.items() if re.search(rf"\b{w}\b", text, re.I)}
    known = self._known[path]
    parts = re.split(r"[,/]", number)  # "204,132" can also be two numbers
    return bool(_numbers(number) & known) or (len(parts) > 1 and all(_numbers(p) & known for p in parts))


# --------------------------------------------------------- the doubts


SAID = {
    "document": "cite a document that is not recognisable among the project files",
    "dead": "cite a document that is marked as superseded or no longer valid",
    "clause": "cite a clause number that does not appear in the document's text",
    "value": "give numbers that do not appear in the document (a value should be the one the clause states)",
}


def doubts(rows: list[Row], library: Library) -> dict[str, list[tuple[Row, str]]]:
  """Lists the rows whose source could not be confirmed, by kind of doubt."""
  found: dict[str, list[tuple[Row, str]]] = collections.defaultdict(list)
  for row in rows:
    paths, detail = library.find(row["document"]), ""
    if not paths:
      kind = "document"
    elif library.dead(paths[0]):
      kind = "dead"
    elif not any(library.has_clause(p, row["clause"]) for p in paths):
      kind = "clause"
    else:
      kind = "value"
      numbers = dict.fromkeys(m[0] for m in NUMBER.finditer(row["value"]))
      named = _numbers(f"{row['document']} {row['clause']}") | {0.0, 1.0, 100.0}  # these say little
      absent = [n for n in numbers if not _numbers(n) & named and not any(library.gives(p, n) for p in paths)]
      if not absent:
        continue
      detail = f": {', '.join(absent)}"
    found[kind].append((row, f"row {row['row']} ({row['document'][:60]}, {row['clause'][:40]}){detail}"))
  return dict(found)


def report(name: str, rows: list[Row], library: Library, limit: int = 40) -> tuple[list[str], list[Row]]:
  """Words the doubts about one register for the engineer, and returns the rows they concern."""
  said, concerned = [], []
  for kind, places in doubts(rows, library).items():
    more = f"; and {len(places) - limit} more" if len(places) > limit else ""
    listed = "; ".join(text for _, text in places[:limit])
    said.append(f"{name}: {len(places)} of {len(rows)} rows {SAID[kind]}: {listed}{more}")
    concerned += [row for row, _ in places]
  return said, concerned
