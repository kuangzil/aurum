# Research Agent skill engine

This module retrieves approved procedural guidance and proposes new skills from
successful research. It does not execute Markdown, install tools, train models,
or change the agent's source. Validation Agent and HTTP request/response schemas
are unchanged.

## Layout

```text
skill_engine/
├── __init__.py
├── __main__.py                 # CLI
├── schema.py                  # Skill, proposal and selection types
├── config.py                  # SKILL_* settings
├── engine.py                  # Selection and optional evolution
├── storage/
│   ├── __init__.py
│   └── registry.py             # Markdown, SQLite FTS5 and cached vectors
├── retrieval/
│   ├── __init__.py
│   ├── bm25.py
│   ├── bi_encoder.py
│   ├── cross_encoder.py
│   └── pipeline.py
├── evolution/
│   ├── __init__.py
│   └── generator.py
├── skills/
│   ├── active/<skill_id>/SKILL.md
│   └── candidates/<skill_id>/SKILL.md
└── tests/
    └── test_skill_engine.py
```

Integration changes are in `../graph.py`, `../execution_loop/react.py` and
`../service.py`. PyYAML, already a transitive dependency, is declared directly in
the root `pyproject.toml` and `backend/requirements.txt`; `uv.lock` is updated.

## Retrieval and context

After the graph freezes an empirical dataset manifest, `retrieve_skills` runs
before hypothesis generation. Retrieval checks active status, available tool
names and exact precondition facts, then uses persistent SQLite FTS5 BM25 (top
50), cosine similarity against cached bi-encoder vectors (top 10), and a local
cross-encoder (top 3). BM25 indexes names, descriptions, categories, tags and
instructions; Chinese characters use the existing lexical tokenizer.

When lexical candidates are too few, semantic filtering leaves too few, or all
lexical candidates fail reranking, retrieval searches the eligible registry's
cached vectors. Thresholds still apply. Empty results are supported. This is a
small in-process dense scan, without a separate vector database.

Only the final candidate metadata goes to the LLM selector. It may select one ID
or decline all candidates. Only the selected file's full content is loaded into
the research LLM payloads for hypothesis generation and diagnostic decisions.
The selection and file snapshot are persisted in `research_runs.context_json`,
so a resumed run retains its selected procedure. Skills never override the
existing frozen specifications, experiment authorization, budgets or review.

Preconditions are a mapping of fact names to exact string or boolean values.
Unknown or unequal facts make a skill ineligible. The integrated graph provides
`dataset_id`, `dataset_version`, `evidence_kind`, `engine_version`, and
`field:<column_name>: true` for each dataset field. For example:

```yaml
preconditions:
  evidence_kind: empirical
  field:close: true
required_tools:
  - evaluate_factor
  - walk_forward
```

## Generation and approval

Generation runs after a completed research graph, outside its research timeout,
with a separate bounded timeout. It requires a persisted no-selection decision,
finalized hypotheses (`validated` or `rejected`), passed provenance reviews, no
provenance errors, and successful empirical experiment outputs. Blocked runs,
insufficient samples and retrieval misses alone do not generate anything.

The LLM judges reusability from the actual persisted specifications, tool calls,
parameters, results and reviews. It may decline. A proposal may only require
tools successfully used in that run and satisfied preconditions. It describes
procedural instructions, not executable code. Retrieval and an LLM comparison
check similar active **and candidate** skills before saving. IDs, timestamps,
candidate status and source round IDs are assigned by Python.

New skills go to `skills/candidates/<skill_id>/SKILL.md`, with YAML front matter
and Markdown instructions. Candidates are searchable for deduplication but
cannot be selected for execution. Generation is attempted at most once per
round, recorded in `skill_evolution`. Errors/timeouts are logged and reported in
the existing `skill_generation` trace; they do not change the successful task
result. An interrupted/failed attempt is not retried automatically.

Review the entire file, then explicitly activate it:

```bash
uv run --locked python -m backend.research_agent.skill_engine list --status candidate
uv run --locked python -m backend.research_agent.skill_engine show SKILL_ID
uv run --locked python -m backend.research_agent.skill_engine activate SKILL_ID
```

Replace `SKILL_ID` with the actual ID printed by `list`. Activation moves
the skill to `active/`, updates front matter and synchronizes indexes. Status
changes do not regenerate unchanged embeddings. Review is a local operator
action; there is no automatic promotion or approval endpoint.

## Run and configure

From the repository root, run `uv sync --locked`, configure `backend/.env` as in
the root README, and provision the existing embedding and reranker weights.
The CLI uses the same `Settings` as the backend, including required OpenAI
configuration, though list/show/activate/retrieve make no LLM API calls.
Start the Research API with its existing command. No additional service is
needed. A registered quantitative engine is still required for successful
research and automatic generation; this module does not implement that engine.

Test retrieval without an LLM selection call:

```bash
uv run --locked python -m backend.research_agent.skill_engine retrieve \
  'Evaluate a gold momentum factor' \
  --tool evaluate_factor --tool walk_forward --tool multiple_testing \
  --facts '{"evidence_kind":"empirical","field:close":true}'
```

Set these optional variables in `backend/.env`:

| Setting | Default |
| --- | --- |
| `SKILL_DIRECTORY` | This module's `skills/` directory |
| `SKILL_BM25_TOP_K` | `50` |
| `SKILL_BI_ENCODER_TOP_K` | `10` |
| `SKILL_CROSS_ENCODER_TOP_K` | `3` |
| `SKILL_MIN_SIMILARITY` | `0.25` cosine similarity |
| `SKILL_MIN_CROSS_SCORE` | `0.0` raw model relevance score, not a probability |
| `SKILL_GENERATION_TIMEOUT_SECONDS` | `15` |

The existing `SQLITE_PATH`, `MEMORY_EMBEDDING_MODEL` and
`MEMORY_RERANKER_MODEL` settings are reused. Top-K values must be descending.
Retrieval thresholds need tuning for the configured models and domain.

Files are authoritative. Retrieval and CLI operations synchronize external file
edits and removals into SQLite. Unchanged searchable content reuses its cached
embedding; an embedding model change explicitly rebuilds vectors on the next
sync. To synchronize after editing files:

```bash
uv run --locked python -m backend.research_agent.skill_engine sync
uv run --locked python -m unittest discover -s backend/research_agent/skill_engine/tests -v
```

Tests use deterministic local doubles for models, tools and successful research
trajectories. They require no credentials, model downloads or external API calls.

## MVP limits

Use one local Research API process and one registry directory per database. File
writes and SQLite commits are not one atomic transaction; a subsequent sync
repairs a completed file write after an index failure. Interrupted activation
can leave two files and requires operator cleanup; duplicate IDs and malformed
files fail visibly. Concurrent administration across processes is unsupported.

Skills are shared across sessions in this local installation. Human approval is
responsible for reviewing procedural correctness and removing private details.
LLM duplicate detection is approximate. Approval checks no external environment
or tool behavior; eligibility checks only registered tools and supplied facts.
The full selected procedure is advisory context, not a deterministic executor.
There are no benchmarks, automatic evaluations, version history, rollback,
additional agents or recursive source modifications.
