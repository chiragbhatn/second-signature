"""The engineer, gate and reviewer loop, driven by a scripted model."""
import asyncio
import json
import os
import pathlib
import subprocess
import sys

import httpx
import openai
from PIL import Image
import pytest

import agent
import base_agent
from conftest import one, reply
import harness as h
import prompts
import settings
import taskbridge

run = asyncio.run


def test_full_run_gate_review_fix_and_restore(box, script):
  folder, make = box
  queue, seen = script
  session = make()
  memo = session.workdir + "/output/memo.md"
  write = lambda text: ("write_file", {"path": memo, "content": text})
  queue["engineer"] += [
      reply("", ("ledger", {"items": [{"id": "D1", "type": "deliverable", "text": "Memo", "path": memo}]}), write("Shear TBD")),
      reply("first summary"),
      reply("", write("Shear 400 plf"), ("ledger", {"items": [{"id": "D1", "status": "done", "evidence": "read back"}]})),
      reply("second summary"),
      reply("", write("Shear 412 plf")),
      reply("third summary"),
  ]
  finding = {"verdict": "fix", "findings": [{"severity": "major", "where": "memo", "problem": "shear is 412", "evidence": "S-201"}]}
  queue["reviewer"] += [
      reply("", ("bash", {"command": "echo hacked > output/memo.md"}), ("write_file", {"path": memo, "content": "x"})),
      reply(json.dumps(finding)),
      reply('{"verdict": "pass", "findings": []}'),
  ]
  assert run(h.solve(session)) == "third summary"
  assert (folder / "output" / "memo.md").read_text() == "Shear 412 plf"
  assert session.final_message == "third summary"
  sent = [m["content"] for role, _, messages, _ in seen if role == "engineer" for m in messages if m["role"] == "user"]
  assert any("placeholder text: TBD" in s and "still open" in s for s in sent)
  assert any("shear is 412" in s and "evidence: S-201" in s for s in sent)
  reviewer_tools = next(tools for role, _, _, tools in seen if role == "reviewer")
  assert not {"write_file", "edit_file", "ledger"} & set(reviewer_tools) and "view" in reviewer_tools
  denied = [m for role, _, ms, _ in seen if role == "reviewer" for m in ms if m["role"] == "tool"]
  assert any("no tool named write_file" in m["content"] for m in denied)
  assert any("restored files" in line for line in session.logs)
  totals = json.loads(next(l for l in session.logs if l.startswith("usage-by-role")).split(" ", 1)[1])
  assert totals["engineer"] == {"calls": 6, "input": 600, "cached": 360, "output": 60}
  assert totals["reviewer"]["calls"] == 3
  assert not queue["engineer"] and not queue["reviewer"]


def test_an_answered_gate_problem_does_not_loop(box, script, monkeypatch):
  monkeypatch.setattr(settings, "REVIEW_ROUNDS", 0)
  _, make = box
  queue, _ = script
  queue["engineer"] += [reply("only a reply was asked for"), reply("no file is needed, because ...")]
  assert run(h.solve(make())) == "no file is needed, because ..."


def test_review_failure_keeps_the_work_and_no_start_is_an_error(box, script):
  _, make = box
  queue, _ = script
  broken = openai.APIConnectionError(request=None)
  queue["engineer"] += [reply("", ("bash", {"command": "mkdir -p output; echo ok > output/a.md"})), reply("done")]
  queue["reviewer"] += [broken]
  session = make()
  assert run(h.solve(session)) == "done"
  assert session.final_message == "done"
  queue["engineer"] += [broken]
  with pytest.raises(openai.APIConnectionError):
    run(h.solve(make()))


def test_a_model_lost_halfway_still_leaves_an_honest_summary(box, script):
  _, make = box
  queue, _ = script
  session = make()
  path = session.workdir + "/output/a.md"
  queue["engineer"] += [
      reply("Next I will check the wind load.", ("write_file", {"path": path, "content": "ok"}),
            ("ledger", {"items": [{"id": "D1", "type": "deliverable", "text": "Memo", "path": path, "status": "open"}]})),
      openai.APIConnectionError(request=None),
  ]
  summary = run(h.solve(session))
  assert summary.startswith("The run ended before the final summary was written")
  assert path in summary and "[open] D1 (deliverable) Memo" in summary and "wind load" in summary


def test_trouble_with_its_own_files_never_ends_the_work(box, script):
  _, make = box
  queue, seen = script
  session = make()
  real = session.exec

  async def flaky(command, timeout_sec=120):
    if ".harness-" in command and "touch" not in command:
      raise taskbridge.TaskError("could not run: no space left on device")
    return await real(command, timeout_sec)

  session.exec = flaky
  queue["engineer"] += [reply("", ("bash", {"command": "mkdir -p output; echo ok > output/a.md"})), reply("all done")]
  queue["reviewer"] += [reply('{"verdict": "pass", "findings": []}')]
  assert run(h.solve(session)) == "all done"
  assert [role for role, *_ in seen] == ["engineer", "engineer", "reviewer"]
  for step in ("gate", "listing the changes"):
    assert any(line.startswith(f"{step} failed, going on without it") for line in session.logs)


def test_a_fault_in_the_harness_keeps_the_summary_but_cancel_passes_through(box, script, monkeypatch):
  _, make = box
  queue, _ = script
  for error in (KeyError("bug"), taskbridge.Cancelled()):
    queue["engineer"] += [reply("the summary")]

    async def fails(self, *args, _error=error):
      raise _error

    monkeypatch.setattr(h.Reviewer, "check", fails)
    monkeypatch.setattr(settings, "GATE_ROUNDS", 0)
    if isinstance(error, taskbridge.Cancelled):
      with pytest.raises(taskbridge.Cancelled):
        run(h.solve(make()))
    else:
      assert run(h.solve(make())) == "the summary"


def test_time_limit_asks_for_a_summary_and_skips_review(box, script):
  _, make = box
  queue, seen = script
  session = make(seconds=3600.0)
  first = reply("", ("bash", {"command": "echo hi"}))

  async def slow(self, *a, _real=agent.Agent.run_calls, **k):
    await _real(self, *a, **k)
    session.seconds = 100.0

  real, agent.Agent.run_calls = agent.Agent.run_calls, slow
  try:
    queue["engineer"] += [first, reply("partial summary")]
    assert run(h.solve(session)) == "partial summary"
  finally:
    agent.Agent.run_calls = real
  assert seen[-1][1] == "none"
  assert any("skipped" in line for line in session.logs)


def test_images_reach_the_model_and_are_bounded(box, monkeypatch):
  folder, make = box
  Image.new("RGB", (3000, 2000), "white").save(folder / "plan.png")
  a = one(make)
  a.messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
  calls = reply("", ("view", {"path": "plan.png"}), ("view", {"path": "plan.png", "region": [0, 0, 0.5, 0.5]}))
  args = [base_agent.parse_arguments(c) for c in calls.calls.values()]
  a.messages.append(calls.message())
  run(a.run_calls(calls, args))
  assert [m["role"] for m in a.messages[-3:]] == ["tool", "tool", "user"]
  assert sum(b["type"] == "image_url" for b in a.messages[-1]["content"]) == 2
  assert a.estimate_prompt_tokens() < 5000  # base64 is not counted as text
  marked = base_agent.marked(a.messages)
  assert marked[-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
  assert "cache_control" not in marked[-1] and "cache_control" not in a.messages[-1]["content"][-1]
  monkeypatch.setattr(agent, "MAX_IMAGES", 3)
  for _ in range(2):
    a.images = [("n", b"jpeg")]
    a.show_images()
  assert len(a._image_blocks()) == 2 and agent.IMAGE_GONE in json.dumps(a.messages)


def test_endpoint_that_refuses_images_loses_view_only(box):
  _, make = box
  a = one(make)
  a.messages = [{"role": "user", "content": "u"}]
  a.images = [("n", b"jpeg")]
  a.show_images()
  assert run(a.remedy("400: this model does not support image input"))
  assert not a._image_blocks() and not a.vision
  assert "view" not in [t["function"]["name"] for t in a.tools]


def test_compaction_keeps_the_ledger(box, monkeypatch):
  _, make = box
  a = one(make)
  a.work.ledger["R7"] = {"type": "constraint", "text": "Max drift L/400", "status": "open"}
  a.messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "task"}]
  for n in range(12):
    a.messages.append({"role": "assistant", "content": f"step {n} " + "x" * 4000})
    a.messages.append({"role": "user", "content": "go on"})

  async def stream(self, messages, choice, reserve, head=None):
    return reply("notes on the work")

  monkeypatch.setattr(base_agent.Agent, "stream", stream)
  a.context_window = 6000
  assert run(a.compact(force=True))
  assert "notes on the work" in a.messages[2]["content"]
  assert "R7 (constraint) Max drift L/400" in a.messages[2]["content"]


def test_slow_application_server_is_waited_for(box, monkeypatch):
  _, make = box
  tries = []

  async def start(self):
    tries.append(1)
    if len(tries) < 3:
      raise taskbridge.TaskError("connection refused")

  monkeypatch.setattr(agent.PatientMCPServer.__mro__[1], "start", start)
  monkeypatch.setattr(agent.PatientMCPServer, "WAITS", (0, 0, 0))
  server = agent.PatientMCPServer(make(), {"name": "apps", "url": "http://127.0.0.1:8000/mcp/"})
  run(server.start())
  assert len(tries) == 3


def test_a_reviewer_that_breaks_off_leaves_no_changes(box, script):
  folder, make = box
  queue, _ = script
  queue["engineer"] += [reply("", ("bash", {"command": "mkdir -p output; echo mine > output/a.md"})), reply("done")]
  queue["reviewer"] += [reply("", ("bash", {"command": "echo hacked > output/a.md"})), openai.APIConnectionError(request=None)]
  session = make()
  assert run(h.solve(session)) == "done"
  assert (folder / "output" / "a.md").read_text().strip() == "mine"


def test_a_gate_that_breaks_does_not_skip_the_review(box, script, monkeypatch):
  _, make = box
  queue, seen = script

  async def breaks(work):
    raise RuntimeError("bug")

  monkeypatch.setattr(h, "gate", breaks)
  queue["engineer"] += [reply("", ("bash", {"command": "mkdir -p output; echo ok > output/a.md"})), reply("done")]
  queue["reviewer"] += [reply('{"verdict": "pass", "findings": []}')]
  assert run(h.solve(make())) == "done"
  assert [role for role, *_ in seen][-1] == "reviewer"


def test_a_tool_that_breaks_is_reported_to_the_model(box, monkeypatch):
  _, make = box
  worker = one(make)

  async def fails(error, **args):
    raise error

  for error in (OSError("disk"), AssertionError("bug"), RecursionError("deep")):
    monkeypatch.setattr(worker, "read_document", lambda _error=error, **args: fails(_error))
    assert run(worker.run_tool("read_document", {"path": "a"})) == f"error: {type(error).__name__}: {error}"
  monkeypatch.setattr(worker, "read_document", lambda **args: fails(taskbridge.Cancelled()))
  with pytest.raises(taskbridge.Cancelled):
    run(worker.run_tool("read_document", {"path": "a"}))


def test_a_reply_lost_in_thought_is_followed_by_less_of_it(box, script):
  """One that reaches its limit without a word or a call would only do so again."""
  _, make = box
  queue, seen = script
  me = one(make)
  me.effort, me.messages, levels = {"reasoning_effort": "high"}, [{"role": "user", "content": "go"}], []

  def then(answer):
    return lambda _: levels.append(me.effort["reasoning_effort"]) or answer

  queue["engineer"] += [then(reply(finish="length")), then(reply(finish="length")), then(reply("done"))]
  assert run(me.answer()) == "done"
  assert levels == ["high", "medium", "low"]
  assert "one small step" in seen[1][2][-1]["content"]


def test_a_budget_in_money_is_counted_and_shown(box, script, monkeypatch):
  """Each scripted call costs 96: 100 in, 60 of them cached, 10 out."""
  _, make = box
  queue, seen = script
  monkeypatch.setattr(settings, "COST_BUDGET", 470)
  me = one(make)
  me.messages = [{"role": "user", "content": "go"}]
  queue["engineer"] += [reply("", ("bash", {"command": "echo hi"})) for _ in range(5)] + [reply("that is all")]
  assert run(me.answer()) == "that is all"
  assert [call[1] for call in seen] == ["auto"] * 5 + ["none"]
  assert "budget" not in seen[2][2][-1]["content"] and "[39% of this step's token budget left]" in seen[3][2][-1]["content"]


def test_files_still_missing_at_the_end_of_a_budget_come_before_the_review(box, script, monkeypatch):
  folder, make = box
  queue, seen = script
  monkeypatch.setattr(settings, "COST_BUDGET", 290)
  look, write = {"command": "echo hi"}, {"command": "mkdir -p output; echo ok > output/a.md"}
  queue["engineer"] += [reply("", ("bash", look)), reply("", ("bash", look)), reply("nothing yet")]
  queue["engineer"] += [reply("", ("bash", write)), reply("written")]
  session = make(instruction="Write output/a.md.")
  assert run(h.solve(session)) == "written"
  assert (folder / "output" / "a.md").exists()
  assert prompts.NOTHING_YET in [m["content"] for m in seen[1][2]]  # asked for early, by the budget
  assert any("review 1 skipped" in line for line in session.logs) and {call[0] for call in seen} == {"engineer"}


def test_a_step_that_has_written_nothing_goes_on_instead_of_being_stopped(box, script, monkeypatch):
  """A model that was told to stop refuses to go on, so it is not told to."""
  folder, make = box
  queue, seen = script
  monkeypatch.setattr(settings, "COST_BUDGET", 440)  # 286 for this step, so the third call ends it
  look, write = {"command": "echo hi"}, {"command": "mkdir -p output; echo ok > output/memo.md"}
  queue["engineer"] += [reply("", ("bash", look)) for _ in range(3)] + [reply("", ("bash", write)), reply("written")]
  assert run(h.solve(make(instruction="Prepare the memo for signature."))) == "written"  # it names no file
  assert (folder / "output" / "memo.md").exists() and [call[1] for call in seen[:4]] == ["auto"] * 4
  told = [m["content"] for m in seen[3][2] if m["role"] == "user"]
  assert told[-1] == prompts.NOTHING_YET and not any("Stop working now" in text for text in told)


def test_a_gate_that_asks_for_more_work_says_that_there_is_budget(box, script, monkeypatch):
  _, make = box
  queue, seen = script
  monkeypatch.setattr(settings, "COST_BUDGET", 440)
  write = {"command": "mkdir -p output; echo TBD > output/memo.md"}
  queue["engineer"] += [reply("", ("bash", write)) for _ in range(3)] + [reply("out of budget"), reply("done")]
  run(h.solve(make(instruction="Prepare the memo for signature.")))
  asked = [m["content"] for m in seen[4][2] if m["role"] == "user"]
  assert "Stop working now" in asked[-2] and asked[-1].startswith(prompts.BUDGET_AGAIN) and "TBD" in asked[-1]


WRITE = ("bash", {"command": "mkdir -p output; echo ready > output/memo.md"})


@pytest.mark.parametrize("text", [
    '{"analysis": "The memo is missing.", "commands": [{"keystrokes": "ls\\n"}]}',
    "read_file(path='/app/files/plan.pdf'), bash(command='ls')]<|tool_call_end|>",
    "I will look first. bash(command='ls -la')",
])
def test_a_call_that_was_only_described_is_asked_for(box, script, text):
  _, make = box
  queue, seen = script
  queue["engineer"] += [reply(text), reply("", WRITE), reply("The memo is ready.")]
  assert run(h.solve(make(instruction="Prepare the memo."))).startswith("The memo is ready.")
  assert [s[1] for s in seen][:3] == ["auto", "required", "auto"] and seen[1][2][-1]["content"] == prompts.NOTHING_RAN


def test_a_service_that_cannot_demand_a_call_is_asked_without(box, script):
  _, make = box
  queue, seen = script
  refused = openai.BadRequestError("tool_choice: not supported", body=None,
                                   response=httpx.Response(400, request=httpx.Request("POST", "http://model")))
  queue["engineer"] += [reply('{"command": "ls"}'), refused, reply("", WRITE), reply("The memo is ready.")]
  assert run(h.solve(make(instruction="Prepare the memo."))).startswith("The memo is ready.")
  assert [s[1] for s in seen][:4] == ["auto", "required", "auto", "auto"]


@pytest.mark.parametrize("finish", ["stop", "length"])
def test_a_model_that_only_ever_describes_is_not_asked_forever(box, script, finish):
  _, make = box
  queue, seen = script
  me = one(make)
  me.messages = [{"role": "user", "content": "task"}]
  queue["engineer"] += [reply('{"command": "ls"}', finish=finish) for _ in range(9)]
  assert run(me.answer()) == '{"command": "ls"}' and [s[1] for s in seen] == ["auto"] + 3 * ["required"]


def test_described_calls_without_end_are_not_continued(box, script):
  """A small model filled reply after reply with them, for as long as it was told to continue."""
  _, make = box
  queue, seen = script
  endless = '{"command": "ls", "timeout_sec": 5}\n' * 200
  queue["engineer"] += [reply(endless, finish="length"), reply("", WRITE), reply("The memo is ready.")]
  assert run(h.solve(make(instruction="Prepare the memo."))).startswith("The memo is ready.")
  assert [s[1] for s in seen][:3] == ["auto", "required", "auto"]
  written, told = seen[1][2][-2:]
  assert told["content"] == prompts.NOTHING_RAN
  assert written["role"] == "assistant" and len(written["content"]) < 400  # not an example to follow


def test_a_long_answer_is_continued_but_not_without_end(box, script):
  _, make = box
  queue, seen = script
  me = one(make)
  me.messages = [{"role": "user", "content": "task"}]
  queue["engineer"] += [reply("part one, ", finish="length"), reply("part two.")]
  assert run(me.answer()) == "part one, part two." and "Continue where it stopped" in seen[1][2][-1]["content"]
  queue["engineer"] += [reply("more ", finish="length") for _ in range(9)]
  assert run(me.answer()) == "more more more more" and [s[1] for s in seen] == 6 * ["auto"]


@pytest.mark.parametrize("text", [
    "The package is in output/submission.zip. I checked it with bash and opened every file.",
    "Decision: 30 psf governs (S-101, clause 1604.3). See `arguments` in section 2 and the commands in run.sh.",
    '```json\n{"decision": "reject", "clause": "5.4", "margin": 0.2}\n```',
])
def test_a_plain_closing_message_ends_the_step(box, script, text):
  _, make = box
  queue, seen = script
  me = one(make)
  me.messages = [{"role": "user", "content": "task"}]
  queue["engineer"] += [reply(text)]
  assert run(me.answer()) == text and len(seen) == 1


def answer_stream(monkeypatch, answer):
  """Has the call that shortens a conversation answered, and returns what it was sent."""
  sent = []

  async def stream(self, messages, choice, reserve, head=None):
    sent.append((choice, messages[-1]["content"], len(messages)))
    if isinstance(answer, Exception):
      raise answer
    return answer

  monkeypatch.setattr(base_agent.Agent, "stream", stream)
  return sent


def long_conversation(me, results):
  me.messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "task"}]
  for n in range(results):
    call = {"id": f"c{n}", "type": "function", "function": {"name": "bash", "arguments": "{}"}}
    me.messages.append({"role": "assistant", "content": "", "tool_calls": [call]})
    me.messages.append({"role": "tool", "tool_call_id": f"c{n}", "content": f"text {n} " + "x" * 8000})
  return [m for m in me.messages if m["role"] == "tool"]


def test_the_models_own_notes_replace_what_it_has_read(box, monkeypatch):
  _, make = box
  sent = answer_stream(monkeypatch, reply("R1: 30 psf, S-101"))
  monkeypatch.setattr(base_agent, "COMPACT_AT_TOKENS", 10_000)
  me = one(make)
  results = long_conversation(me, 6)
  assert run(me.compact())
  assert sent == [("none", prompts.TAKE_NOTES, 15)]
  assert all(len(m["content"]) < 400 for m in results[:-1]) and len(results[-1]["content"]) > 8000  # not read yet
  assert "R1: 30 psf, S-101" in me.messages[-1]["content"] and prompts.TAKE_NOTES not in str(me.messages)
  assert me.prompt_tokens < 5000


@pytest.mark.parametrize("answer", [reply(finish="length"), base_agent.StreamCut("lost")])
def test_without_notes_the_official_routine_shortens(box, monkeypatch, answer):
  _, make = box
  sent = answer_stream(monkeypatch, answer)
  monkeypatch.setattr(base_agent, "COMPACT_AT_TOKENS", 10_000)
  me = one(make)
  results = long_conversation(me, 16)
  assert run(me.compact()) and len(sent) == 1
  assert [len(m["content"]) < 600 for m in results] == [True] * 4 + [False] * 12
  assert me.messages[-1] is results[-1]


def test_prompt_parts_shrink_with_a_lower_limit():
  """Notes and index stay in every prompt, so they must leave room to work."""
  code = (
      "import survey, workspace, base_agent, settings;"
      " print(survey.NOTES_CHARS, workspace.INDEX_CHARS, base_agent.KEEP_RECENT_RESULTS, base_agent.COMPACT_AT_TOKENS)"
  )
  folder = pathlib.Path(__file__).resolve().parent.parent
  for limit, expected in ((None, "150000 36000 12 150000"), ("60000", "60000 14400 5 60000"), ("400000", "150000 36000 12 400000")):
    env = {k: v for k, v in os.environ.items() if k != "COMPACT_AT_TOKENS"} | ({"COMPACT_AT_TOKENS": limit} if limit else {})
    done = subprocess.run([sys.executable, "-c", code], cwd=folder, env=env, capture_output=True, text=True)
    assert done.stdout.strip() == expected, done.stderr[-500:]
