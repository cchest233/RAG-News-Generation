# RAG News Generation

Distributed, high-throughput article generation for U.S. congressional bills using Congress.gov (evidence-only) and an open LLM via SiliconFlow. The pipeline uses Kafka (Redpanda) with a controller (producer/collector) and a single article worker.

## Features
- Ten target bills driven by `configs/bills.yaml`.
- Single cohesive Markdown article per bill answering seven required questions inside the article body.
- Hyperlinks strictly to `https://www.congress.gov`.
- Results exported to `output/articles.json` (array of 10 articles) and `output/benchmark.log` (total runtime).
- SQLite state store (`data.db`) with an `articles` table.

## Setup

### Requirements
- Python 3.10+
- Docker (for Redpanda and optional compose)

### Environment (.env)
```
# Congress API
CONGRESS_API_KEY=your_key
CONGRESS_SESSION=119

# LLM(Whichever you choose)
BASE_URL= 
API_KEY=your_key
LLM_MODEL=

# Kafka
KAFKA_BOOTSTRAP=127.0.0.1:19092
KAFKA_GROUP_ARTICLE=rag.article
KAFKA_GROUP_CONTROLLER=rag.controller2

# Optional
ARTICLE_TEMPERATURE=0.4
LOG_LEVEL=INFO
LINKCHECK=1
```

### Python deps
```
pip install -r requirements.txt
```

## Architecture Overview
- Controller (`src/controller/main.py`)
  - Reads 10 bills from `configs/bills.yaml`
  - Produces tasks to `draft.input`
  - Consumes completion signals from `draft.output`
  - Exports DB contents to `output/articles.json` and writes `output/benchmark.log`

- Article Worker (`src/workers/article_worker.py`)
  - Fetches bill JSON and committees from Congress.gov
  - Calls SiliconFlow LLM to generate a single cohesive Markdown article that answers 7 evidence-only questions
  - Saves to SQLite `articles` table, emits `draft.output`
  - Optional lightweight linkcheck for congress.gov links when `LINKCHECK=1`

- Kafka Integration (`src/common/kafka.py`)
  - Topics: `draft.input`, `draft.output`
  - Message schema: `TaskMessage { bill_id, task_type='generate', payload }`

- State Management (`src/common/db.py`)
  - SQLite with one table `articles`

## How to Run (Local)

1) Start Redpanda locally (example):
```
docker run -d --name redpanda -p 19092:9092 -p 9644:9644 \
  docker.redpanda.com/redpandadata/redpanda:latest \
  redpanda start --overprovisioned --smp 1 --memory 1G --reserve-memory 0M \
  --node-id 0 --check=false \
  --kafka-addr PLAINTEXT://0.0.0.0:9092 \
  --advertise-kafka-addr PLAINTEXT://127.0.0.1:19092
```

2) In two terminals:
```
# Terminal A (worker)
python -m src.workers.article_worker

# Terminal B (controller)
python -m src.controller.main
```

3) Outputs:
- `output/articles.json` (10 articles)
- `output/benchmark.log` (total_seconds)
- `data.db` (SQLite)

## How to Run (Docker Compose)

```
docker compose up --build
```
Services:
- `redpanda` (broker, exposed at localhost:9092)
- `worker-article` (KAFKA_BOOTSTRAP=redpanda:9092)
- `controller` (exports results to ./output)

Volumes:
- `./output:/app/output`
- `./data.db:/app/data.db`

## Example Output (truncated)
```json
[
  {
    "bill_id": "H.R.1",
    "bill_title": "One Big Beautiful Bill Act",
    "sponsor_bioguide_id": "A000375",
    "bill_committee_ids": ["HSBU"],
    "article_content": "## One Big Beautiful Bill Act (H.R.1)\n... [Full text](https://www.congress.gov/...)\n"
  }
]
```

## Tests
```
pytest -q
```
- `tests/test_smoke.py` checks bill id parsing and output schema (if `output/articles.json` exists).

## Benchmark
- `output/benchmark.log` will contain a single line like:
```
articles=10 total_seconds=XXX.YY
```

## Notes on Evidence & Links
- Articles must answer the seven questions inside a single narrative and only use Congress.gov evidence.
- Unknown items must be marked `[MISSING:EVIDENCE]`.
- Hyperlinks must be to `https://www.congress.gov` (members, bills, committees).


