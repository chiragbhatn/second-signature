"""The readers, the second engineer, and what helpers may and may not do."""
import asyncio
import json

import openai

import agent
import base_agent
from conftest import one, reply
import harness as h
import settings

run = asyncio.run


def test_limits_end_a_step_with_its_closing_words(box, script):
  _, make = box
  queue, seen = script
  look = ("bash", {"command": "echo hi"})
  a = one(make, "reader")
  a.messages, a.closing, a.ceiling = [{"role": "user", "content": "u"}], "Reply with your notes.", 100
  queue["reader"] += [reply("", look), reply("notes so far")]
  assert run(a.answer()) == "notes so far"  # the first call used 110 tokens
  assert seen[-1][1] == "none" and "token budget" in seen[-1][2][-1]["content"] and "your notes" in seen[-1][2][-1]["content"]
  b = one(make, "reader")
  b.messages, b.max_turns = [{"role": "user", "content": "u"}], 2
  queue["reader"] += [reply("", look), reply("", look), reply("the end")]
  assert run(b.answer()) == "the end" and b.turns == 2


def test_a_helper_has_its_own_last_words_and_time(box):
  _, make = box
  session = make(seconds=1000.0)
  session.final_message = "the engineer's summary"
  helper = agent.Aside(session, 60)
  helper.final_message = "notes"
  assert session.final_message == "the engineer's summary"
  assert helper.time_left() <= 60 and helper.workdir == session.workdir
  session.seconds = 5.0
  assert helper.time_left() == 5.0


def test_changing_calls_are_told_from_looking_ones():
  changing = [
      ("mail", {"action": "send"}), ("mail", {"request": {"action": "reply_all"}}), ("create_work_package", {}),
      ("execute_sql", {"query": "update t set a = 1"}), ("delete_share", {}), ("code_exec", {}),
      ("calendar", {"action": "batch_create"}), ("assign_work_package", {}), ("export_csv", {}),
  ]
  looking = [
      ("mail", {"action": "list"}), ("list_shares", {}), ("execute_sql", {"query": " (SELECT * from t)"}),
      ("save_file_to_workspace", {"path": "x"}), ("get_work_package", {}), ("sheets", {"action": "read_tab"}),
      ("cad_get_sketch_info", {}), ("whoami", {}), ("calendar", {"action": "check_availability"}), ("download_file", {}),
  ]
  assert [c for c in changing if not agent.changes_something(*c)] == []
  assert [c for c in looking if agent.changes_something(*c)] == []


def test_helpers_cannot_change_anything_in_an_application(box):
  _, make = box
  called = []

  class Server:
    async def call(self, name, args):
      called.append((name, args))
      return "the mail"

  for look_only in (True, False):
    a = one(make, "reviewer", look_only=look_only)
    a.mcp = {"apps__mail": (Server(), {"name": "mail"})}
    a.tools += base_agent.MCP_TOOLS
    sent = run(a.run_tool("apps__mail", {"action": "send", "body": "x"}))
    nested = run(a.run_tool("mcp_call", {"tool": "apps__mail", "arguments": json.dumps({"action": "delete"})}))
    assert run(a.run_tool("mcp_call", {"tool": "apps__mail", "arguments": {"action": "read"}})) == "the mail"
    if look_only:
      assert "not change anything" in sent and "not change anything" in nested and len(called) == 1
    else:
      assert sent == nested == "the mail" and len(called) == 4


def test_readers_and_a_second_engineer_go_first(box, script, monkeypatch):
  folder, make = box
  queue, seen = script
  monkeypatch.setattr(settings, "SURVEY", True)
  monkeypatch.setattr(settings, "SECOND_OPINION", True)
  for name in ("a_spec.txt", "b_letter.txt", "c_log.txt"):
    (folder / name).write_text(f"{name} says so. " * 1500)
  (folder / "huge.txt").write_text("data " * 30_000)
  (folder / "model.bin").write_bytes(bytes(range(256)) * 9)

  def notes(messages):
    mine = messages[-1]["content"].split("## Your documents")[1]
    if "c_log.txt" in mine:
      raise openai.APIConnectionError(request=None)
    return reply("NOTES " + ("a_spec.txt: max 40 kip" if "a_spec.txt" in mine else "nothing of interest"))

  queue["reader"] += [notes] * 3
  queue["second engineer"] += [reply("SECOND OPINION: 39 kip")]
  queue["engineer"] += [reply("", ("bash", {"command": "mkdir -p output; echo ok > output/a.md"})), reply("done")]
  queue["reviewer"] += [reply('{"verdict": "pass", "findings": []}')]
  session = make(instruction="Check the beam.")
  assert run(h.solve(session)) == "done"
  roles = [role for role, *_ in seen]
  assert roles == ["reader"] * 3 + ["second engineer", "engineer", "engineer", "reviewer"]
  tools = {role: set(names) for role, _, _, names in seen}
  assert tools["reader"] == {"read_document", "view"}
  assert "bash" in tools["second engineer"] and not {"write_file", "edit_file", "ledger"} & tools["second engineer"]
  start = next(messages for role, _, messages, _ in seen if role == "engineer")
  assert "max 40 kip" in start[1]["content"] and "SECOND OPINION" not in json.dumps(start)
  for why in ("huge.txt (150000 characters long)", "model.bin (a binary file", "c_log.txt (the notes do not cover it)",
              "b_letter.txt (the notes do not cover it)"):
    assert why in start[1]["content"]
  asked = seen[-1][2][1]["content"]
  assert "39 kip" in asked and "max 40 kip" in asked and "output/a.md" in asked
  assert any("a reader failed: APIConnectionError" in line for line in session.logs)


def test_a_small_project_needs_no_readers(box, script, monkeypatch):
  folder, make = box
  queue, seen = script
  monkeypatch.setattr(settings, "SURVEY", True)
  monkeypatch.setattr(settings, "REVIEW_ROUNDS", 0)
  monkeypatch.setattr(settings, "GATE_ROUNDS", 0)
  (folder / "note.txt").write_text("short")
  queue["engineer"] += [reply("done")]
  assert run(h.solve(make())) == "done"
  assert "open every project file" in seen[0][2][0]["content"]


def test_minor_findings_are_fixed_without_another_review(box, script):
  _, make = box
  queue, _ = script
  queue["engineer"] += [reply("", ("bash", {"command": "mkdir -p output; echo ok > output/a.md"})), reply("one"), reply("two")]
  queue["reviewer"] += [reply(json.dumps({"verdict": "pass", "findings": [{"severity": "minor", "problem": "typo in title"}]}))]
  assert run(h.solve(make())) == "two"
  assert not queue["engineer"] and not queue["reviewer"]


PASS = '{"verdict": "pass", "findings": []}'
WORK = ("bash", {"command": "mkdir -p output; echo ok > output/a.md"})


def test_a_review_without_a_verdict_is_not_a_pass(box, script):
  _, make = box
  queue, seen = script
  queue["engineer"] += [reply("", WORK), reply("one")]
  queue["reviewer"] += [reply("Checking."), reply("Still checking."), reply(PASS)]  # the last one is a new reviewer
  session = make()
  assert run(h.solve(session)) == "one" and not queue["reviewer"]
  reviews = [messages for role, _, messages, _ in seen if role == "reviewer"]
  assert "only the JSON" in reviews[1][-1]["content"] and len(reviews[2]) == 2
  assert any("no verdict" in line for line in session.logs)
  queue["engineer"] += [reply("", WORK), reply("two"), reply("three")]
  prose = "The wind load uses exposure B but the drawings state exposure C. " * 4
  queue["reviewer"] += [reply(prose), reply(""), reply(""), reply(""), reply(PASS)]
  assert run(h.solve(make())) == "three" and not queue["reviewer"]
  assert "exposure C" in seen[-2][2][-1]["content"]


def test_reviews_end_after_two_unclear_ones(box, script):
  _, make = box
  queue, _ = script
  queue["engineer"] += [reply("", WORK), reply("one")]
  queue["reviewer"] += [openai.APIConnectionError(request=None), openai.APIConnectionError(request=None)]
  assert run(h.solve(make())) == "one" and not queue["reviewer"]


def test_a_register_is_compared_with_the_documents(box, script, monkeypatch):
  folder, make = box
  queue, seen = script
  monkeypatch.setattr(settings, "TRACE", True)
  clauses = "\n".join(f"{n}.1 Limit {n} is {n * 11} kip. {'Keep records of it. ' * 40}" for n in range(1, 200))
  (folder / "EDS-26_long_standard.txt").write_text(clauses)  # too long to read whole
  (folder / "SOW-7_scope.txt").write_text("SOW-7 Scope of work\n" + "4.2 Spare ducts: two. " * 30)
  register = "document,clause,value\nEDS-26,50.1,550 kip\nEDS-26,51.1,561 kip\nEDS-26,52.1,572 kip\n"
  make_it = ("bash", {"command": f"mkdir -p output; printf '{register}' > output/register.csv"})
  asked = []

  def compare(messages):
    asked.append(messages[-1]["content"])
    return reply("nothing" if "SOW-7_scope" not in asked[-1] else "MISSING: SOW-7 Scope of work | 4.2 | two spare ducts | 2 | all")

  queue["engineer"] += [reply("", make_it), reply("one"), reply("two")]
  queue["reviewer"] += [reply(PASS), reply(PASS)]
  queue["register reader"] += [compare, compare]
  session = make(instruction="Deliver output/register.csv.")
  assert run(h.solve(session)) == "two" and not queue["reviewer"] and not queue["register reader"]
  extract = next(a for a in asked if "EDS-26_long_standard" in a)
  assert "row 2: EDS-26 | 50.1 | 550 kip" in extract and "Limit 53 is" in extract and "Limit 150 is" not in extract
  scope = next(a for a in asked if "SOW-7_scope" in a)
  assert "no row cites these documents" in scope
  fixes = [m for role, _, m, _ in seen if role == "engineer"][-1][-1]["content"]
  assert "two spare ducts" in fixes and "independent reviewer" not in fixes and "They can be wrong" in fixes
  assert any(line.startswith("<<register, part 1 of 1>>") for line in session.logs)


def test_the_engineer_is_reminded_when_nothing_is_delivered(box, script, monkeypatch):
  _, make = box
  queue, seen = script
  monkeypatch.setattr(h, "REMINDERS", ((2, 0.5), (3, 0.75), (5, 0.9)))
  monkeypatch.setattr(settings, "REVIEW_ROUNDS", 0)
  look = ("bash", {"command": "echo looking"})
  queue["engineer"] += [reply("", look)] * 3 + [reply("", WORK), reply("", look), reply("done")]
  assert run(h.solve(make(instruction="Write a.md."))) == "done"
  sent = [sum("in place yet" in str(m["content"]) for m in messages) for _, _, messages, _ in seen]
  assert sent == [0, 0, 1, 2, 2, 2]
