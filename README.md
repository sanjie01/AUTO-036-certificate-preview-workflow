# Certificate Preview Workflow (Assessment AUTO-036)

A standalone Python prototype that checks a certificate request, decides whether the participant is
eligible, fills a mock certificate template as a watermarked **preview**, and waits for a **human
approval** before a mock "send". Every external system is a mock: nothing leaves your computer.

```
TRIGGER ─► VALIDATE ─► DEDUPE ─► ENRICH (mock registry, 3 attempts) ─► ELIGIBILITY ─► PREVIEW
 (file or     │          │              │                                  │             │
  webhook)  INVALID   DUPLICATE       FAILED → dead-letter            NOT_ELIGIBLE  PENDING_APPROVAL
                                                                                    │          │
                                                                                 REJECTED   APPROVED
                                                                                               │
                                                                     MOCK SEND (files in outbox/) ─► SENT
```

| Requirement | Where |
|---|---|
| Explicit trigger | `workflow/run.py` (file) and `workflow/server.py` (webhook on `127.0.0.1:5000`) |
| Validation | `workflow/services/schema.py` |
| Decision + transformation | `workflow/services/eligibility.py`, `workflow/services/template_engine.py` |
| Logged output | `logs/workflow.log` (JSON Lines, emails and secrets redacted) |
| Mock connectors | `mocks/registry.py`, `mocks/delivery.py` |
| Bounded retries | `workflow/services/retry.py` (3 attempts, exponential backoff) |
| Human approval before external action | `workflow/approval.py`, `workflow/approve.py` |

Implementation notes (approach, tools, design decisions): [docs/implementation_notes.md](docs/implementation_notes.md)

## Live prototype (GitHub Codespaces)

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/sanjie01/AUTO-036-certificate-preview-workflow?quickstart=1)

**Live prototype link:** <https://codespaces.new/sanjie01/AUTO-036-certificate-preview-workflow?quickstart=1>

You can run the prototype in your browser with nothing to install. You need a GitHub account, and the
Codespace uses that account's free monthly Codespaces hours.

1. Click the badge, then **Create codespace**. The first start takes about 1–2 minutes, while it
   installs Flask and pytest.
2. In the terminal at the bottom, run the guided tour:
   ```bash
   cd python
   bash demo.sh                  # pauses after each step; press Enter to continue
   DEMO_NO_PAUSE=1 bash demo.sh  # or run every step without pausing
   ```
   The tour runs each acceptance check in order: valid event → approval → invalid event → not eligible
   → registry outage and recovery → duplicates → outbox contents → the full test suite (82 tests).
3. To view a certificate, find `python/output/previews/evt-001.html` (watermarked preview) or
   `python/output/outbox/evt-001.html` (approved final) in the Explorer, then right-click it and choose
   **Show Preview**.
4. Optional: try the webhook. Run `python -m workflow.server` in one terminal. In a second terminal, run:
   ```bash
   cd python
   curl -s -X POST http://127.0.0.1:5000/webhook/certificate-request \
        -H "Content-Type: application/json" -d @test_events/valid.json
   ```

The Codespace is a private Linux machine for the person who opens it. The webhook still binds to
`127.0.0.1`, and port 5000 stays private. The run makes no real external calls (no email, no outside API).
The other commands in this README also work in the Codespace. Use the bash forms, not PowerShell.

## Setup

Requires Python 3.11+. All commands run from the `python/` folder.

**Windows (PowerShell)**
```powershell
cd python
py -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # optional: fake settings for the demo
```

**macOS / Linux**
```bash
cd python
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## Run

### 1. File / manual trigger
```powershell
python -m workflow.run test_events/valid.json
```
The step log is printed to stderr and the result to stdout as JSON:
```json
{ "event_id": "evt-001", "status": "PENDING_APPROVAL", "certificate_id": "CERT-9EB19F7160",
  "preview_path": "output/previews/evt-001.html", "duplicate": false, ... }
```
Open `output/previews/evt-001.html` in a browser to see the watermarked preview.
Exit code: `0` processed, `1` INVALID or FAILED, `2` could not start (file not readable or invalid
configuration, e.g. `RETRY_MAX_ATTEMPTS=abc`). A file saved with a UTF-8 BOM (Windows tools) is accepted.

### 2. Webhook trigger
```powershell
python -m workflow.server       # listens on http://127.0.0.1:5000 only
```
In a second terminal:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5000/webhook/certificate-request `
  -ContentType "application/json" -InFile test_events/valid.json
```
(macOS/Linux: `curl -X POST -H "Content-Type: application/json" --data @test_events/valid.json http://127.0.0.1:5000/webhook/certificate-request`)

| Result | HTTP code |
|---|---|
| `PENDING_APPROVAL` (new) | 202 |
| `INVALID` | 400 |
| `FAILED` (retries exhausted) | 503 |
| `NOT_ELIGIBLE`, or any duplicate | 200 |
| Wrong path / wrong method / body over 64 KB | 404 / 405 / 413, as JSON, logged as `TRIGGER / REJECTED` |

### 3. Human approval
```powershell
python -m workflow.approve --list
python -m workflow.approve evt-001 --approve --reviewer "Intern"
python -m workflow.approve evt-001 --reject --reviewer "Intern" --reason "Name misspelled"
```
Only an approved event reaches the delivery connector, which writes `output/outbox/<event_id>.html`
(final certificate, no watermark) and `<event_id>.json` (the "email" it would have sent). It never
opens a network connection.

### 4. Simulate a registry outage
```powershell
$env:MOCK_REGISTRY_FAIL_TIMES=3; python -m workflow.run test_events/failure.json   # FAILED, dead-lettered
$env:MOCK_REGISTRY_FAIL_TIMES=2; python -m workflow.run test_events/failure.json   # recovers on attempt 3
Remove-Item Env:MOCK_REGISTRY_FAIL_TIMES
```
(macOS/Linux: `MOCK_REGISTRY_FAIL_TIMES=3 python -m workflow.run test_events/failure.json`)

### 5. Reset the demo
Runtime files are created in `python/logs/`, `python/output/` and `python/data/`. Delete those
three folders to start fresh.

## Tests
```powershell
pytest -v
```
82 tests: 40 unit tests, 22 acceptance tests and 20 regression tests (`tests/test_regressions.py`,
one group per bug found by manual exploratory testing). Tests use temporary folders and no retry delay.

## Acceptance checks

Each check has an automated test in `tests/test_acceptance.py` and a log entry that proves it.

| # | Check | Tests | Manual demo | Log entry that proves it |
|---|---|---|---|---|
| 1 | Normal event → populated preview | `test_ac1_*` | `python -m workflow.run test_events/valid.json` | `TRANSFORM / PREVIEW_CREATED`, then `APPROVAL / PENDING_APPROVAL` |
| 2 | Invalid event → rejected safely | `test_ac2_*` | `python -m workflow.run test_events/invalid.json` | `VALIDATE / INVALID` with `3 error(s): ...`; no preview file |
| 3 | Simulated failure → logged, bounded retries | `test_ac3_*` | see "Simulate a registry outage" | `ENRICH / ATTEMPT_FAILED` with `attempt` 1, 2, 3, then `ENRICH / FAILED`; file in `data/dead_letter/` |
| 4 | No real external action | `test_ac4_*` | approve an event, then look in `output/outbox/` | `DELIVER / SENT`: "written to mock outbox (no network)" |
| 5 | Duplicate events handled as documented | `test_ac5_*` | run `valid.json` twice | `DEDUPE / DUPLICATE_IGNORED` |

How check 4 is proven: the tests replace Python's socket functions with ones that fail the test if
called, then run the full flow up to delivery (file trigger and webhook). A second test scans the
source for network/email libraries (`smtplib`, `requests`, `urllib.request`, ...). A third checks the
server binds to `127.0.0.1`.

## Duplicate events (idempotency)

The state store `data/state.json` keeps one record per `event_id`.

- An event whose `event_id` is already stored is **not processed again**. The workflow logs
  `DUPLICATE_IGNORED` and returns the stored status and certificate ID, with `"duplicate": true`.
- The `certificate_id` is derived from the `event_id` (`CERT-` + first 10 hex characters of
  SHA-256), so the same event always gets the same ID.
- Approving an event that is already `SENT` is logged as `DUPLICATE_IGNORED`. It is never delivered twice.
- **Exceptions:**
  - `INVALID` events are not stored, so the sender can correct the event and resend it with the same `event_id`.
  - `FAILED` events (retries exhausted) can be resent. This is how an event is recovered after an outage.

## Logging and secrets

`logs/workflow.log` holds one JSON object per line:
```json
{"timestamp": "2026-12-13T11:57:11Z", "event_id": "evt-001", "step": "ENRICH", "status": "ATTEMPT_FAILED",
 "message": "MockServiceError: registry unavailable (simulated failure on call 1); retrying in 0.5s", "attempt": 1}
```
Before a line is written, emails become `a***@example.com`, and key/token values (`api_key=...`,
`Bearer ...`, `sk-...`, the value of `MOCK_API_KEY`) become `***REDACTED***`. Secrets come from `.env`,
which git ignores. Only `.env.example` is committed.

## Configuration

| Setting | Where | Default |
|---|---|---|
| Eligibility thresholds | `workflow/config.py` → `EligibilityRules` | score ≥ 70, attendance ≥ 80, assessments passed, active in registry |
| `RETRY_MAX_ATTEMPTS` | `.env` / environment | 3 |
| `RETRY_BASE_DELAY` | `.env` / environment | 0.5 (s); waits are 0.5 s, 1 s, 2 s, ... |
| `MOCK_REGISTRY_FAIL_TIMES` | `.env` / environment | 0 |
| `MOCK_API_KEY` | `.env` | fake value, used only to prove redaction |

## Project structure
```
python/
├── workflow/
│   ├── models.py            typed data objects + Status enum
│   ├── config.py            thresholds, retry settings, paths, .env loader
│   ├── services/            pure logic: schema, eligibility, template_engine, retry
│   ├── infra/               logger (redaction), state store, clock
│   ├── pipeline.py          orchestrator: trigger → PENDING_APPROVAL
│   ├── approval.py          approve / reject → mock delivery
│   ├── run.py               file trigger (CLI)
│   ├── approve.py           approval CLI
│   └── server.py            webhook trigger (Flask, 127.0.0.1)
├── mocks/                   registry.py, delivery.py, errors.py
├── templates/               certificate_template.html
├── test_events/             valid, invalid, not_eligible, failure
└── tests/                   unit tests + test_acceptance.py
docs/implementation_notes.md
```

All names and emails in the test data are fictional (`example.com`).
