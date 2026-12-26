"""Office formats and the defects a reviewer would reject on sight."""
import io
import random
import zipfile

import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
import ezdxf
import openpyxl
from PIL import Image
import pytest
from reportlab.pdfgen import canvas

import checks
import citations
import documents as d


def saved(thing):
  buffer = io.BytesIO()
  thing.save(buffer)
  return buffer.getvalue()


def zipped(**files):
  buffer = io.BytesIO()
  with zipfile.ZipFile(buffer, "w") as z:
    for name, data in files.items():
      z.writestr(name.replace("__", "."), data)
  return buffer.getvalue()


def test_word_keeps_order_markup_comments_and_text_boxes():
  doc = docx.Document()
  doc.add_heading("Basis of design", 1)
  p = doc.add_paragraph("Allowable bearing is ")
  p._p.append(parse_xml(f'<w:del {nsdecls("w")} w:id="1" w:author="EOR"><w:r><w:delText>3000 psf</w:delText></w:r></w:del>'))
  p._p.append(parse_xml(f'<w:ins {nsdecls("w")} w:id="2" w:author="EOR"><w:r><w:t>2500 psf</w:t></w:r></w:ins>'))
  p._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:pict><w:txbxContent><w:p><w:r><w:t>SEE DETAIL 5</w:t></w:r></w:p></w:txbxContent></w:pict></w:r>'))
  table = doc.add_table(rows=1, cols=2)
  table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Pad", "A-1"
  last = doc.add_paragraph("End.")
  doc.add_comment(last.runs, text="Cite the soils report", author="Reviewer")
  text = d.text("memo.docx", saved(doc))
  assert text.index("# Basis of design") < text.index("| Pad | A-1 |") < text.index("End.")
  assert "[deleted: 3000 psf][inserted: 2500 psf]" in text
  assert "[text box: SEE DETAIL 5]" in text
  assert "Reviewer: Cite the soils report" in text


def test_excel_shows_formulas_hidden_sheets_and_notes():
  wb = openpyxl.Workbook()
  wb.active.title = "Loads"
  wb.active["A1"], wb.active["B1"] = "Dead", 12.5
  wb.active["B2"] = "=B1*1.2"
  wb.active["B1"].comment = openpyxl.comments.Comment("kPa, not psf", "QA")
  wb.create_sheet("Old").sheet_state = "hidden"
  text = d.text("w.xlsx", saved(wb))
  assert "B2=not calculated <=B1*1.2>" in text
  assert "=== Old (" in text and "hidden" in text
  assert "[note on B1: kPa, not psf]" in text
  with pytest.raises(d.DocumentError, match="no sheet"):
    d.text("w.xlsx", saved(wb), sheet="Nope")


def test_gate_flags_real_defects():
  wb = openpyxl.Workbook()
  wb.active["A1"], wb.active["A2"] = "=1+1", "#REF!"
  found = " ".join(checks.problems("calc.xlsx", saved(wb)))
  assert "no stored result" in found and "error cells" in found
  doc = docx.Document()
  doc.add_paragraph("Engineer: [insert name]. Value TBD.")
  assert "placeholder" in checks.problems("m.docx", saved(doc))[0]
  assert "empty" in checks.problems("m.docx", b"")[0]
  assert "its content is text" in checks.problems("m.docx", b"plain text")[0]
  assert "does not parse" in checks.problems("r.json", b'{"a": 1,}')[0]
  assert "does not parse" in checks.problems("s.py", b"def f(:\n")[0]
  assert "different lengths" in checks.problems("t.csv", b"a,b\n1,2,3\n")[0]
  assert "complete IFC" in checks.problems("m.ifc", b"ISO-10303-21;\nHEADER;")[0]


def test_gate_looks_inside_archives_and_passes_good_files():
  bad = zipped(memo__md="Result: TBD", data__json='{"ok": true}')
  assert checks.problems("submission.zip", bad) == ["submission.zip > memo.md still contains placeholder text: TBD"]
  good = zipped(memo__md="Max shear 412 plf at line 3.", data__json='{"v": 412}', rows__csv="a,b\n1,2\n")
  assert checks.problems("submission.zip", good) == []
  assert "no files" in checks.problems("submission.zip", zipped())[0]


def test_plain_text_and_unknown_files():
  assert d.text("a.txt", "50 °C".encode("cp1252")) == "50 °C"
  assert d.kind("x.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest") == "ole"
  with pytest.raises(d.DocumentError, match="inspect it with bash"):
    d.text("x.bin", b"\0\1\2")


def damaged():
  """Yields files of every kind that are cut short, scrambled or broken inside."""
  book, word, page = openpyxl.Workbook(), docx.Document(), io.BytesIO()
  for row in (["id", "requirement", "source", "clause"], *([n, "Bolts shall be A325", "S-201", f"4.{n}"] for n in range(8))):
    book.active.append(row)
  word.add_paragraph("Shear is 412 plf.")
  slides = {
      "ppt/presentation.xml": "<p/>",
      "ppt/slides/slide1.xml": f'<s xmlns:a="{d.A[1:-1]}"><a:p><a:r><a:t>Loads</a:t></a:r></a:p></s>',
      "ppt/notesSlides/notesSlide1.xml": f'<s xmlns:a="{d.A[1:-1]}"><a:p><a:r><a:t>Say it</a:t></a:r></a:p></s>',
  }
  sheet = canvas.Canvas(page)
  sheet.drawString(72, 700, "Shear is 412 plf.")
  sheet.save()
  drawing = ezdxf.new()
  drawing.modelspace().add_text("NOTE 1")
  dxf = io.StringIO()
  drawing.write(dxf)
  picture = io.BytesIO()
  Image.new("RGB", (40, 30), "red").save(picture, "PNG")
  whole = {
      "a.xlsx": saved(book), "a.docx": saved(word), "a.pptx": zipped(**slides), "a.pdf": page.getvalue(), "a.dxf": dxf.getvalue().encode(),
      "a.png": picture.getvalue(), "a.json": b'{"a": [1, 2, {"b": 3}]}', "a.csv": b"id,source\n1,x\n", "a.eml": b"From: a@b.c\nSubject: x\n\nhello",
  }
  whole["a.zip"] = zipped(**whole)
  whole["b.zip"] = zipped(**{"a.csv": whole["a.csv"], "in/a.xlsx": whole["a.xlsx"]})
  dice = random.Random(7)
  for name, data in whole.items():
    yield name, data[: len(data) // 2]
    yield name, data[:12]
    for _ in range(14):
      broken = bytearray(data)
      for _ in range(dice.choice((1, 4, 40))):
        broken[dice.randrange(len(broken))] = dice.randrange(256)
      yield name, bytes(broken)
    if zipfile.is_zipfile(io.BytesIO(data)):  # sound archives with broken parts inside
      with zipfile.ZipFile(io.BytesIO(data)) as archive:
        parts = {i.filename: archive.read(i) for i in archive.infolist()}
      for part in list(parts)[:14]:
        for content in (parts[part][: len(parts[part]) // 2], b"<x/>", None):
          yield name, zipped(**{k: content if k == part else v for k, v in parts.items() if k != part or content is not None})


def test_no_damaged_file_gets_past_the_error_handling():
  template = zipped(**{"word/document.xml": b"<broken"})
  for name, data in damaged():
    for read in (d.text, d.render):
      try:
        read(name, data)
      except d.DocumentError as exc:
        assert str(exc)
    assert all(isinstance(p, str) for p in checks.problems(name, data))
    assert isinstance(checks.unpack(name, data), list)
    assert isinstance(citations.registers(name, data), dict)
    assert isinstance(checks.gaps("template_a.docx", template, name, data) + checks.gaps(name, data, name, data), list)
