"""A task container stand-in: real bash commands in a temporary folder."""
import asyncio
import itertools
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import threading
import types

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
os.environ.setdefault("MODEL_NAME", "claude-opus-5-5")
os.environ.setdefault("MODEL_BASE_URL", "http://127.0.0.1:9/v1")
os.environ.setdefault("MODEL_API_KEY", "test")
BASH = shutil.which("bash")  # an absolute path: Windows would find WSL's first


def posix(path):
  text = str(path).replace("\\", "/")
  return re.sub(r"^([A-Za-z]):", lambda m: "/" + m[1].lower(), text)


def native(path):
  return re.sub(r"^/([a-z])/", lambda m: m[1] + ":/", path) if os.name == "nt" else path


class Shell:
  """One bash process that gives every command its own subshell.

  The evaluator also runs each command in a fresh subshell. Starting a new bash
  for each one is what makes this slow on Windows.
  """

  def __init__(self, folder):
    self.script, self.count, self.lock = folder / ".command.sh", itertools.count(), threading.Lock()
    self.process = subprocess.Popen(
        [BASH, "--noprofile", "--norc"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={**os.environ, "TMPDIR": posix(folder)})  # so that mktemp gives a path Python can open too

  def run(self, command):
    with self.lock:
      self.script.write_bytes(command.encode())
      end = f"--end-{next(self.count)}--"
      line = f"( . {shlex.quote(posix(self.script))} ) </dev/null 2>&1; printf '\\n{end} %s\\n' $?\n"
      self.process.stdin.write(line.encode())
      self.process.stdin.flush()
      rows = []
      while not (row := self.process.stdout.readline()).startswith(end.encode()):
        if not row:
          raise RuntimeError("bash ended: " + b"".join(rows).decode("utf-8", "replace"))
        rows.append(row)
      return int(row.split()[1]), b"".join(rows)[:-1]  # without the newline printf added

  def close(self):
    self.process.stdin.close()
    self.process.wait(10)
    self.process.stdout.close()


class FakeSession:
  mcp_servers = []

  def __init__(self, folder, shell, instruction="Do the work.", seconds=None):
    self.shell = shell
    self.workdir, self.instruction, self.seconds = posix(folder), instruction, seconds
    self.limits, self.final_message = {"exec_timeout_sec": 600}, ""
    self.logs, self.used = [], []

  def time_left(self):
    return self.seconds

  async def request(self, kind, **fields):
    raise NotImplementedError(kind)

  async def exec(self, command, timeout_sec=120):
    code, output = await asyncio.to_thread(self.shell.run, f"cd {shlex.quote(self.workdir)}\n{command}")
    if len(output) > 100_000:  # the evaluator keeps the head and the tail
      output = output[:50_000] + b"\n[... cut ...]\n" + output[-50_000:]
    return {"exit_code": code, "output": output.decode("utf-8", "replace"), "timed_out": False}

  async def read_file(self, path):
    return pathlib.Path(native(path)).read_bytes()

  async def write_file(self, path, data, append=False):
    data = data.encode() if isinstance(data, str) else data
    where = pathlib.Path(native(path))
    where.parent.mkdir(parents=True, exist_ok=True)
    with where.open("ab" if append else "wb") as f:
      f.write(data)
    return where.stat().st_size

  async def log(self, text):
    self.logs.append(text)

  async def usage(self, *numbers):
    self.used.append(numbers)


@pytest.fixture
def box(tmp_path, monkeypatch):
  """Returns `(folder, make_session)`, with the harness's own files kept inside."""
  import workspace
  monkeypatch.setattr(workspace, "SCRATCH", posix(tmp_path))
  folder = tmp_path / "it's a project"
  folder.mkdir()
  shell = Shell(tmp_path)
  yield folder, lambda **kw: FakeSession(folder, shell, **kw)
  shell.close()


def reply(text="", *calls, finish=None):
  import base_agent
  r = base_agent.Reply()
  r.text, r.finish = text, finish or ("tool_calls" if calls else "stop")
  for n, (name, args) in enumerate(calls):
    r.calls[n] = {"id": f"c{n}", "name": name, "arguments": json.dumps(args), "extra": {}, "function_extra": {}}
  r.usage = types.SimpleNamespace(prompt_tokens=100, completion_tokens=10, prompt_tokens_details=types.SimpleNamespace(cached_tokens=60))
  return r


@pytest.fixture
def script(monkeypatch):
  """Queues replies per role and records what each model call was sent.

  A queued function gets the conversation and returns the reply. The survey and
  the second opinion are off unless a test turns them on.
  """
  import base_agent
  import settings
  queue, seen = {r: [] for r in ("engineer", "reviewer", "reader", "second engineer", "register reader")}, []

  async def complete(self, tool_choice="auto", reserve=None, head=None):
    seen.append((self.role, tool_choice, [dict(m) for m in self.messages], [t["function"]["name"] for t in self.tools]))
    step = queue[self.role].pop(0)
    step = step(self.messages) if callable(step) else step
    if isinstance(step, Exception):
      raise step
    await self.record(step)
    return step

  monkeypatch.setattr(base_agent.Agent, "complete", complete)
  monkeypatch.setattr(settings, "SURVEY", False)
  monkeypatch.setattr(settings, "SECOND_OPINION", False)
  return queue, seen


def one(make, role="engineer", **options):
  """Returns one agent on a session of its own."""
  import agent
  import workspace
  session = make()
  return agent.Agent(session, workspace.Workspace(session), role, **options)
