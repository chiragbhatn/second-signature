"""Second Signature: work done and checked the way an engineering office does it.

`solve()` runs one task:

1. The project files are listed and described. Parallel readers go through the
   documents, except very long ones, and say what each holds and where
   (`survey.py`).
2. A second engineer works the assignment out independently, before there is any
   work to agree with.
3. The engineer does the work, keeping a ledger of every deliverable and
   requirement.
4. When it says it is done, the gate checks the files themselves, with no model:
   do they exist, open and parse, do they follow the project's own templates, are
   formulas calculated, is placeholder text left, are ledger items open, do the
   clauses and numbers of a requirement register stand in the documents it cites
   (`citations.py`). Problems go back to the engineer.
5. A reviewer who cannot write compares the deliverables, the second opinion and
   the sources. If there is a register, readers go through the documents once
   more to find what it lacks. All findings go back to the engineer, and the
   reviewer looks again until nothing serious is left.

The model loop underneath (streaming, retries, context limits, compaction) is
the official `custom-openai` sample, kept unmodified in `base_agent.py`.

Every part can be switched off from the environment, see `settings.py`.
"""

from __future__ import annotations

import asyncio
import json
import posixpath
import re
from typing import Any, Awaitable

import settings  # first, because base_agent reads its own settings when imported

import agent
import base_agent
import checks
import citations
import documents
import prompts
import survey
import taskbridge
from workspace import Workspace, describe, limit_requests

# shares of the time: the longest a second opinion may take, and what is kept
# back from the engineer's first pass for review and fixes
SECOND_TIME, SECOND_MAX_SEC = 0.15, 45 * 60
REVIEW_TIME, REVIEW_MAX_SEC = 0.20, 60 * 60
MIN_REVIEW_SEC = 240  # a review that cannot get this long is skipped
SECOND_TURNS, REVIEW_TURNS = 80, 80
# (turns, share of the time) after which the engineer is told if nothing is there yet
REMINDERS = ((40, 0.4), (80, 0.6), (120, 0.8))
OUTPUT_DIR = re.compile(r"(^|/)(out|outputs?|submissions?|deliverables?|final|issued?)(/|$)", re.I)


async def attempt(session: taskbridge.Session, what: str, step: Awaitable[Any], fallback: Any) -> Any:
  """Runs a step the work can do without, and goes on without it if it fails."""
  try:
    return await step
  except taskbridge.Cancelled:
    raise
  except Exception as exc:  # pylint: disable=broad-exception-caught
    await session.log(f"{what} failed, going on without it: {type(exc).__name__}: {str(exc)[:500]}")
    return fallback


# --------------------------------------------------------------- roles


class Engineer(agent.Agent):
  """Does the work, and answers for it at the gate."""

  def __init__(self, session: taskbridge.Session, work: Workspace):
    super().__init__(session, work, "engineer")
    self.ceiling = settings.TOKEN_BUDGET * settings.WORK_SHARE
    self.reminders, self.given = list(REMINDERS), session.time_left()
    if settings.LEDGER:
      self.tools.append(agent.TOOL_LEDGER)

  async def run_calls(self, reply: base_agent.Reply, arguments: list[Any]) -> None:
    """Runs the calls, and from time to time asks for a first version of the work.

    It asks again when the budget planned for this step ends, and then lets the
    step go on: a missing file matters more than what the rest would pay for. A
    model that was told to stop does not start again easily.
    """
    await super().run_calls(reply, arguments)
    left = self.session.time_left()
    used = 0 if left is None else (self.given - left) / max(1, self.given - self.finish_margin)
    used = max(used, self.budget_used())
    due, last = False, self.work.spent() > self.ceiling
    if self.reminders and (self.turns >= self.reminders[0][0] or used >= self.reminders[0][1]):
      due = bool(self.reminders.pop(0))
    if due or last:
      inputs = {posixpath.basename(p).lower() for p in self.work.files}
      named = any(posixpath.basename(n).lower() not in inputs for n in checks.named_files(self.session.instruction))
      try:
        changed = await self.work.changed()
        if not deliverables(self.work, changed) and (named or not changed):
          self.say(prompts.NOTHING_YET)
          self.ceiling = settings.TOKEN_BUDGET if last else self.ceiling
      except taskbridge.Cancelled:
        raise
      except taskbridge.TaskError as exc:
        await self.session.log(f"could not look for deliverables: {exc}")

  async def deliver(self, message: str = "", keep: float = 0) -> str:
    """Works until the deliverables pass the gate or a limit is reached.

    Args:
      message: What to tell the engineer first, such as review findings.
      keep: Seconds to leave on the clock for later steps.
    """
    self.set_margin(keep)
    if message:
      self.say(message)
    summary = await self.answer()
    earlier: set[str] = set()
    for _ in range(settings.GATE_ROUNDS):
      if more := self.work.spent() > self.ceiling:
        self.ceiling = settings.TOKEN_BUDGET
      if self.used_up():
        break
      problems = await attempt(self.session, "gate", gate(self.work), None)
      if problems is None:
        break
      await self.session.log(f"gate: {len(problems)} problems {json.dumps(problems)[:1500]}")
      # what was already reported and left as it is has been answered
      if not set(problems) - earlier:
        break
      earlier |= set(problems)
      self.say(more * prompts.BUDGET_AGAIN + prompts.GATE.format(problems="\n".join(f"- {p}" for p in problems)))
      summary = await self.answer() or summary
    return summary


async def second_opinion(session: taskbridge.Session, work: Workspace, briefing: str) -> str:
  """Has the assignment worked out by someone who cannot see the work.

  This runs before the engineer starts, so there is nothing to agree with, and
  the project files are still as they were given.
  """
  total = session.time_left()
  seconds = SECOND_MAX_SEC if total is None else min(SECOND_MAX_SEC, total * SECOND_TIME)
  second = agent.Agent(
      agent.Aside(session, seconds), work, "second engineer", look_only=True, effort=settings.REVIEW_EFFORT
  )
  second.closing = prompts.CLOSING_SECOND
  second.ceiling, second.max_turns = settings.TOKEN_BUDGET * settings.SECOND_SHARE, SECOND_TURNS
  second.set_margin()
  await second.open(prompts.SECOND, briefing)
  report = await second.answer()
  await session.log(f"second opinion: {len(report)} characters")
  await agent.trace(session, "second opinion", report)
  return report


class Reviewer(agent.Agent):
  """Checks the work against the sources, without write tools."""

  def __init__(self, session: taskbridge.Session, work: Workspace):
    super().__init__(agent.Aside(session), work, "reviewer", look_only=True, effort=settings.REVIEW_EFFORT)
    self.closing = prompts.CLOSING_REVIEW
    self.ceiling = settings.TOKEN_BUDGET * settings.REVIEW_SHARE

  async def check(
      self, briefing: str, second: str, summary: str, seconds: float | None
  ) -> list[dict[str, str]] | None:
    """Returns the defects found, or None if the reviewer gave no verdict.

    No verdict is not a pass, so the caller has someone else look.
    """
    self.session.allow(seconds)
    self.set_margin()
    self.max_turns = self.turns + REVIEW_TURNS
    changed = await attempt(self.session, "listing the changes", self.work.changed(), {})
    altered = await attempt(self.session, "comparing with the originals", self.work.altered(), {})
    await attempt(self.session, "snapshot", self.work.snapshot(list(changed)), None)
    if self.messages:
      self.say(prompts.REVIEW_AGAIN.format(summary=summary))
    else:
      await self.open(
          prompts.REVIEWER,
          prompts.REVIEW_REQUEST.format(
              briefing=briefing,
              second=second or "(none)",
              register=prompts.REGISTER_ELSEWHERE if settings.SWEEP else "",
              ledger=self.work.ledger_text(),
              changed=describe(changed),
              altered="\n".join(f"- {path}, original: {copy}" for path, copy in altered.items()) or "(none)",
              summary=summary,
          ),
      )
    findings = await attempt(self.session, "review", self.verdict(), None)
    # also after a review that broke off
    if undone := await attempt(self.session, "comparing with the snapshot", self.work.restore(), []):
      await self.session.log(f"review: restored files the reviewer had changed: {undone[:10]}")
    count = "no verdict" if findings is None else f"{len(findings)} findings"
    await self.session.log(f"review: {count} {json.dumps(findings)[:3000]}")
    return findings

  async def verdict(self) -> list[dict[str, str]] | None:
    """Has the reviewer look, and asks once more if no verdict comes of it."""
    findings = parse_verdict(reply := await self.answer())
    if findings is None:
      self.say(self.closing)
      findings = parse_verdict(again := await self.answer())
      if findings is None and len(prose := max(reply, again, key=len).strip()) > 200:
        findings = [{"severity": "major", "problem": prose[:6000]}]
    return findings


def parse_verdict(reply: str) -> list[dict[str, str]] | None:
  """Reads the reviewer's JSON, tolerating text or a code fence around it.

  Returns None if there is no verdict in the reply.
  """
  decoder = json.JSONDecoder()
  for match in re.finditer(r"\{", reply):
    try:
      value, _ = decoder.raw_decode(reply[match.start():])
    except ValueError:
      continue
    if not isinstance(value, dict) or not {"verdict", "findings"} & set(value):
      continue
    found = value.get("findings")
    out = []
    for item in found if isinstance(found, list) else []:
      if isinstance(item, dict) and (item.get("problem") or item.get("fix")):
        finding = {k: str(v) for k, v in item.items() if v}
        finding["severity"] = finding.get("severity", "major").lower()
        out.append(finding)
    return out
  return [] if re.fullmatch(r"\W*pass(ed)?\W*", reply, re.I) else None


def findings_text(findings: list[dict[str, str]]) -> str:
  order = {"blocking": 0, "major": 1, "minor": 2}
  lines = []
  for n, f in enumerate(sorted(findings, key=lambda f: order.get(f["severity"], 1)), 1):
    line = f"{n}. [{f['severity']}] {f.get('where', '')}: {f.get('problem', '')}"
    for name in ("evidence", "fix"):
      if f.get(name):
        line += f"\n   {name}: {f[name]}"
    lines.append(line)
  return "\n".join(lines)


# ---------------------------------------------------------------- gate


def deliverables(work: Workspace, changed: dict[str, int]) -> list[str]:
  """Picks the deliverables among the files that were created or changed."""
  claimed = {i.get("path") for i in work.ledger.values() if i["type"] == "deliverable"}
  asked = {posixpath.basename(n).lower() for n in checks.named_files(work.session.instruction)}
  return [
      p for p in changed
      if p in claimed or posixpath.basename(p).lower() in asked or OUTPUT_DIR.search(posixpath.dirname(p))
  ]


async def registers(work: Workspace) -> dict[str, list[citations.Row]]:
  """Finds the registers of requirements among the deliverables."""
  found, seen = {}, set()
  for path in deliverables(work, await work.changed())[:60]:
    if not path.lower().endswith((".csv", ".tsv", ".xlsx", ".zip")):
      continue
    try:
      tables = await asyncio.to_thread(citations.registers, path, await work.fetch(path))
    except documents.DocumentError:
      continue  # the gate reports a file that does not open
    for name, rows in tables.items():
      mark = tuple(row["all"] for row in rows)  # the same register is often there twice, once in an archive
      if mark not in seen:
        seen.add(mark)
        found[name] = rows
  return found


async def doubtful(work: Workspace) -> list[str]:
  """Compares the registers with the documents they cite."""
  said = []
  if found := await registers(work):
    library = await work.library()
    for name, rows in found.items():
      # a row that was questioned before and left as it is has been answered
      new = [row for row in rows if row["all"] not in work.questioned]
      doubts, concerned = await asyncio.to_thread(citations.report, name, new, library)
      said += doubts
      work.questioned |= {row["all"] for row in concerned}
  return said


async def unfilled(work: Workspace, templates: list[str], name: str, data: bytes) -> list[str]:
  """Compares a deliverable with the project's own template for it, if there is one."""
  template = checks.template_for(name, templates)
  if not template or template == name:
    return []
  return await asyncio.to_thread(checks.gaps, template, await work.fetch(template), name, data)


async def gate(work: Workspace) -> list[str]:
  """Checks the deliverables as files, with no model involved."""
  work.forget()
  changed = await work.changed()
  claimed = [i["path"] for i in work.ledger.values() if i["type"] == "deliverable" and i.get("path", "").startswith("/")]
  asked = checks.named_files(work.session.instruction)
  named = [n for n in asked if n.startswith("/")]
  problems = [
      f"{path} is named in the assignment or your ledger but does not exist"
      for path in await work.missing(list(dict.fromkeys(claimed + named)))
  ]
  if not changed and not problems:
    problems.append("no project file was created or changed")
  templates = [p for p in work.files if checks.is_template(p)]
  known = {posixpath.basename(p).lower() for p in [*work.files, *changed]}
  for path in deliverables(work, changed)[:60]:
    try:
      data = await work.fetch(path)
      problems += await asyncio.to_thread(checks.problems, path, data)
      for name, content in [(path, data), *((f"{path}/{n}", d) for n, d in checks.unpack(path, data))]:
        known.add(posixpath.basename(name).lower())
        problems += await attempt(work.session, "template check", unfilled(work, templates, name, content), [])
    except taskbridge.Cancelled:
      raise
    except Exception as exc:  # pylint: disable=broad-exception-caught
      # one file must not keep the others from being checked
      problems.append(f"{path} could not be checked ({type(exc).__name__}: {str(exc)[:200]}); make sure that it opens")
  problems += await attempt(work.session, "register check", doubtful(work), [])
  absent = [n for n in asked if not n.startswith("/") and posixpath.basename(n).lower() not in known]
  if absent and work.files:
    problems.append(
        "the assignment names files that are neither inputs nor among those you created (say so if one is not a"
        f" deliverable): {', '.join(absent[:20])}"
    )
  still = [f"{k}: {i['text']}" for k, i in work.ledger.items() if i["status"] == "open"]
  if still:
    problems.append("ledger items still open: " + "; ".join(still[:20]))
  return problems[:40]


# ---------------------------------------------------------------- solve


async def stand_in_summary(work: Workspace) -> str:
  """Says what is in place when the model could not write the summary itself.

  The final message is graded with the files, and the last thing the model
  happened to say halfway through is not a summary.
  """
  changed = await attempt(work.session, "listing the work", work.changed(), None)
  files = "(could not be listed)" if changed is None else describe(changed, full=60, limit=6000)
  text = f"The run ended before the final summary was written, so the work may be incomplete.\n\nFiles in place:\n{files}"
  if work.ledger:
    text += "\n\nRequirements and their state:\n" + work.ledger_text()
  if work.session.final_message:
    text += "\n\nLast note on the work: " + work.session.final_message
  return text


async def look_over(
    session: taskbridge.Session, work: Workspace, reviewer: Reviewer, briefing: str, second: str, summary: str,
    seconds: float | None, first: bool,
) -> tuple[list[dict[str, str]] | None, str]:
  """Has the work reviewed and, the first time, its register compared with the documents."""

  async def missing() -> str:
    found = await registers(work) if first and settings.SWEEP else {}
    rows = [{**row, "row": f"{row['row']} of {name}" if len(found) > 1 else row["row"]} for name in found for row in found[name]]
    return await survey.sweep(session, work, rows, seconds) if rows else ""

  results = await asyncio.gather(
      attempt(session, "review", reviewer.check(briefing, second, summary, seconds), None),
      attempt(session, "register", missing(), ""),
      return_exceptions=True,  # so that neither is left running when the run is cancelled
  )
  for result in results:
    if isinstance(result, BaseException):
      raise result
  await agent.trace(session, "register", results[1])
  return results[0], results[1]


async def solve(session: taskbridge.Session) -> str:
  """Runs one task and returns the final message."""
  limit_requests(session)
  work = Workspace(session)
  await session.log(f"harness: {settings.summary()}, effort {base_agent.EFFORT}")
  await work.open()
  notes = second = summary = ""
  if settings.SURVEY:
    notes = await attempt(session, "survey", survey.survey(session, work), "")
    await agent.trace(session, "survey", notes)
    if session.mcp_servers:
      await work.open()  # shared files a reader saved to the workspace
  briefing = prompts.BRIEFING.format(instruction=session.instruction, index=work.index())
  if notes:
    briefing += prompts.NOTES.format(notes=notes)
  if settings.SECOND_OPINION and settings.REVIEW_ROUNDS:
    second = await attempt(session, "second opinion", second_opinion(session, work, briefing), "")

  left = session.time_left()
  keep = min(REVIEW_MAX_SEC, left * REVIEW_TIME) if left is not None and settings.REVIEW_ROUNDS else 0.0
  engineer = Engineer(session, work)
  engineer.set_margin(keep)
  try:
    await engineer.open(
        prompts.ENGINEER,
        briefing,
        reading=prompts.READING_NOTES if notes else prompts.READING_ALONE,
        ledger=prompts.LEDGER_ON if settings.LEDGER else prompts.LEDGER_OFF,
    )
    summary = await engineer.deliver(keep=keep)
    engineer.ceiling = settings.TOKEN_BUDGET
    reviewer, unclear = Reviewer(session, work), False
    for n in range(settings.REVIEW_ROUNDS):
      left = session.time_left()
      # leave as long for the fixes as the review itself may take
      seconds = None if left is None else min(REVIEW_MAX_SEC, (left - base_agent.FINISH_MARGIN_SEC) / 2)
      if (seconds is not None and seconds < MIN_REVIEW_SEC) or work.spent() > reviewer.ceiling:
        await session.log(f"review {n + 1} skipped: {left} s left, {work.spent()} tokens used")
        break
      await agent.trace(session, f"summary before review {n + 1}", summary)
      findings, missing = await look_over(session, work, reviewer, briefing, second, summary, seconds, first=not n)
      messages = [prompts.FINDINGS.format(findings=findings_text(findings))] if findings else []
      messages += [prompts.SWEPT.format(notes=missing)] if missing else []
      if messages:
        summary = await engineer.deliver("\n\n".join([*messages, prompts.FIX])) or summary
      if findings is None:  # no verdict is not a pass, so someone else looks, once
        if unclear:
          break
        unclear, reviewer = True, Reviewer(session, work)
      elif not missing and not any(f["severity"] in ("blocking", "major") for f in findings):
        break
  except Exception as exc:  # pylint: disable=broad-exception-caught
    # work already in the container is graded, so keep the summary that goes
    # with it; a run that never got an answer fails and can be run again
    if isinstance(exc, taskbridge.Cancelled) or not engineer.turns:
      raise
    await session.log(f"stopped early: {type(exc).__name__}: {str(exc)[:500]}")
  usage = {role: dict(count) for role, count in work.tokens.items()}
  await session.log("usage-by-role " + json.dumps(usage))
  return summary or await stand_in_summary(work)
