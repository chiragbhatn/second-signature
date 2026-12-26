"""The hand-in checks, and reading the reviewer's verdict."""
import asyncio
import zlib

import checks
import harness as h

run = asyncio.run


def test_gate_reports_missing_broken_and_open_items(box):
  folder, make = box
  session = make()
  session.instruction = f"Write {session.workdir}/output/calc.json and /etc/hosts.d/none.cfg style output."
  session.workdir_named = session.workdir + "/output/calc.json"
  work = h.Workspace(session)
  run(work.open())
  assert any("no project file was created" in p or "does not exist" in p for p in run(h.gate(work)))
  (folder / "output").mkdir()
  (folder / "output" / "calc.json").write_text('{"v": 1,}')
  (folder / "output" / "memo.md").write_text("Result TBD")
  work.ledger["R1"] = {"type": "requirement", "text": "State units", "status": "open"}
  problems = " | ".join(run(h.gate(work)))
  assert "calc.json does not parse" in problems
  assert "placeholder text: TBD" in problems
  assert "R1: State units" in problems
  (folder / "output" / "calc.json").write_text('{"v": 1}')
  (folder / "output" / "memo.md").write_text("Result 412 plf")
  work.ledger["R1"]["status"] = "done"
  session.instruction = "Write the calculation."
  assert run(h.gate(work)) == []


def test_verdicts():
  fenced = 'Checked.\n```json\n{"verdict": "fix", "findings": [{"severity": "Blocking", "where": "memo", "problem": "wrong load"}]}\n```'
  assert h.parse_verdict(fenced) == [{"severity": "blocking", "where": "memo", "problem": "wrong load"}]
  assert h.parse_verdict('{"verdict": "pass", "findings": []}') == []
  assert h.parse_verdict("PASS.") == [] and h.parse_verdict("Passed") == []
  assert h.parse_verdict('uses {braces} first {"verdict":"pass","findings":[]}') == []
  assert h.parse_verdict("") is None and h.parse_verdict("Let me check the loads next.") is None
  text = h.findings_text([{"severity": "minor", "problem": "b"}, {"severity": "blocking", "problem": "a", "fix": "c"}])
  assert text.index("blocking") < text.index("minor") and "fix: c" in text


def test_gate_compares_deliverables_with_templates_and_names(box):
  folder, make = box
  (folder / "forms").mkdir()
  (folder / "forms" / "load_schedule_template.csv").write_text("mark,span,load\n")
  (folder / "basis.txt").write_text("x")
  work = h.Workspace(make(instruction="Deliver load_schedule.csv and calc_note.md, based on basis.txt."))
  run(work.open())
  (folder / "output").mkdir()
  (folder / "output" / "load_schedule.csv").write_text("mark,span\nB1,20\n")
  problems = " | ".join(run(h.gate(work)))
  assert "these columns of load_schedule_template.csv are missing: load" in problems
  assert "calc_note.md" in problems and "basis.txt" not in problems


def test_a_check_that_breaks_costs_only_its_own_findings(box, monkeypatch):
  folder, make = box
  (folder / "loads.csv").write_text("case,kip\nD,12\n")
  work = h.Workspace(make(instruction="Do the calculation."))
  run(work.open())
  (folder / "output").mkdir()
  (folder / "output" / "a.md").write_text("Shear TBD")
  (folder / "output" / "b.csv").write_text("id,source\n1,x\n")
  work.ledger["R1"] = {"type": "requirement", "text": "State units", "status": "open"}
  real = checks.problems

  def breaks(path, data, depth=0):
    if path.endswith("b.csv"):
      raise zlib.error("invalid block type")
    return real(path, data, depth)

  async def no_registers(work):
    raise RuntimeError("bug")

  monkeypatch.setattr(checks, "problems", breaks)
  monkeypatch.setattr(h, "registers", no_registers)
  problems = " | ".join(run(h.gate(work)))
  assert "placeholder text: TBD" in problems and "R1: State units" in problems
  assert "b.csv could not be checked (error: invalid block type)" in problems


def test_a_template_that_cannot_be_read_is_not_held_against_the_work(box):
  folder, make = box
  (folder / "load_schedule_template.csv").write_text("mark,span\n")
  work = h.Workspace(make(instruction="Deliver load_schedule.csv."))
  run(work.open())
  (folder / "load_schedule_template.csv").unlink()
  (folder / "load_schedule.csv").write_text("mark,span\nB1,20\n")
  assert run(h.gate(work)) == []
