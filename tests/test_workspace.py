"""Listing, reading and keeping the project files."""
import asyncio
import shlex

import pytest

import agent
from conftest import one
import documents
import harness as h
import workspace

run = asyncio.run


def test_inventory_changed_and_skipped_folders(box):
  folder, make = box
  (folder / "specs").mkdir()
  (folder / "specs" / "a b.txt").write_text("x")
  (folder / "node_modules").mkdir()
  (folder / "node_modules" / "junk.js").write_text("x")
  work = h.Workspace(make())
  run(work.open())
  listing = work.index()
  assert "a b.txt" in listing and "junk.js" not in listing
  assert run(work.changed()) == {}
  (folder / "output").mkdir()
  (folder / "output" / "memo.md").write_text("Shear is 412 plf.")
  assert [p.rsplit("/", 1)[1] for p in run(work.changed())] == ["memo.md"]


def test_a_long_file_list_is_complete(box):
  folder, make = box
  for n in range(900):
    (folder / f"{n:04d}{'x' * 90}.txt").touch()
  work = h.Workspace(make())
  run(work.open())
  assert "900 files" in work.index()
  assert len(run(work._find())) == 900


def test_a_file_rewritten_at_once_is_read_again(box):
  folder, make = box
  work = h.Workspace(make())
  for text in ("aaaa", "bbbb", "cccc"):  # same size, same second
    (folder / "a.txt").write_text(text)
    assert run(work.fetch("a.txt")) == text.encode()


def test_many_files_are_summarized():
  files = {f"/w/d{n % 7}/file{n}.txt": 1 for n in range(900)}
  text = h.describe(files)
  assert "900 files in 7 folders" in text and len(text) < 3000
  assert "list cut here" in h.describe({"/w/" + "x" * 150 + str(n): 1 for n in range(190)})


def test_fetch_large_missing_and_folder(box, monkeypatch):
  folder, make = box
  monkeypatch.setattr(workspace, "READ_PART", 1000)
  data = bytes(range(256)) * 20
  (folder / "big file.bin").write_bytes(data)
  work = h.Workspace(make())
  assert run(work.fetch("big file.bin")) == data
  with pytest.raises(documents.DocumentError, match="cannot open"):
    run(work.fetch("nope.pdf"))
  with pytest.raises(documents.DocumentError, match="is a folder"):
    run(work.fetch(work.session.workdir))


def test_snapshot_undoes_a_reviewers_edit(box):
  folder, make = box
  memo = folder / "memo.md"
  memo.write_text("approved")
  work = h.Workspace(make())
  run(work.open())
  run(work.snapshot([work.session.workdir + "/memo.md"]))
  assert run(work.restore()) == []
  memo.write_text("tampered!")
  assert len(run(work.restore())) == 1
  assert memo.read_text() == "approved"


def test_a_cut_short_snapshot_is_never_restored(box):
  folder, make = box
  memo = folder / "memo.md"
  memo.write_text("approved")
  session = make()
  work = h.Workspace(session)
  run(work.open())
  real = session.exec

  async def full_disk(command, timeout_sec=120):
    result = await real(command, timeout_sec)
    return {**result, "exit_code": 2, "output": "tar: write error"} if "-cf" in command else result

  session.exec = full_disk
  run(work.snapshot([session.workdir + "/memo.md"]))
  memo.write_text("finished later")
  assert run(work.restore()) == []
  assert memo.read_text() == "finished later"
  assert any("no snapshot" in line for line in session.logs)


def test_runs_side_by_side_keep_separate_files(box):
  _, make = box
  assert h.Workspace(make()).own != h.Workspace(make()).own


def test_index_says_what_files_are_and_spots_copies_and_issues(box):
  folder, make = box
  for name, load in (("loads_RevA.csv", 12), ("loads_RevB.csv", 14), ("copy.csv", 14)):
    (folder / name).write_text(f"case,kip\nD,{load}\n")
  work = h.Workspace(make())
  run(work.open())
  text = work.index()
  assert "same content as" in text and "loads_RevA.csv | " in text


def test_given_files_that_were_changed_are_shown_with_the_original(box):
  folder, make = box
  for name in ("it's kept.txt", "edited file.txt", "deleted.txt", "touched.txt"):
    (folder / name).write_text("as issued")
  work = h.Workspace(make())
  run(work.open())
  (folder / "edited file.txt").write_text("revised")
  (folder / "deleted.txt").unlink()
  (folder / "touched.txt").write_text("as issued")
  altered = run(work.altered())
  assert sorted(p.rsplit("/", 1)[1] for p in altered) == ["deleted.txt", "edited file.txt"]
  shown = "; ".join(f"cat {shlex.quote(copy)}; echo" for copy in altered.values())
  assert run(work.session.exec(shown))["output"].split("\n")[:2] == ["as issued"] * 2


def test_files_that_appear_before_the_work_count_as_given(box):
  folder, make = box
  (folder / "a.txt").write_text("a")
  work = h.Workspace(make())
  run(work.open())
  (folder / "from the mail.csv").write_text("station,depth in m")
  run(work.open())
  assert run(work.changed()) == {} and "station,depth" in work.index()


def test_parallel_requests_stay_under_the_evaluators_limit():
  state = {"now": 0, "most": 0}

  class Session:
    async def request(self, kind, **fields):
      state["now"] += 1
      state["most"] = max(state["most"], state["now"])
      await asyncio.sleep(0.01)
      state["now"] -= 1
      return {"kind": kind, **fields}

  session = Session()
  workspace.limit_requests(session)

  async def many():
    return await asyncio.gather(*(session.request("exec", n=n) for n in range(20)))

  assert [r["n"] for r in run(many())] == list(range(20))
  assert state["most"] == workspace.REQUESTS_AT_ONCE < 8


def test_a_document_read_in_parts_is_extracted_once_until_it_changes(box, monkeypatch):
  folder, make = box
  reader = one(make, "reader")
  reader.work.session.workdir = make().workdir
  count, real = [], documents.text

  def counted(path, data, pages="", sheet=""):
    count.append(path)
    return real(path, data, pages, sheet)

  monkeypatch.setattr(documents, "text", counted)
  monkeypatch.setattr(agent, "PAGE_CHARS", 10)
  (folder / "a.txt").write_text("0123456789abcdefghij")

  async def parts():
    return await asyncio.gather(*(reader.read_document("a.txt", start=n) for n in (0, 10, 20)))

  first, second, third = run(parts())
  assert first.startswith("0123456789") and second.startswith("abcdefghij") and "ends at character 20" in third
  assert len(count) == 1
  (folder / "a.txt").write_text("ABCDEFGHIJabcdefghij")
  assert run(reader.read_document("a.txt")).startswith("ABCDEFGHIJ") and len(count) == 2
  monkeypatch.setattr(workspace, "KEPT_CHARS", 25)  # room for one of the two
  (folder / "b.txt").write_text("x" * 20)
  run(reader.read_document("b.txt"))
  assert [key[0] for key in reader.work._extracted] == [f"{reader.session.workdir}/b.txt"]


def test_a_failed_snapshot_does_not_bring_back_an_older_one(box, monkeypatch):
  folder, make = box
  memo = folder / "memo.md"
  memo.write_text("first version")
  work = h.Workspace(make())
  run(work.open())
  run(work.snapshot([work.session.workdir + "/memo.md"]))
  memo.write_text("second version")

  async def breaks(name, paths):
    raise RuntimeError("bug")

  monkeypatch.setattr(work, "_pack", breaks)
  with pytest.raises(RuntimeError):
    run(work.snapshot([work.session.workdir + "/memo.md"]))
  assert run(work.restore()) == [] and memo.read_text() == "second version"
