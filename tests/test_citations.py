"""Comparing a register of requirements with the documents it cites."""
import asyncio
import io
import zipfile

import openpyxl

import citations
import harness as h
import survey

run = asyncio.run
FILL = "The Contractor shall coordinate the work with all trades and keep records on site. " * 6
SPEC = f"""SECTION 26 05 33 RACEWAYS, Rev 2
{FILL}
2.1 Boxes shall be 100 mm (4 in) square.
2.3.1 Conductor fill shall not exceed 40 percent.
3.4 Bury ducts at least 1 1/2 ft deep; provide two spare ducts and 13,800 V tape.
4\u20132.7.1 Voltage drop shall not exceed 5 percent.
"""
FILES = {
    "/app/spec/26_05_33_Raceways.docx": SPEC,
    "/app/spec/EDS-26_design_standard_rev4.pdf": f"EDS-26 Electrical Design Standard Rev 4, supersedes Rev 2\n{FILL}\n5.3 Demand factor 0.80",
    "/app/spec/EDS-26_design_standard_rev2_SUPERSEDED.pdf": f"EDS-26 Electrical Design Standard Rev 2, superseded by Rev 4\n{FILL}\n5.3 Demand factor 0.65",
    "/app/survey/SR-2026-118_letter.txt": f"Survey report SR-2026-118\n{FILL}\n4. The bearing elevation is 28.00 ft.",
    "/app/drawings/E-101.png": None,
}


def rows(*cells):
  return [
      {"row": str(n), "document": d, "clause": c, "value": v, "all": f"{d} | {c} | {v}"}
      for n, (d, c, v) in enumerate(cells, 2)
  ]


def test_rows_that_match_their_source_raise_no_doubt():
  library = citations.Library(FILES)
  good = rows(
      ("SECTION 26 05 33 - RACEWAYS (Rev 2)", "2.1", "4 in"), ("Section 26 05 33 Raceways", "2.3.1", "40%"),
      ("26 05 33", "3.4", "1.5 ft"), ("26_05_33_Raceways.docx", "3.4", "2 ducts, 13800 V"),
      ("26 05 33", "Paragraph 4-2.7.1", "5"), ("EDS-26 Rev 4 (12 June 2026)", "5.3", "0.8"), ("SR-2026-118 Survey report", "para 4", "28 ft"),
      ("Sheet E-101", "Note 7", "42"),  # a picture: nothing can be said about it
      ("EDS-26 Electrical Design Standard", "scope", "as stated"),
  )
  assert citations.doubts(good, library) == {}


def test_rows_that_do_not_match_are_named():
  library = citations.Library(FILES)
  bad = rows(
      ("ACI 318-19", "9.5", "3"), ("EDS-26 Rev 2", "5.3", "0.65"), ("Section 26 05 33", "2.3.4", "40%"),
      ("Section 26 05 33", "2.3.1", "53%"), ("Section 26 05 33", "4-2.7.2", "5"),
  )
  doubts = {kind: [row["row"] for row, _ in found] for kind, found in citations.doubts(bad, library).items()}
  assert doubts == {"document": ["2"], "dead": ["3"], "clause": ["4", "6"], "value": ["5"]}
  said, concerned = citations.report("register.csv", bad, library)
  assert len(said) == 4 and len(concerned) == 5 and any("53" in line and "row 5" in line for line in said)


def test_registers_are_found_in_every_format():
  book = openpyxl.Workbook()
  book.active.title = "Notes"
  sheet = book.create_sheet("Register")
  for line in (["CONSTRAINT REGISTER"], [], ["req_id", "Document", "Clause / table", "Requirement", "Value"], *[[n, "EDS-26", "5.3", "x", n / 10] for n in range(1, 5)]):
    sheet.append(line)
  data = io.BytesIO()
  book.save(data)
  archive = io.BytesIO()
  with zipfile.ZipFile(archive, "w") as z:
    z.writestr("constraint_register.csv", "id,document,clause,requirement,value\n" + "1,EDS-26,5.3,x,0.8\n" * 3)
    z.writestr("schedule.csv", "mark,size\nA,1\nB,2\nC,3\n")
    z.writestr("register.xlsx", data.getvalue())
  found = citations.registers("/app/output/submission.zip", archive.getvalue())
  assert [len(r) for r in found.values()] == [3, 4]
  assert [r["value"] for r in list(found.values())[1]] == ["0.1", "0.2", "0.3", "0.4"]
  assert list(found.values())[1][0]["row"] == "4"
  assert citations.registers("/x/a.csv", b"document,location,defect\n" * 5) == {}  # a list of findings
  assert citations.registers("/x/a.xlsx", b"not a workbook") == {}


def test_a_clause_is_found_where_it_is_set_out():
  contents = "2.3 Loads ........ 14\n2.4 Wind . . . . 15\n"
  text = contents + "x " * 9000 + "\n2.3 Loads\nThe live load is 20 psf, see 2.4.\n" + "y " * 9000 + "\n2.4 Wind\nUse 115 mph."
  library = citations.Library({"/a/code.pdf": text})
  assert library.places("/a/code.pdf", "Section 2.3") == [text.index("2.3 Loads\nThe")]
  assert citations.Library(FILES).places("/app/spec/26_05_33_Raceways.docx", "4-2.7.1") == [SPEC.index("4\u20132.7.1")]
  parts = survey.around("/a/code.pdf", "PDF", text, library.places("/a/code.pdf", "2.3") + library.places("/a/code.pdf", "2.4"))
  assert "live load is 20 psf" in parts[0].text and "115 mph" in parts[-1].text
  assert sum(len(p.text) for p in parts) < len(text) and "Extract: characters" in parts[0].about
  long = survey.around("/a/b.txt", "", "z" * 200_000, [n * 5000 for n in range(40)])
  assert max(len(p.text) for p in long) <= survey.SHARE_CHARS and sum(len(p.text) for p in long) == 200_000


def test_the_gate_asks_once_about_each_row(box):
  folder, make = box
  (folder / "EDS-26_standard.txt").write_text(FILL + "\n5.3 Demand factor 0.80\n")
  work = h.Workspace(make(instruction="Deliver register.csv."))
  run(work.open())
  register = folder / "register.csv"
  register.write_text("document,clause,value\nEDS-26,5.3,0.80\nEDS-26,5.3,0.75\nEDS-26,5.9,0.80\n")
  problems = " | ".join(run(h.gate(work)))
  assert "row 3 (EDS-26, 5.3): 0.75" in problems and "row 4 (EDS-26, 5.9)" in problems and "row 2" not in problems
  register.write_text("document,clause,value\nEDS-26,5.3,0.80\nEDS-26,5.3,0.75\nEDS-26,5.7,0.80\n")
  problems = " | ".join(run(h.gate(work)))
  assert "0.75" not in problems and "row 4 (EDS-26, 5.7)" in problems
