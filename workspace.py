"""What the readers, the engineer and the reviewer share about one task."""

from __future__ import annotations

import asyncio
import collections
import hashlib
import posixpath
import re
import shlex
from typing import Any
import uuid

import settings  # first, because base_agent reads its own settings when imported

import checks
import citations
import documents
import taskbridge

MAX_FETCH = 120_000_000
CACHE_BYTES = 200_000_000
READ_PART = 9_000_000
SCRATCH = "/tmp"  # in the task container; each run keeps its own files in a folder here
LONG_LISTING = "@too long to print"
SKIP_DIRS = (
    ".git", "node_modules", "__pycache__", "site-packages", ".apps_data", ".cache", ".venv", "mcp_servers",
)
SKIP_PATHS = ("/app/tools",)  # the applications of a task that has some, not project files
INDEX_CHARS = int(36_000 * settings.ROOM)  # the most the file index may add to a prompt
INDEX_FILES = 400  # above this the index has no room for descriptions
ORIGINAL_BYTES = 500_000_000  # a larger project is not copied before the work
REQUESTS_AT_ONCE = 6
INDEX_SEC, INDEX_FILE_BYTES, INDEX_BYTES = 150, 100_000_000, 250_000_000
TEXT_CHARS = 3_000_000  # a file with more text than this is data or a model, not a document
KEPT_CHARS = 20_000_000  # how much extracted text is kept for a document that is read in parts


def limit_requests(session: taskbridge.Session) -> None:
  """Keeps parallel work under the evaluator's limit of 8 open requests.

  While 8 are open, the evaluator does not read our messages at all.
  """
  seats, send = asyncio.Semaphore(REQUESTS_AT_ONCE), session.request

  async def request(kind: str, **fields: Any) -> dict[str, Any]:
    async with seats:
      return await send(kind, **fields)

  session.request = request


class Workspace:
  """One task's container: its files, the ledger, and what the model used."""

  def __init__(self, session: taskbridge.Session):
    self.session = session
    self.own = f"{SCRATCH}/.harness-{uuid.uuid4().hex[:8]}"
    self.files: dict[str, int] = {}  # the project files at the start: path -> size
    self.cards: dict[str, tuple[str, bool]] = {}  # path -> (description, is it a picture)
    self.copies: dict[str, str] = {}  # path -> an earlier file with the same content
    self.texts: dict[str, str] = {}  # what the project files say, as far as that can be read
    self.unread: dict[str, str] = {}  # path -> why there is no text of it
    self.blind = False  # set once the model's endpoint refuses images
    self.saved = False  # whether there is a complete snapshot to go back to
    self.originals = False  # whether the files are kept as they were at the start
    self.ledger: dict[str, dict[str, str]] = {}
    self.questioned: set[str] = set()  # register rows the gate has asked about
    self.tokens: dict[str, collections.Counter] = {}
    self._library: citations.Library | None = None
    self._cache: collections.OrderedDict[tuple[str, str, str], bytes] = collections.OrderedDict()
    self._extracted: collections.OrderedDict[tuple[str, int, str, str], str] = collections.OrderedDict()
    # so that parallel readers of one file read it once
    self._reading: collections.defaultdict[str, asyncio.Lock] = collections.defaultdict(asyncio.Lock)

  # ---- listing

  def _roots(self) -> str:
    roots = [r for r in (self.session.workdir.rstrip("/"), "/app", "/filesystem") if r]
    return " ".join(shlex.quote(r) for r in dict.fromkeys(roots))

  async def _find(self, *tests: str) -> dict[str, int]:
    """Lists project files as `{path: size}`, leaving out tool internals.

    A long list is read as a file, because the evaluator cuts the middle out of
    command output over 100 KB.
    """
    prune = " -o ".join([f"-name {shlex.quote(d)}" for d in SKIP_DIRS] + [f"-path {shlex.quote(p)}" for p in SKIP_PATHS])
    kept = f"{self.own}/files"
    quoted = shlex.quote(kept)
    result = await self.session.exec(
        f"for r in {self._roots()}; do [ -d \"$r\" ] && find \"$r\" \\( {prune} \\) -prune"
        f" -o -type f {' '.join(tests)} -printf '%s\\t%p\\n'; done 2>/dev/null | sort -u | head -n 20000 > {quoted}"
        f" && if [ \"$(wc -c < {quoted})\" -le 90000 ]; then cat {quoted}; else echo '{LONG_LISTING}'; fi",
        60,
    )
    if result["exit_code"]:
      raise taskbridge.TaskError(f"could not list the files: {result['output'].strip()[:200]}")
    listed = result["output"]
    if listed.strip() == LONG_LISTING:
      listed = (await self.session.read_file(kept)).decode("utf-8", "replace")
    files = {}
    for line in listed.splitlines():
      size, _, path = line.partition("\t")
      if size.isdigit() and path.startswith("/"):
        files[path] = int(size)
    return dict(sorted(files.items()))

  async def open(self) -> None:
    """Marks the start of the work, then lists, keeps and describes the files.

    Calling it again takes files that have appeared since as given, too.
    """
    own = shlex.quote(self.own)
    try:
      await self.session.exec(f"mkdir -p {own} && touch {own}/start; sleep 0.05", 30)
      self.files = await self._find()
    except taskbridge.TaskError as exc:
      await self.session.log(f"the project files could not be listed: {exc}")
      return
    if self.files and sum(self.files.values()) <= ORIGINAL_BYTES:
      self.originals = await self._pack("original", list(self.files))
    try:
      await asyncio.wait_for(self._describe_files(), INDEX_SEC)
    except asyncio.TimeoutError:
      await self.session.log(f"index: {len(self.cards)} of {len(self.files)} files described in time")

  async def _describe_files(self) -> None:
    if len(self.files) > INDEX_FILES:
      return
    seats, room, seen = asyncio.Semaphore(4), INDEX_BYTES, {}

    async def one(path: str) -> None:
      async with seats:
        try:
          data = await self.fetch(path)
          mark = hashlib.sha256(data).hexdigest()
          if data and seen.setdefault(mark, path) != path:
            self.copies[path] = seen[mark]
            return
          self.cards[path] = await asyncio.to_thread(documents.card, path, data)
        except taskbridge.Cancelled:
          raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
          # a damaged file must not stop the work; the engineer still sees it
          self.cards[path] = (f"could not be opened ({type(exc).__name__})", False)

    chosen = []
    for path, size in sorted(self.files.items(), key=lambda f: f[1]):
      if path not in self.cards and path not in self.copies and size <= min(INDEX_FILE_BYTES, room):
        room -= size
        chosen.append(path)
    await asyncio.gather(*(one(p) for p in sorted(chosen)))

  def index(self) -> str:
    """Describes the project files for a prompt, as fully as there is room for."""
    if not self.files:
      return "(none found in the working directory)"
    for detail in (170, 80, 0):
      text = self._index(detail)
      if len(text) <= INDEX_CHARS:
        break
    else:
      text = describe(self.files)
    issues = checks.revisions(list(self.files))
    if issues:
      text += "\n\nThese look like different issues of one document. Find out which one governs:\n" + "\n".join(
          "- " + " | ".join(group) for group in issues[:25]
      )
    return text

  def _index(self, detail: int) -> str:
    folders: dict[str, list[str]] = {}
    for path, size in self.files.items():
      note = self.cards.get(path, ("", False))[0]
      if path in self.copies:
        note = f"same content as {self.copies[path]}"
      note = f" - {note if len(note) <= detail else note[: detail - 3] + '...'}" if note and detail else ""
      folders.setdefault(posixpath.dirname(path), []).append(f"  {posixpath.basename(path)} ({_size(size)}){note}")
    return "\n".join(f"{folder}/\n" + "\n".join(names) for folder, names in folders.items())

  async def changed(self) -> dict[str, int]:
    """Returns the project files created or modified since the start."""
    return await self._find("-newer", shlex.quote(f"{self.own}/start"))

  async def missing(self, paths: list[str]) -> list[str]:
    if not paths:
      return []
    listed = " ".join(shlex.quote(p) for p in paths)
    result = await self.session.exec(f"for p in {listed}; do [ -e \"$p\" ] || echo \"$p\"; done", 30)
    return [p for p in result["output"].splitlines() if p in paths]

  # ---- reading

  async def fetch(self, path: str) -> bytes:
    """Reads a whole file, in parts when it is over the protocol's limit."""
    if not path.startswith("/"):
      path = posixpath.join(self.session.workdir, path)
    async with self._reading[path]:
      return await self._fetch(path)

  async def _fetch(self, path: str) -> bytes:
    quoted = shlex.quote(path)
    info = await self.session.exec(f"stat -L -c '%s|%y|%F' -- {quoted}", 30)
    fields = info["output"].strip().split("|")
    if info["exit_code"] or len(fields) < 3 or not fields[0].isdigit():
      raise documents.DocumentError(f"cannot open {path}: {info['output'].strip()[:200]}")
    if "directory" in fields[2]:
      raise documents.DocumentError(f"{path} is a folder; list it with bash")
    size, key = int(fields[0]), (path, fields[0], fields[1])  # %y has nanoseconds
    if key in self._cache:
      self._cache.move_to_end(key)
      return self._cache[key]
    if size > MAX_FETCH:
      raise documents.DocumentError(f"{path} is {size / 1e6:.0f} MB; inspect it with bash")
    if size <= READ_PART:
      data = await self.session.read_file(path)
    else:
      made = await self.session.exec(
          f"d=$(mktemp -d) && split -b {READ_PART} -a 3 -- {quoted} \"$d/p\" && ls -1 \"$d\"/p*", 120
      )
      parts = [p for p in made["output"].splitlines() if p.startswith("/")]
      if made["exit_code"] or not parts:
        raise documents.DocumentError(f"cannot read {path}: {made['output'].strip()[:200]}")
      data = b"".join([await self.session.read_file(p) for p in parts])
      await self.session.exec(f"rm -r -- {shlex.quote(posixpath.dirname(parts[0]))}", 30)
    self._cache[key] = data
    while sum(map(len, self._cache.values())) > CACHE_BYTES and len(self._cache) > 1:
      self._cache.popitem(last=False)
    return data

  async def text(self, path: str, pages: str = "", sheet: str = "") -> str:
    """Extracts what a document says, once for all the parts it is read in."""
    if not path.startswith("/"):
      path = posixpath.join(self.session.workdir, path)
    data = await self.fetch(path)
    key = (path, hash(data), pages, sheet)
    async with self._reading[f"text of {path}"]:
      if key not in self._extracted:
        self._extracted[key] = await asyncio.to_thread(documents.text, path, data, pages, sheet)
        while sum(map(len, self._extracted.values())) > KEPT_CHARS and len(self._extracted) > 1:
          self._extracted.popitem(last=False)
      self._extracted.move_to_end(key)
      return self._extracted[key]

  def forget(self) -> None:
    """Drops cached files, so that checks read what is there now."""
    self._cache.clear()

  async def read_texts(self) -> None:
    """Extracts the text of every project file, once, the small files first."""
    for path, size in sorted(self.files.items(), key=lambda f: f[1]):
      if not size or path in self.copies or path in self.texts or path in self.unread:
        continue
      if size > INDEX_FILE_BYTES:
        self.unread[path] = "too large"
        continue
      try:
        text = await asyncio.to_thread(documents.text, path, await self.fetch(path))
        if len(text) <= TEXT_CHARS:
          self.texts[path] = text
        else:
          self.unread[path] = f"{len(text)} characters long"
      except taskbridge.Cancelled:
        raise
      except Exception as exc:  # pylint: disable=broad-exception-caught
        self.unread[path] = str(exc)[:120] or type(exc).__name__  # the engineer still learns of it

  async def library(self) -> citations.Library:
    """Returns the project's documents, to look up what a register cites."""
    if self._library is None:
      await self.read_texts()
      texts = {p: self.texts.get(p) for p in self.files if p not in self.copies}
      self._library = await asyncio.to_thread(citations.Library, texts)
    return self._library

  # ---- keeping copies

  async def _pack(self, name: str, paths: list[str]) -> bool:
    """Puts files into an archive of ours, and says whether all of them are in."""
    listed, archive = f"{self.own}/{name}.list", f"{self.own}/{name}.tar"
    try:
      await self.session.write_file(listed, "\n".join(paths) + "\n")
      result = await self.session.exec(f"tar --force-local -cf {shlex.quote(archive)} -P -T {shlex.quote(listed)}", 120)
      problem = result["output"].strip() if result["exit_code"] else ""
    except taskbridge.TaskError as exc:
      problem = str(exc)
    if problem:
      await self.session.log(f"no {name} copy of the files: {problem[:300]}")
    return not problem

  async def _differences(self, name: str) -> dict[str, str]:
    """Compares an archive with the files as they are now: `{path: what differs}`."""
    archive = shlex.quote(f"{self.own}/{name}.tar")
    result = await self.session.exec(f"tar --force-local -df {archive} -P 2>&1", 120)
    found: dict[str, str] = {}
    for line in result["output"].splitlines() if result["exit_code"] else []:
      match = re.match(r"(?:\S*tar(?:\.exe)?: )?(/.*?): (?:Warning: )?(.+)", line)
      if match:
        found[match[1]] = f"{found.get(match[1], '')} {match[2]}".strip()
    return found

  async def snapshot(self, paths: list[str]) -> None:
    """Keeps a copy of the deliverables while a reviewer looks at them."""
    self.saved = False  # if this copy fails, an older one must not come back in its place
    # an archive that was cut short would put cut files in place of good ones
    self.saved = bool(paths) and await self._pack("snapshot", paths)

  async def restore(self) -> list[str]:
    """Undoes any change a reviewer made to a deliverable."""
    altered = sorted(await self._differences("snapshot")) if self.saved else []
    if altered:
      await self.session.exec(f"tar --force-local -xf {shlex.quote(f'{self.own}/snapshot.tar')} -P", 120)
    return altered

  async def altered(self) -> dict[str, str]:
    """Returns the given files that were changed or deleted, each with a copy of the original."""
    if not self.originals:
      return {}
    differs = await self._differences("original")
    paths = [p for p, what in differs.items() if p in self.files and re.search("Contents|Size|stat", what)]
    if paths:
      archive, place = shlex.quote(f"{self.own}/original.tar"), shlex.quote(f"{self.own}/original")
      await self.session.write_file(f"{self.own}/altered.list", "\n".join(paths) + "\n")
      # without -P, tar puts /a/b at <place>/a/b
      await self.session.exec(
          f"mkdir -p {place} && tar --force-local -xf {archive} -C {place} -T {shlex.quote(f'{self.own}/altered.list')}", 120
      )
    return {p: f"{self.own}/original{p}" for p in paths}

  # ---- the ledger and the budget

  def ledger_text(self) -> str:
    if not self.ledger:
      return "(empty)"
    lines = []
    for key, item in self.ledger.items():
      line = f"[{item['status']}] {key} ({item['type']}) {item['text']}"
      for name in ("path", "source", "evidence"):
        if item.get(name):
          line += f" | {name}: {item[name]}"
      lines.append(line)
    return "\n".join(lines)

  def spent(self) -> int:
    """Returns the tokens this task has used, cached ones included.

    With a cost budget set, it returns more if the task is further along in
    that one: tokens then count by what they usually cost, a cached one a tenth
    of a new one, one of output five times as much.
    """
    total = lambda name: sum(count[name] for count in self.tokens.values())
    used = total("input") + total("output")
    if settings.COST_BUDGET:
      cost = total("input") - 0.9 * total("cached") + 5 * total("output")
      used = max(used, cost / settings.COST_BUDGET * settings.TOKEN_BUDGET)
    return int(used)


def _size(size: int) -> str:
  return f"{size} B" if size < 1000 else f"{size / 1000:.0f} KB" if size < 1e6 else f"{size / 1e6:.1f} MB"


def describe(files: dict[str, int], full: int = 200, limit: int = 12_000) -> str:
  """Lists files, or summarizes folder by folder when there are many."""
  if not files:
    return "(none)"
  if len(files) <= full:
    text = "\n".join(f"{size:>10}  {path}" for path, size in files.items())
  else:
    folders: dict[str, list[str]] = {}
    for path in files:
      folders.setdefault(posixpath.dirname(path), []).append(posixpath.basename(path))
    lines = [f"{len(files)} files in {len(folders)} folders"]
    for folder, inside in folders.items():
      more = f", and {len(inside) - 12} more" if len(inside) > 12 else ""
      lines.append(f"{folder}/ ({len(inside)}): {', '.join(inside[:12])}{more}")
    text = "\n".join(lines)
  if len(text) > limit:
    text = text[:limit].rsplit("\n", 1)[0] + "\n[list cut here; use bash to see the rest]"
  return text
