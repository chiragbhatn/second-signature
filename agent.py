"""The agent every role runs on: the official loop plus documents and images.

`base_agent.py` is the official `custom-openai` sample, kept unmodified. It
streams, retries, handles context limits and compacts. `Agent` adds:

- read_document and view, which show the model Office files, PDFs with their
  review markup, CAD drawings and images
- the requirement ledger
- limits on the tokens, turns and time of one step
- for helpers: no writing, neither to files nor in the task's applications
"""

from __future__ import annotations

import asyncio
import base64
import collections
import json
import re
import time
from typing import Any

import settings  # first, because base_agent reads its own settings when imported

import base_agent
import documents
import openai
import prompts
import taskbridge
from workspace import Workspace

IMAGE_PX = 1568  # longest side of an image sent to the model
IMAGE_TOKENS = 1700  # about what such an image costs in the prompt
# once the images in the conversation pass either limit, the older half goes
MAX_IMAGES, MAX_IMAGE_BYTES = 24, 11_000_000
STUB_CHARS = 300  # what stays of an old tool result once notes replace it
SWAP_SHARE = 0.3  # of the length limit: old results shorter than this are not worth a call for notes
PAGE_CHARS = 28_000  # text one read_document call returns
READ_ONLY = {"read_file", "read_document", "view", "mcp_find"}
# how many of the newest tool results shortening a conversation leaves whole
base_agent.KEEP_RECENT_RESULTS = max(4, round(base_agent.KEEP_RECENT_RESULTS * settings.ROOM))
IMAGE_GONE = "[image removed to save context; call view again if you need it]"


# a tool call that a model wrote into its reply instead of making it
WRITTEN_CALL = re.compile(r'<\|?/?tool_call|"(?:commands?|keystrokes|tool_calls?|tool_name|arguments)"\s*:')


class PatientMCPServer(base_agent.MCPServer):
  """Waits for a task's application server that is still starting up.

  The base agent drops a server that does not answer the first time, which
  leaves the task without the applications it is about.
  """

  WAITS = (2, 4, 8, 15, 30, 30, 60)

  async def start(self) -> None:
    for wait in (*self.WAITS, None):
      try:
        await super().start()
        return
      except (taskbridge.TaskError, RuntimeError, ValueError) as exc:
        if wait is None:
          raise
        await self.session.log(f"MCP server {self.name} not ready ({str(exc)[:200]}); again in {wait}s")
        await asyncio.sleep(wait)


base_agent.MCPServer = PatientMCPServer


def _marked(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Like the base agent's `marked`, for messages that carry images.

  Claude accepts a cache mark on a content block, so a message made of blocks
  gets it on its last block instead of on the message.
  """
  out = _base_marked(messages)
  if out is messages:
    return out
  for i in {0, len(out) - 1}:
    content = messages[i].get("content")
    if isinstance(content, list) and content:
      last = {**content[-1], "cache_control": {"type": "ephemeral"}}
      out[i] = {**messages[i], "content": [*content[:-1], last]}
  return out


_base_marked = base_agent.marked
base_agent.marked = _marked


class Aside:
  """The session as a helper sees it: with its own last words and time limit.

  The run's final message is graded, so what a reader or reviewer says must not
  end up in it.
  """

  def __init__(self, session: taskbridge.Session, seconds: float | None = None):
    self._session, self.final_message = session, ""
    self.allow(seconds)

  def allow(self, seconds: float | None) -> None:
    """Sets how long the helper may work from now on."""
    self._end = None if seconds is None else time.monotonic() + seconds

  def time_left(self) -> float | None:
    left = self._session.time_left()
    if self._end is None:
      return left
    own = self._end - time.monotonic()
    return own if left is None else min(own, left)

  def __getattr__(self, name: str) -> Any:
    return getattr(self._session, name)


async def trace(session: Any, title: str, text: str) -> None:
  """Logs a role's whole report while the harness is being developed."""
  if settings.TRACE:
    parts = [text[i : i + 18_000] for i in range(0, len(text), 18_000)]  # a log line holds 20,000
    for n, part in enumerate(parts, 1):
      await session.log(f"<<{title}, part {n} of {len(parts)}>>\n{part}")


# ------------------------------------------------- looking, not changing

LOOKS = set("get list read search find view show check count describe download fetch help info inspect".split())
CHANGES = set(
    "add append apply archive assign cancel clear clone close complete copy create delete disable duplicate edit enable"
    " exec execute execution export fill format forward import insert invite merge modify move new patch post publish"
    " put remove rename reopen replace reply reset resolve restore run save script send set share submit transition"
    " unassign unshare update upload write".split()
)


def _find_text(arguments: Any, names: tuple[str, ...]) -> str:
  """Returns the first text argument with one of these names, also one level down."""
  if not isinstance(arguments, dict):
    return ""
  for key, value in arguments.items():
    if key.lower() in names and isinstance(value, str):
      return value
  return next((t for v in arguments.values() if isinstance(v, dict) and (t := _find_text(v, names))), "")


def changes_something(tool: str, arguments: Any) -> bool:
  """Says whether a call to a task application would change what it holds.

  Many applications offer one tool with an `action`; the others say it in the
  tool's name. The first telling word decides, so `list_shares` is looking.
  Saving a shared file to the workspace is how it is read, so that is allowed.
  """
  action = _find_text(arguments, ("action", "operation"))
  words = re.findall(r"[a-z]+", (action or tool).lower())
  if "sql" in words:
    said = _find_text(arguments, ("sql", "query", "statement"))
    return not re.match(r"[\s(]*(select|show|describe|desc|explain|with)\b", said, re.I)
  if "save" in words and "workspace" in words:
    return False
  return next((w in CHANGES for w in words if w in CHANGES or w in LOOKS), False)


# --------------------------------------------------------------- tools

TOOL_READ_DOCUMENT = base_agent.tool(
    "read_document",
    "Read a PDF, Word, Excel, PowerPoint, DXF, email, CSV or text file as text. Shows tracked changes, comments, hidden"
    " sheets, and formulas next to their values. Long files come in parts.",
    ["path"],
    path={"type": "string"},
    pages={"type": "string", "description": "PDF pages, such as '3' or '1-4,9'. All pages by default."},
    sheet={"type": "string", "description": "One Excel sheet by name. All sheets by default."},
    start={"type": "integer", "description": "Character to continue from, as given by the previous part."},
)
TOOL_VIEW = base_agent.tool(
    "view",
    "Look at one PDF page, DXF drawing or image. Use region to zoom in: a smaller region is shown in finer detail.",
    ["path"],
    path={"type": "string"},
    page={"type": "integer", "description": "PDF page, from 1."},
    region={
        "type": "array",
        "items": {"type": "number"},
        "description": "[left, top, right, bottom] as fractions of the page, from 0 to 1.",
    },
)
TOOL_LEDGER = base_agent.tool(
    "ledger",
    "Add or update items in the requirement ledger, and get the whole ledger back. Send only new or changed items.",
    ["items"],
    items={
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Short and stable, such as D1 or R4."},
                "type": {"type": "string", "enum": ["deliverable", "requirement", "constraint", "action"]},
                "text": {"type": "string"},
                "source": {"type": "string", "description": "File, page or clause it comes from."},
                "path": {"type": "string", "description": "For a deliverable: its absolute path."},
                "status": {"type": "string", "enum": ["open", "done", "not applicable"]},
                "evidence": {"type": "string", "description": "How you know it is met."},
            },
            "required": ["id"],
        },
    },
)


class Agent(base_agent.Agent):
  """The official agent loop, resumable, with documents, images and limits."""

  def __init__(self, session: Any, work: Workspace, role: str, look_only: bool = False, effort: str = ""):
    super().__init__(session)
    self.work, self.role, self.look_only = work, role, look_only
    self.turns, self.max_turns = 0, 0  # 0 is no limit
    self.began: float = work.spent()
    self.ceiling: float = settings.TOKEN_BUDGET  # the task's total at which this step ends
    self.closing = prompts.CLOSING
    self.images: list[tuple[str, bytes]] = []  # shown after the tool results
    if look_only:
      self.tools = [t for t in self.tools if t["function"]["name"] not in ("write_file", "edit_file")]
    if settings.DOCUMENTS:
      self.tools.append(TOOL_READ_DOCUMENT)
    if self.vision:
      self.tools.append(TOOL_VIEW)
    if effort:
      self.effort = {"reasoning_effort": effort}

  @property
  def vision(self) -> bool:
    return settings.VISION and not self.work.blind

  async def open(self, system: str, request: str, apps: bool = True, **fields: Any) -> None:
    """Starts the conversation."""
    mcp = await self.connect_mcp() if apps else ""
    left = self.session.time_left()
    tools = (prompts.TOOLS_READ if settings.DOCUMENTS else "") + (prompts.TOOLS_VIEW if self.vision else "")
    minutes = "unlimited" if left is None else int(max(0, left - self.finish_margin) // 60)
    self.messages = [
        {
            "role": "system",
            "content": system.format(
                workdir=self.session.workdir, tools=tools, mcp=mcp, minutes=minutes, files_bind=prompts.FILES_BIND, **fields
            ),
        },
        {"role": "user", "content": request},
    ]

  def set_margin(self, keep: float = 0) -> None:
    """Sets how long before the end this step stops working and sums up."""
    left = self.session.time_left()
    self.finish_margin = 0 if left is None else min(base_agent.FINISH_MARGIN_SEC, max(left, 0) / 4) + keep

  def budget_used(self) -> float:
    """Returns the share of this step's token budget that is used."""
    return min(1.0, (self.work.spent() - self.began) / max(1, self.ceiling - self.began))

  def used_up(self) -> str:
    """Names the limit this step has reached, if any."""
    left = self.session.time_left()
    if left is not None and left < self.finish_margin:
      return "The time for this step is almost up."
    if self.work.spent() > self.ceiling:
      return "The token budget for this step is used up."
    if self.max_turns and self.turns >= self.max_turns:
      return "You have used all the turns of this step."
    return ""

  async def answer(self) -> str:
    """Runs tool calls until the model replies without one."""
    nudges, head, demand = 0, "", False
    in_a_row = in_all = 0  # replies that only described a call, or had no end
    while True:
      if why := self.used_up():
        return await self.finish(why)
      try:
        reply = await (self.demand_call() if demand else self.complete(head=head))
      except base_agent.OutOfTime:
        return await self.finish("Time is almost up, and the model is not answering.")
      except base_agent.CutOff:
        return await self.finish("The time for this step is almost up.")
      self.turns += 1
      arguments = [base_agent.parse_arguments(call) for call in reply.calls.values()]
      if reply.text or reply.calls:
        self.messages.append(reply.message())
      text = base_agent.visible(head + reply.text)
      if text:
        self.session.final_message = text
      if not reply.calls:
        words, cut_off = base_agent.visible(reply.text), reply.finish == "length"
        described = bool(words) and self.only_described(text)
        if (described or words and cut_off) and in_a_row < 3 and in_all < 40:
          nudges, in_a_row, in_all, demand = 0, in_a_row + 1, in_all + 1, described
          if described and cut_off:  # thousands of words that ran nothing: an example not to follow
            self.messages[-1] = {"role": "assistant", "content": words[:STUB_CHARS] + "\n[... cut off ...]"}
          head = "" if described else head + reply.text
          self.say(prompts.NOTHING_RAN if described else prompts.CUT_OFF.format(limit=self.max_output))
          continue
        if words or nudges >= 2:
          return text or self.session.final_message
        nudges += 1
        if cut_off:
          self.think_less()
          self.say(prompts.THOUGHT_TOO_LONG.format(limit=self.max_output))
        else:
          self.say(f"Continue the task. When it is done, stop calling tools. {self.closing}")
        continue
      nudges, head, demand, in_a_row = 0, "", False, 0
      await self.run_calls(reply, arguments)
      if self.prompt_tokens > self.compact_at():
        await self.compact()

  def only_described(self, text: str) -> bool:
    """Whether a reply holds a tool call that was written as text, which runs nothing.

    Small models do this, some in the format of another agent they know.
    """
    names = "|".join(re.escape(t["function"]["name"]) for t in self.tools)
    return bool(WRITTEN_CALL.search(text) or names and re.search(rf"\b(?:{names})\(\w+\s*=", text))

  async def demand_call(self) -> base_agent.Reply:
    """Has the next reply be a tool call, where the service lets us demand one."""
    try:
      return await self.complete(tool_choice="required")
    except (openai.BadRequestError, base_agent.StreamBadRequest) as exc:
      await self.session.log(f"this model cannot be made to call a tool: {str(exc)[:200]}")
      return await self.complete()

  def think_less(self) -> None:
    """Lowers the reasoning level by one, after a reply that ran into its output limit.

    At the same level the next reply usually does the same again: one real run
    spent its whole budget on thinking and never called a tool.
    """
    lower = {"max": "high", "xhigh": "high", "high": "medium", "medium": "low"}
    if level := lower.get(self.effort.get("reasoning_effort", "")):
      self.effort = {"reasoning_effort": level}

  async def finish(self, why: str) -> str:
    """Asks for the closing answer, without tools, when a limit is reached."""
    self.say(f"{why} Stop working now. {self.closing}")
    left = self.session.time_left()
    reserve = 0 if left is None else left - max(5, taskbridge.time_share(left, 30))
    try:
      reply = await self.complete(tool_choice="none", reserve=reserve, head="")
      text = base_agent.visible(reply.text)
    except (base_agent.CutOff, base_agent.OutOfTime, openai.OpenAIError):
      text = ""
    return text or self.session.final_message

  def say(self, text: str) -> None:
    self.messages.append({"role": "user", "content": text})

  async def run_calls(self, reply: base_agent.Reply, arguments: list[Any]) -> None:
    """Runs one reply's tool calls; pure reads run side by side."""
    calls = list(reply.calls.values())

    async def one(call: dict[str, Any], args: Any) -> str:
      return await self.run_tool(call["name"], args) if isinstance(args, dict) else args

    if all(call["name"] in READ_ONLY for call in calls):
      results = await asyncio.gather(*(one(c, a) for c, a in zip(calls, arguments)))
    else:
      results = [await one(c, a) for c, a in zip(calls, arguments)]
    for call, args, result in zip(calls, arguments, results):
      if reply.finish == "length" and isinstance(args, str):
        result += f" Your reply hit the {self.max_output}-token output limit; write large files in parts."
        self.think_less()
      self.messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
    left = self.session.time_left()
    if left is not None:
      self.messages[-1]["content"] += f"\n[{int(max(0, left - self.finish_margin) // 60)} minutes left]"
    if (used := self.budget_used()) > 0.5:
      self.messages[-1]["content"] += f"\n[{1 - used:.0%} of this step's token budget left]"
    self.show_images()

  # ---- images

  def show_images(self) -> None:
    """Adds the images the last calls asked for as one user message."""
    if not self.images:
      return
    blocks: list[dict[str, Any]] = []
    for note, jpeg in self.images:
      url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
      blocks += [{"type": "text", "text": note}, {"type": "image_url", "image_url": {"url": url}}]
    self.images = []
    self.messages.append({"role": "user", "content": blocks})
    shown = self._image_blocks()
    if len(shown) > MAX_IMAGES or sum(len(b["image_url"]["url"]) for _, _, b in shown) > MAX_IMAGE_BYTES:
      self.drop_images(keep=max(1, len(shown) // 2))

  def _image_blocks(self) -> list[tuple[list[dict[str, Any]], int, dict[str, Any]]]:
    return [
        (m["content"], i, block)
        for m in self.messages
        if isinstance(m.get("content"), list)
        for i, block in enumerate(m["content"])
        if block.get("type") == "image_url"
    ]

  def drop_images(self, keep: int = 0) -> int:
    """Replaces all but the newest `keep` images with a note."""
    shown = self._image_blocks()
    old = shown[: len(shown) - keep]
    for content, i, _ in old:
      content[i] = {"type": "text", "text": IMAGE_GONE}
    return len(old)

  def estimate_prompt_tokens(self) -> int:
    """Counts an image by what it costs, not by its base64 length."""
    chars = images = 0
    for m in self.messages:
      content = m.get("content")
      if isinstance(content, list):
        images += sum(b.get("type") == "image_url" for b in content)
        m = {**m, "content": [b for b in content if b.get("type") != "image_url"]}
      chars += len(json.dumps({k: v for k, v in m.items() if k != "output_items"}))
    return chars // 4 + images * IMAGE_TOKENS

  async def compact(self, force: bool = False) -> bool:
    """Shortens the conversation, keeping the ledger in view.

    The official routine cuts only the oldest results. The provider then has to
    read all that follows them as new input, and a few calls later the next cut
    is due: on one task that took 45% of the money, and the model opened the same
    documents again. So the model's own notes replace every text it has read, and
    the official routine is there for when that is not possible or not enough.
    """
    if settings.NOTES and not force and await self.swap_for_notes():
      return True
    dropped = self.drop_images(keep=0 if force else 2)
    before = self.messages
    done = await super().compact(force)
    if self.messages is not before and self.work.ledger:
      notes = self.messages[2]
      notes["content"] += "\n\nThe requirement ledger as it stands:\n" + self.work.ledger_text()
    return done or bool(dropped)

  async def swap_for_notes(self) -> bool:
    """Has the model take notes, and removes the tool results it has read."""
    unread = {id(m) for m in self.unread()}
    old = [m for m in self.messages if m["role"] == "tool" and id(m) not in unread and len(m["content"]) > 2 * STUB_CHARS]
    if sum(len(m["content"]) for m in old) // 4 < self.compact_at() * SWAP_SHARE:
      return False  # something else makes the conversation long
    ask = {"role": "user", "content": prompts.TAKE_NOTES}
    try:
      reply = await self.stream(self.messages + [ask], "none", self.finish_margin)
    except (openai.APIError, base_agent.StreamCut, base_agent.CutOff, asyncio.TimeoutError) as exc:
      await self.session.log(f"context: taking notes failed ({str(exc)[:200] or 'out of time'})")
      return False
    await self.report(reply)
    notes = base_agent.visible(reply.text)
    if not notes or reply.finish is None:
      await self.session.log("context: no notes came back, so the texts are kept")
      return False
    if reply.finish == "length":
      notes += "\n[the notes were cut off at the output limit]"
    for m in old:
      m["content"] = m["content"][:STUB_CHARS] + "\n[... removed: see your notes ...]"
    self.drop_images(keep=1)
    self.say(prompts.YOUR_NOTES.format(notes=notes))
    self.prompt_tokens = self.estimate_prompt_tokens()
    await self.session.log(f"context: {len(old)} tool results replaced by {len(notes)} characters of notes")
    return True

  async def remedy(self, error: str) -> bool:
    """Falls back to text if an endpoint refuses images."""
    if re.search(r"image|multimodal|vision", error, re.I) and self._image_blocks():
      self.work.blind = True
      self.drop_images()
      self.tools = [t for t in self.tools if t["function"]["name"] != "view"]
      await self.session.log(f"the endpoint refused images, so view is off: {error[:200]}")
      return True
    return await super().remedy(error)

  async def report(self, reply: base_agent.Reply) -> None:
    usage = reply.usage
    if usage is not None:
      details = getattr(usage, "prompt_tokens_details", None)
      self.work.tokens.setdefault(self.role, collections.Counter()).update({
          "calls": 1,
          "input": usage.prompt_tokens or 0,
          "cached": getattr(details, "cached_tokens", 0) or 0,
          "output": usage.completion_tokens or 0,
      })
    await super().report(reply)

  # ---- tools

  async def run_tool(self, name: str, args: dict[str, Any]) -> str:
    own = {
        "read_document": self.read_document,
        "view": self.view,
        "ledger": self.update_ledger,
    }.get(name)
    offered = {t["function"]["name"] for t in self.tools}
    if name not in offered and name not in self.mcp:
      return f"error: there is no tool named {name}"
    if self.look_only and (blocked := self.blocked(name, args)):
      return f"error: you may look but not change anything, and {blocked} would change something"
    if own is None:
      return await super().run_tool(name, args)
    await self.session.log(f"{name} {json.dumps(args)[:400]}")
    try:
      return await own(**args)
    except (documents.DocumentError, taskbridge.TaskError) as exc:
      return f"error: {exc}"
    except taskbridge.Cancelled:
      raise
    except Exception as exc:  # pylint: disable=broad-exception-caught
      return f"error: {type(exc).__name__}: {str(exc)[:300]}"

  def blocked(self, name: str, args: dict[str, Any]) -> str:
    """Names the application tool a call would change something with, or ""."""
    if name == "mcp_call":
      name, args = str(args.get("tool", "")), args.get("arguments") or {}
      if isinstance(args, str):
        try:
          args = json.loads(args)
        except ValueError:
          return ""  # the call itself reports the mistake
    return name if name in self.mcp and changes_something(self.mcp[name][1]["name"], args) else ""

  async def read_document(self, path: str, pages: str = "", sheet: str = "", start: int = 0) -> str:
    text = await self.work.text(path, str(pages or ""), sheet or "")
    start = max(0, int(start or 0))
    part = text[start : start + PAGE_CHARS]
    if not part:
      return "(nothing there: the text ends at character " + f"{len(text)})"
    end = start + len(part)
    if end < len(text):
      part += f"\n[characters {start} to {end} of {len(text)}; call again with start={end} for more]"
    return part

  async def view(self, path: str, page: int = 1, region: Any = None) -> str:
    data = await self.work.fetch(path)
    jpeg, note = await asyncio.to_thread(documents.render, path, data, int(page or 1), region, IMAGE_PX)
    self.images.append((note, jpeg))
    return f"{note}. The image follows."

  async def update_ledger(self, items: list[dict[str, Any]]) -> str:
    if not isinstance(items, list) or not all(isinstance(i, dict) and i.get("id") for i in items):
      return "error: items is a list of objects, each with an id"
    for item in items:
      key = str(item["id"])
      known = self.work.ledger.setdefault(key, {"type": "requirement", "text": "", "status": "open"})
      known.update({k: str(v) for k, v in item.items() if k != "id" and v is not None})
    still = sum(i["status"] == "open" for i in self.work.ledger.values())
    return f"{len(self.work.ledger)} items, {still} open\n{self.work.ledger_text()}"
