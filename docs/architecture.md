# Aurum architecture

```mermaid
flowchart TD
    UI[Next.js chat and dashboard] --> Proxy[Next.js API routes]
    Proxy --> API[FastAPI Research service]
    API --> Context[context_build_up: conversation memory]
    Context --> Intent[intent]
    Intent --> Load[load_research_context: dataset manifest and archived lessons]
    Load --> Plan[generate_hypotheses: exactly two mechanisms]
    Plan --> Freeze[freeze_hypotheses: atomic registration]
    Freeze --> Main[execute_main_experiments: deterministic engine]
    Main --> Correction[multiple_testing_correction: complete primary family]
    Correction --> Select[select_current_hypothesis]
    Select --> Diagnose[research_diagnostics: bounded structured decisions]
    Diagnose --> Submit[submit_result: archived numerical references]
    Submit --> Validate[validate: A2A request with result_id]
    Validate --> Review{review_router}
    Review --> Supplement[supplementary_test: at most one per hypothesis]
    Supplement --> Submit
    Review --> Finalize[finalize_hypothesis: deterministic evidence gate]
    Finalize --> More{hypothesis_router}
    More --> Select
    More --> Summary[summarize: render persisted metrics]
    Summary --> Memory[update_memory: reviewed observations]
    Memory --> API
    Validate --> Blocked
    Load --> Blocked[blocked: missing engine or data]
    Main --> Blocked
    Blocked --> API

    Validate --> Card[Validation Agent Card discovery]
    Card --> RPC[A2A JSON-RPC SendMessage]
    RPC --> Verify[Independent evidence retrieval and provenance checks]
    Verify --> Assessment[Methodological LLM assessment for eligible evidence]
    Assessment --> Gate[Mandatory provenance gate and persisted review]
    Verify --> Gate
    Gate --> Validate

    SQLite[(SQLite: conversations, spot observations,
    research runs, specifications, experiments, results, reviews, research memory)]
    Context --> Cache{Existing context cache}
    Cache -->|hit| ContextReady[History context ready]
    Cache -->|miss| History[SQLite: all history in current session]
    History --> BM25[BM25: top 50]
    BM25 --> BiEncoder[Bi-encoder: Chroma search restricted to those IDs, top 20]
    BiEncoder --> CrossEncoder[Cross-encoder: top 5]
    CrossEncoder --> ContextReady
    API --> QuestionAnswer[Actual question and final answer]
    QuestionAnswer --> SQLite
    QuestionAnswer --> Chroma[Chroma conversation vectors]
    Freeze --> SQLite
    Main --> SQLite
    Submit --> SQLite
    Verify --> SQLite
    Gate --> SQLite
    Memory --> SQLite
    GoldJob[Existing independent gold ingestion job] --> GoldAPI[External XAU/USD provider]
    GoldJob --> SQLite
    API --> SQLite
```

Research-owned modules live under `backend/research_agent/`: `context_build_up/`, `execution_loop/`, `storage/`, `skills/`, and `mcp/`. `graph.py` binds the extracted ReAct loop and action executor to the existing workflow; validation and market services import the relocated storage modules.

The existing two Python services and LangGraph orchestration remain. A2A is a non-streaming request/response exchange per review; the browser's NDJSON progress stream is separate. Both services use the same local SQLite file for independent evidence retrieval. Repository API separation is not database-level permission isolation.

The quantitative contributor implements the `QuantEngine` boundary. No engine is registered in production yet: research records an explicit blocked state. See [the integration contract](./quantitative-workflow.md).

Frozen specifications precede experiments, and both registered primary sequences precede multiple-testing correction and review. Python, not the model, enforces execution order, numerical evidence references, diagnostic budget and supplementary allowance. Failed and insufficient-sample records remain archived. Models cannot turn mandatory provenance failures into accepted research.

The context node and retrieval scripts live in `backend/research_agent/context_build_up/`. Existing cache lookup precedes sequential BM25 (50), bi-encoder (20), and cross-encoder (5) retrieval over session-scoped SQLite history and Chroma vectors. Each stored message is one chunk. The actual question and final answer are persisted to SQLite and indexed in Chroma; retrieval itself does not create new messages. Embedding and retrieval errors propagate without substitute context. It supplies unverified context for interpreting requests. Research memory is separate, uses exact SQLite queries, and stores evidence/review references. Market observations remain separate from empirical strategy evidence; provider requests execute once, and native errors propagate.

Workflow state and continuation nodes are durable. Explicit resume can continue a waiting review or an acknowledged failed run. There are no automatic retries, distributed queues, additional agents or new services. The existing frontend receives truthful workflow status and the archived report; no dashboard redesign is involved.
