# SchemaLens

**Evidence-based database design and constraint discovery**

SchemaLens is a local research prototype that turns tabular datasets and SQLite-compatible SQL into inspectable relational designs. It combines statistical constraint discovery, normalization, human review and retrieval-augmented evidence to help distinguish observed patterns from established business rules.

## Features

- CSV, XLSX, SQL file and SQL editor input.
- Discovery of primary keys (PK), candidate keys (CK), foreign keys (FK) and functional dependencies (FD).
- Beginner and experienced review workflows, with original machine predictions (S0) preserved separately from user-reviewed constraints (S1).
- Simple and Balanced relational designs for tabular inputs; imported SQL schemas are preserved.
- Interactive Chen and Crow’s Foot ER diagrams, with SVG and PNG export.
- Data profiling, anomaly detection, structural validation and SQL/schema export.
- Local BM25 retrieval over 1,000 eligible knowledge passages spanning 27 domain labels; optional dense retrieval and neural entailment.

## Getting started

Requires Python 3.11 or newer (the SQL importer uses SQLite connection limits). No Node.js, external database, API key or GPU is required for the default mode.

Extract the repository and open a terminal in the directory containing `requirements.txt`.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python run_schemalens.py
```

**Linux / macOS**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run_schemalens.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) if the browser does not open automatically. API documentation is at `/docs`. Stop the server with Ctrl+C. On Windows, `start_schemalens.bat` is also available when dependencies are installed in the active Python environment.

## Guided workflow

1. **Upload:** select a file or paste SQL; choose the review mode for tabular data.
2. **Review constraints:** inspect machine predictions and record user corrections independently.
3. **Schema and ER design:** select a supported proposal, then inspect its ER diagram in either notation.
4. **Anomalies:** inspect data-quality findings without automatically deleting records.
5. **Evidence:** inspect observed agreement, coverage, retrieved excerpts and source links.
6. **Evaluation:** inspect structural checks and, when a complete reference is supplied, agreement metrics.
7. **Finalize:** export the selected proposal or start a new project.

Try `students_courses.csv` or `examples/university.sql` first.

## Architecture

```mermaid
flowchart TD
    UI[Guided web interface] --> API[FastAPI]
    API --> Input[Tabular or restricted SQL ingestion]
    Input --> Discovery[Statistical constraint discovery]
    Discovery --> S0[Original predictions S0]
    S0 --> Review[Human review S1]
    Discovery --> Design[Normalization and physical design]
    Discovery --> RAG[Scoped retrieval and evidence fusion]
    KB[Knowledge corpus and source ledger] --> RAG
    Design --> Validation[Structural validation and export]
    Review --> Evaluation[Reference agreement evaluation]
    S0 --> Evaluation
    RAG --> UI
    Validation --> UI
    Evaluation --> UI
```

| Component | Location |
| --- | --- |
| Launcher and API | `run_schemalens.py`, `integration_api.py`, `guided_api.py` |
| SQL ingestion | `guided_sql.py` |
| Discovery and design | `core.py`, `statistical.py`, `pipeline.py`, `normalization.py`, `physical.py` |
| Retrieval and evidence | `semantic.py`, `hybrid.py`, `rag_*.py` |
| Corpus and provenance | `knowledge.json`, `source_reviews.json` |
| Web interface | `schemalens-frontend/` |
| Research evaluation | `benchmark_eval.py`, `benchmark_retrieval.py`, `evaluate_external.py`, `benchmark/fixtures/` |
| Tests | `test_*.py` |
| Source notices | `docs/licenses/` |

## Evidence and evaluation

Observed agreement is the fraction of applicable records satisfying a proposed relationship; coverage describes how much data was available for that check. BM25 scores rank retrieved passages and are not confidence percentages. General references and worked examples cannot independently establish a dataset-specific business rule. The backend retains conservative evidence-fusion decisions even where the interface simplifies their display.

S0 is the original machine prediction record; S1 records user review. S0–S1 precision, recall and F1 measure agreement, not independent accuracy. Independent reference evaluation (S2) is available through the research harness, not fully integrated into the guided UI. Without a complete reference, accuracy metrics are unavailable; structural checks remain separate.

## Testing and optional models

```bash
python -m unittest discover -v
python benchmark_eval.py
python benchmark_retrieval.py
```

The cleaned distribution retains 86 current tests. Historical corpus-expansion tests and their intermediate snapshots are kept in the original development archive rather than this distribution. Synthetic benchmark fixtures are not independent real-world validation.

Optional dependencies: `requirements-hybrid.txt` and `requirements-nli.txt`. Configure `SCHEMALENS_EMBEDDING_MODEL` and `SCHEMALENS_NLI_MODEL` with compatible model identifiers or local paths. Model downloads may require internet access. Pretrained model performance has not been independently validated.

## Limitations and data handling

- SQL ingestion supports a restricted SQLite-compatible subset, not arbitrary SQL dialects or external database connections. Schema-only input cannot yield data-dependent accuracy metrics.
- S1 corrections are recorded but do not automatically recompile physical schemas. Validated BCNF physical compilation is not exposed in the guided workflow.
- ER cardinalities reflect compiled or declared constraints, not independently confirmed business semantics.
- Workspaces persist locally in `~/.schemalens/workspaces.sqlite3` (override with `SCHEMALENS_STORE`). Do not commit private datasets or workspace databases. The app is intended for local research, not public multi-user deployment.
- Live browser and independent real-world validation remain outstanding.

## Attribution and licensing

The corpus includes source paraphrases and explicitly labelled worked examples. The per-passage ledger in `source_reviews.json` records source URLs, attribution, license information and AI-assisted screening. Source-specific notices and share-alike material are retained in `docs/licenses/`. Eligibility for retrieval is not independent human or legal clearance. Review redistribution obligations before making the repository public, especially share-alike and GPL-derived material. No blanket software license has been selected; the project owner must choose one separately after reviewing third-party obligations.
