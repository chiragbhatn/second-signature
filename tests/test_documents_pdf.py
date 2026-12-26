"""PDF and image handling, on files generated here."""
import io
import pathlib
import subprocess
import sys

from PIL import Image
import pytest
from reportlab.pdfgen import canvas

import documents as d


@pytest.fixture(scope="module")
def pdf():
  buffer = io.BytesIO()
  c = canvas.Canvas(buffer, pagesize=(612, 792))
  for n in range(12):
    c.drawString(72, 720 - 14 * n, f"Line {n}: bearing pressure 144 kPa at grid B-4")
  c.showPage()
  c.setPageSize((2592, 1728))  # a 36 x 24 in sheet
  c.setFillColorRGB(1, 0, 0)
  c.rect(0, 1728 - 170, 255, 170, stroke=0, fill=1)  # top-left corner
  c.setFillColorRGB(0, 0, 0)
  c.setFont("Helvetica", 7)
  for n in range(40):
    c.drawString(300, 200 + 20 * n, f"W18X35 beam mark B{n}")
  c.showPage()
  c.setPageSize((612, 792))
  c.showPage()
  c.save()
  return buffer.getvalue()


def dominant(jpeg):
  return Image.open(io.BytesIO(jpeg)).convert("RGB").resize((1, 1)).getpixel((0, 0))


def test_text_flags_pages_that_must_be_viewed(pdf):
  assert d.kind("a.pdf", pdf) == "pdf"
  text = d.text("a.pdf", pdf)
  assert "144 kPa at grid B-4" in text
  assert "36.0 x 24.0 in" in text and "zoom in" in text
  assert "page 3 of 3" in text and "almost no text layer" in text


def test_page_specs():
  assert d.parse_pages("1-3,5", 9) == [1, 2, 3, 5]
  assert d.parse_pages("", 2) == [1, 2]
  assert d.parse_pages("2-99", 4) == [2, 3, 4]
  for bad in ("0", "12", "two"):
    with pytest.raises(d.DocumentError):
      d.parse_pages(bad, 4)


def test_region_uses_top_left_origin(pdf):
  jpeg, note = d.render("s.pdf", pdf, 2, [0, 0, 0.09, 0.09])
  r, g, b = dominant(jpeg)
  assert r > 230 and g < 60 and b < 60
  assert "region [0, 0, 0.09, 0.09]" in note
  assert min(dominant(d.render("s.pdf", pdf, 2, [0.8, 0.8, 1, 1])[0])) > 240


def test_zoom_adds_detail_and_respects_the_size_cap(pdf):
  whole = Image.open(io.BytesIO(d.render("s.pdf", pdf, 2)[0]))
  part = Image.open(io.BytesIO(d.render("s.pdf", pdf, 2, [0.1, 0.4, 0.2, 0.5])[0]))
  assert max(whole.size) <= 1568 and max(part.size) <= 1568
  assert part.size[0] / 0.1 > 4 * whole.size[0]  # many more pixels per inch


def test_bad_requests_are_explained(pdf):
  with pytest.raises(d.DocumentError, match="no page 7"):
    d.render("s.pdf", pdf, 7)
  with pytest.raises(d.DocumentError, match="left < right"):
    d.render("s.pdf", pdf, 1, [0.5, 0, 0.5, 1])
  with pytest.raises(d.DocumentError, match="Convert it to PDF"):
    d.render("notes.txt", b"hello")
  with pytest.raises(d.DocumentError):
    d.text("broken.pdf", b"%PDF-1.7 nothing else")


def test_images():
  buffer = io.BytesIO()
  Image.new("RGB", (4000, 1000), "blue").save(buffer, "PNG")
  jpeg, note = d.render("site.png", buffer.getvalue())
  assert Image.open(io.BytesIO(jpeg)).size == (1568, 392)
  assert "4000 x 1000 px" in note


PARALLEL = """
import concurrent.futures, io, sys
sys.path.insert(0, sys.argv[1])
from reportlab.pdfgen import canvas
import documents as d

def make(mark):
  buffer = io.BytesIO()
  c = canvas.Canvas(buffer)
  for n in range(60):
    for line in range(40):
      c.drawString(72, 780 - 18 * line, f"{mark} page {n} line {line} " + "load 144 kPa " * 4)
    c.showPage()
  c.save()
  return buffer.getvalue()

files = [make(f"F{n}") for n in range(6)]
with concurrent.futures.ThreadPoolExecutor(6) as pool:
  jobs = [pool.submit(f, *a) for _ in range(3) for data in files for f, a in (
      (d.card, ("a.pdf", data)), (d.text, ("a.pdf", data)), (d.render, ("a.pdf", data, 2)))]
  texts = [job.result() for job in jobs][1::3]
assert [t.count("line 39") for t in texts] == [60] * 18, [len(t) for t in texts]
print("fine")
"""


def test_parallel_reading_does_not_break_pdfium():
  """In a process of its own, because PDFium stays broken once it is."""
  folder = str(pathlib.Path(d.__file__).parent)
  done = subprocess.run([sys.executable, "-c", PARALLEL, folder], capture_output=True, text=True, timeout=90)
  assert done.stdout.strip() == "fine", done.stderr[-1500:]
