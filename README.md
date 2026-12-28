# Second Signature

A harness for [Physical-Engineering's Last Exam](https://github.com/google-research/ple).
It works the way an engineering office does: nothing is handed in until someone
who did not do the work has checked it against the sources.

## How it works

| Step | Who | What happens |
|---|---|---|
| 1. Reading | several readers at once | Every project file is listed and described. The readers go through the documents and note what each one holds, and where. Very long documents are left for searching. |
| 2. Second opinion | a second engineer, who may look but not write | Works the assignment out alone, before there is any work to agree with. |
| 3. Work | the engineer | Produces the deliverables, and keeps a ledger of every deliverable and requirement. |
| 4. Gate | plain code, no model | Opens every deliverable. Does it exist and parse? Does it follow the project's own template? Are its formulas calculated? Is placeholder text left? Are ledger items open? Do the clauses and numbers of a requirement register stand in the documents it cites? |
| 5. Review | a reviewer, who may look but not write | Compares the deliverables with the second opinion and the sources. If there is a requirement register, readers go through the documents once more for what it lacks. |

What steps 4 and 5 find goes back to the engineer, for a limited number of
rounds. If step 1, 2, 4 or 5 fails, the run goes on without it. If the engineer
is cut short, the work done so far stays in place and the final message says
what is there and what is still open.

When a conversation gets too long, the model writes down what it still needs,
and these notes replace every text it has read. When a reply only describes a
tool call in words, the harness says so and demands a real one. After three
replies in a row that only describe calls or are cut off at the output limit,
it takes the next one as it is, so that no model can go on writing forever.

## What it does not do

- It never reads graders, reference files or its own `artifacts/`.
- No code and no prompt names a task or holds a fact from one, and nothing
  depends on which task is running. The prompts describe general engineering
  practice.

## Files

| File | Contents |
|---|---|
| `harness.py` | The five steps, in `solve()` |
| `prompts.py` | Every prompt |
| `settings.py` | The switches, and what each one does |
| `agent.py` | Tools the roles have on top of the base agent: documents, pictures, the ledger |
| `survey.py` | The readers of steps 1 and 5 |
| `workspace.py` | The task's files: listing, fetching, and copies that undo what a reviewer changed |
| `documents.py`, `drawings.py` | Reading PDF, Word, Excel, PowerPoint, email and DXF files, and showing pages as pictures |
| `checks.py`, `citations.py` | The checks of the gate |
| `base_agent.py`, `taskbridge.py`, `LICENSE` | Unmodified copies from [google-research/ple](https://github.com/google-research/ple) at commit `40357c9`. `base_agent.py` is `sample_submissions/custom-openai/serve.py`. |
| `tests/` | Tests with a scripted model and a stand-in container. They need no network. |

## Running it

From a clone of `google-research/ple` beside this repository, with Docker:

```
uv run python -m kit check ../second-signature
uv run python eval/run.py ../second-signature --env-file local.env
```

To run it without one of its parts, set the switch under `env:` in
`submission.yaml`, for example `HARNESS_SURVEY: "0"`. `settings.py` lists them.

`submission.yaml` declares Gemini 4 Neon. The harness only uses the
OpenAI-compatible chat endpoint, so another model needs no code change. A model
that refuses pictures gets text only.

## The runs in `artifacts/`

They are unedited output of the kit's `eval/run.py`, one run per task, made on
GitHub's machines by [ple-practice-runner](https://github.com/chiragbhatn/ple-practice-runner).

| | |
|---|---|
| Model | Claude Haiku 5.5, through a LiteLLM gateway. We had no access to the declared model. |
| Judge | Claude Haiku 5.5, not the kit's official judge |
| Entry | commit `49b0cb1` |
| Settings | `REASONING_EFFORT=medium MAX_OUTPUT_TOKENS=12000 COMPACT_AT_TOKENS=85000 HARNESS_TOKEN_BUDGET=25000000 HARNESS_COST_BUDGET=800000 HARNESS_SURVEY=0 HARNESS_SECOND_OPINION=0 HARNESS_SWEEP=0 HARNESS_REVIEW_ROUNDS=1 HARNESS_TRACE=1` |
| Limits | 12.5 cents a task, judge included, and 150 minutes |

- This is a small setting: steps 1 and 2 and the second reading in step 5 are
  off. By default they are on.
- 10 of the 29 tasks are here. The credit did not last for all of them. The other
  tasks have no folder, and nothing was filled in for them.
- Two memos (`backfeed-energization-reply` and `permission-to-operate-memo`) were
  graded in a second step with the kit's `--regrade`, because the spending cap had
  stopped their judge. To fit the cap, the judge read only the first 56% of its
  longest text, a list of database changes. One grading point of the first memo and
  two of the second depend on that list. We read the rest ourselves: it would not
  have changed them.
- `kit artifacts` warns that the code is not the same, for three reasons. During
  the runs `submission.yaml` named Claude Haiku 5.5 and held the settings above.
  Afterwards `agent.py` and `prompts.py` got two additions with their tests: the
  demand for a real tool call, and the end after three replies that lead nowhere.
  No reply in the logs of these runs is one that they react to. And this README
  got longer.
- `kit check` also finds something like a key in the two copies of `wiki_dump.sql`.
  It is a certificate that the task's own wiki app makes for itself, not one of ours.

## Tests

They need Python 3.12 and `bash`:

```
uv venv --python 3.12
uv pip install -r requirements.txt pytest python-docx reportlab
sh tests/run.sh .venv/bin/python
```

## License

[Apache 2.0](LICENSE)
