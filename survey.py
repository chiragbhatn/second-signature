"""Has every project document read, by parallel readers: once before the work, once after.

The answer to an assignment often hangs on one line in one of a hundred
documents, and a model that reads while it works opens the ones it expects to
matter. So the documents are dealt out to readers.

- `survey`, before the work: what does each document say, and where. The
  engineer starts from those notes, which take up a small part of the context
  that the documents themselves would cost on every later turn. One more reader
  looks through the task's own applications, if it has any.
- `sweep`, after the work, if a register of requirements was asked for: which
  requirements in these documents are missing from it, and which rows are wrong.
"""

from __future__ import annotations

import asyncio
import collections
import dataclasses
import posixpath
import time

import settings  # first, because base_agent reads its own settings when imported

import agent
import citations
import prompts
import taskbridge
from workspace import Workspace

ONE_SITTING = 45_000  # characters the engineer can well read alone
SHARE_CHARS = 50_000  # what one reader gets
LONG_CHARS = 120_000  # a longer document is searched when needed, not read
TOTAL_CHARS = 1_500_000
PICTURE_CHARS = 8_000  # what looking at one picture costs, as text
NOTES_CHARS = int(150_000 * settings.ROOM)  # all notes together
AT_ONCE = 6
MAX_SEC, TIME_SHARE = 40 * 60, 0.12
READER_TURNS, APPS_TURNS = 12, 40

# of a long document, the second reading covers this much around each clause cited
BEFORE, AFTER = 6_000, 10_000
EXTRACT_CHARS = 600_000  # all extracts together
SWEEP_MAX_SEC = 25 * 60


@dataclasses.dataclass
class Document:
  """A project file, or a part of one, that a reader gets to read."""

  path: str
  about: str
  text: str
  picture: bool = False

  @property
  def weight(self) -> int:
    return len(self.text) + PICTURE_CHARS * self.picture


async def collect(work: Workspace) -> tuple[list[Document], dict[str, str]]:
  """Returns the documents to read, and why the other files are left out."""
  await work.read_texts()
  found, left, room = [], dict(work.unread), TOTAL_CHARS
  for path, text in work.texts.items():
    about, picture = work.cards.get(path, ("", False))
    document = Document(path, about, text, picture and settings.VISION)
    if len(text) > LONG_CHARS:
      left[path] = f"{len(text)} characters long"
    elif document.weight > room:
      left[path] = "no room"
    else:
      room -= document.weight
      found.append(document)
  return found, left


def deal(found: list[Document]) -> list[list[Document]]:
  """Groups documents into shares, keeping neighbours in a folder together."""
  shares: list[list[Document]] = []
  size = 0
  for document in sorted(found, key=lambda d: d.path):
    if not shares or size + document.weight > SHARE_CHARS:
      shares.append([])
      size = 0
    shares[-1].append(document)
    size += document.weight
  return shares


def helper(session: taskbridge.Session, work: Workspace, role: str, seconds: float, turns: int, share: float) -> agent.Agent:
  """Returns a reader: it can read documents and look at pictures, no more."""
  reader = agent.Agent(agent.Aside(session, seconds), work, role, look_only=True, effort=settings.SURVEY_EFFORT)
  reader.tools = [t for t in reader.tools if t["function"]["name"] in ("read_document", "view")]
  reader.closing = prompts.CLOSING_READER
  reader.ceiling, reader.max_turns = settings.TOKEN_BUDGET * share, turns
  reader.set_margin()
  return reader


def shown(share: list[Document]) -> str:
  """Sets out a share of the documents for a reader's request."""
  return "\n\n".join(
      f'<document path="{d.path}" about="{d.about}">\n{prompts.LOOK_AT_IT if d.picture else ""}{d.text}\n</document>'
      for d in share
  )


def time_limit(session: taskbridge.Session, longest: float) -> float:
  total = session.time_left()
  return longest if total is None else min(longest, total * TIME_SHARE)


async def survey(session: taskbridge.Session, work: Workspace) -> str:
  """Returns notes on the project's documents and applications, or ""."""
  found, left = await collect(work)
  shares = deal(found) if sum(d.weight for d in found) > ONE_SITTING else []
  if not shares and not session.mcp_servers:
    return ""
  end = time.monotonic() + time_limit(session, MAX_SEC)
  chars = min(14_000, NOTES_CHARS // (len(shares) + 1))
  limits = {"words": chars // 7}  # a word with its space, or a number with its unit
  seats = asyncio.Semaphore(AT_ONCE)

  async def read(share: list[Document]) -> str:
    async with seats:
      reader = helper(session, work, "reader", end - time.monotonic(), READER_TURNS, settings.SURVEY_SHARE)
      request = prompts.READER_REQUEST.format(instruction=session.instruction, documents=shown(share))
      await reader.open(prompts.READER, request, apps=False, **limits)
      return await reader.answer()

  async def look_through() -> str:
    reader = helper(session, work, "reader", end - time.monotonic(), APPS_TURNS, settings.SURVEY_SHARE)
    request = prompts.APPS_REQUEST.format(instruction=session.instruction)
    await reader.open(prompts.APPS_READER, request, **limits)
    return await reader.answer() if reader.mcp else ""

  jobs = [read(s) for s in shares] + ([look_through()] if session.mcp_servers else [])
  notes = []
  for share, result in zip([*shares, []], await together(session, "survey", jobs)):
    if result:
      notes.append(result[: 2 * chars].strip())
    for document in share:
      if posixpath.basename(document.path) not in result:
        left[document.path] = "the notes do not cover it"
  await session.log(f"survey: {len(shares)} shares of {len(found)} documents, {len(notes)} reports, {len(left)} files left out")
  if not notes:
    return ""
  if left:
    listed = [f"- {path} ({why})" for path, why in sorted(left.items())]
    more = f"\n- and {len(listed) - 80} more" if len(listed) > 80 else ""
    notes.append("Not in these notes. Open or search these yourself if they could matter:\n" + "\n".join(listed[:80]) + more)
  return "\n\n".join(notes)


async def together(session: taskbridge.Session, what: str, jobs: list) -> list[str]:
  """Runs readers side by side; one that fails leaves an empty report."""
  results = await asyncio.gather(*jobs, return_exceptions=True)
  for n, result in enumerate(results):
    if isinstance(result, taskbridge.Cancelled):
      raise result
    if isinstance(result, BaseException):
      await session.log(f"{what}: a reader failed: {type(result).__name__}: {str(result)[:300]}")
      results[n] = ""
  return results


# ------------------------------------------------- the second reading


def around(path: str, about: str, text: str, places: list[int]) -> list[Document]:
  """Cuts out of a long document what stands around the given places."""
  spans: list[list[int]] = []
  for place in sorted(places):
    start, end = max(0, place - BEFORE), min(len(text), place + AFTER)
    if spans and start <= spans[-1][1]:
      spans[-1][1] = end
    else:
      spans.append([start, end])
  return [
      Document(path, f"{about}. Extract: characters {a} to {min(a + SHARE_CHARS, end)} of {len(text)}", text[a : min(a + SHARE_CHARS, end)])
      for start, end in spans
      for a in range(start, end, SHARE_CHARS)
  ]


async def sweep(session: taskbridge.Session, work: Workspace, rows: list[citations.Row], seconds: float | None) -> str:
  """Has a register compared with the documents, clause by clause.

  Nobody finds every requirement in one reading, so the documents are read
  again, now with the register in hand. Of a document too long to read whole,
  the readers get what stands around the clauses the register cites, because a
  requirement that was missed is mostly close to one that was not.
  """
  library = await work.library()
  found, _ = await collect(work)
  cited: dict[str, list[citations.Row]] = collections.defaultdict(list)
  for row in rows:
    for path in library.find(row["document"])[:2]:
      cited[path].append(row)
  extracts, room = [], EXTRACT_CHARS
  for path, its in cited.items():
    if len(text := work.texts.get(path, "")) > LONG_CHARS:
      places = [p for row in its for p in library.places(path, row["clause"])]
      for part in around(path, work.cards.get(path, ("", False))[0], text, places):
        if part.weight <= room:
          room -= part.weight
          extracts.append(part)
  shares = deal(found) + deal(extracts)
  if not shares:
    return ""
  end = time.monotonic() + min(time_limit(session, SWEEP_MAX_SEC), SWEEP_MAX_SEC if seconds is None else seconds)
  chars = min(9_000, NOTES_CHARS // len(shares))
  seats = asyncio.Semaphore(AT_ONCE)

  async def compare(share: list[Document]) -> str:
    async with seats:
      reader = helper(session, work, "register reader", end - time.monotonic(), READER_TURNS, settings.REVIEW_SHARE)
      its = {row["row"]: row for d in share for row in cited.get(d.path, [])}
      request = prompts.SWEEP_REQUEST.format(
          instruction=session.instruction,
          rows="\n".join(f"row {n}: {row['all'][:400]}" for n, row in its.items()) or "(no row cites these documents)",
          documents=shown(share),
      )
      await reader.open(prompts.SWEEPER, request, apps=False, words=chars // 7)
      return (await reader.answer())[: 2 * chars].strip()

  reports = await together(session, "register", [compare(s) for s in shares])
  said = [r for r in reports if len(r) > 60]  # a shorter one says there is nothing
  await session.log(f"register: {len(rows)} rows read against {len(shares)} shares, {len(extracts)} of them extracts; {len(said)} reports")
  return "\n\n".join(said)
