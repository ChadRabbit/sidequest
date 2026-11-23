# Sidequest evals

Tests check that the stages run. These evals check whether the answers are right. No gold labels ship with the repo: where a human judgement is needed, you label the data yourself and the scorer reports nothing until you do.

Run from `backend/`:

```bash
uv run python -m sidequest.evals label        # export postings for labelling
uv run python -m sidequest.evals extraction   # score labelled postings
uv run python -m sidequest.evals planner      # rubric over every task in the db
uv run python -m sidequest.evals stability    # opt-in: costs LLM calls
```

Options: `--path` (labelling file, default `evals/data/postings_to_label.jsonl`), `-n` (postings to export / evidence rows to use), `--repeats` (stability runs). Every command prints JSON.

## 1. Skill extraction (`extraction`)

**Measures:** whether the market agent pulls the right skills out of job postings.

**Label:** `label` samples 30 parsed postings, spread across boards, into `evals/data/postings_to_label.jsonl`. Each line has the posting text (first 4000 chars), the model's output under `model`, and `"gold": null`. Read the text and replace `null` with what the posting actually asks for:

```json
"gold": {"must_have": ["Python", "LLM evals"], "nice_to_have": ["Kubernetes"]}
```

Leave a row as `null` to skip it. Matching ignores case and punctuation and maps a few synonyms (`llms`→`llm`, `python3`→`python`, `k8s`→`kubernetes`, `evals`→`llm evals`).

**Read:** micro precision / recall / F1 for `must_have` and for all skills. Low precision means the model invents requirements; low recall means it misses them. `false_positives` and `false_negatives` list the skills it gets wrong most often, which tells you what to fix in the prompt or the synonym map. `{"labelled": 0}` means you haven't labelled anything yet.

## 2. Planner briefs (`planner`)

**Measures:** whether each task brief follows the rules, using plain code with no LLM:

| check | passes when |
|---|---|
| `has_machine_check` | at least one done check is not `self_report` |
| `self_report_at_most_once` | no more than one `self_report` |
| `hours_fit` | hours ≤ 2 × goal `hours_per_week` (6 if unset) |
| `targets_top_gap` | `gap_skill` is one of the top 3 gaps by priority |
| `brief_has_steps` | `brief_md` contains a markdown list |
| `repo_name_valid` | matches `^[a-z0-9][a-z0-9-]{0,63}$` |
| `command_allowlisted` | every `command_passes` target is an exact allow-listed argv |

**Read:** `pass_rate` per check across all tasks (`null` when there are no tasks), and `failures` names each failing task with the checks it failed. Anything under 1.0 is a planner prompt or validation bug.

## 3. Skill-inference stability (`stability`)

**Measures:** whether the evidence agent gives the same answer twice. It sends the latest N evidence summaries to the configured LLM `--repeats` times with the evidence agent's own prompt and schema. It never writes to the skills table.

**Read:** `jaccard_skill_names` is the overlap of skill names between runs; `jaccard_skill_level` also requires the same level. 1.0 means identical answers. Names high but levels low means the agent agrees on what you know but guesses how well. Both low means it is guessing, so tighten the prompt or give it more evidence. `unstable_skills` lists skills that appeared in some runs but not others.
