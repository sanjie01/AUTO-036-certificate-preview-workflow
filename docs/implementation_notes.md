# Implementation Notes: Certificate Preview Workflow (AUTO-036)

> Language: ASD-STE100 Simplified Technical English.
> Status: Day 1 complete. Sections marked *To be completed* get their content on Day 2 and Day 3.

## 1. Purpose

This document gives the approach, the tools and the key features of the prototype.
It also gives the design decisions, the limits and the next steps.

The prototype makes a preview of a certificate.
It makes the preview only after it checks the data and the eligibility of the participant.
The prototype is standalone. It does not connect to a real company system.
All external services are mock connectors. No data goes out of the local computer.

## 2. Approach

The prototype is a Python pipeline. Each event goes through a fixed sequence of steps.

```
TRIGGER ──► VALIDATE ──► DUPLICATE CHECK ──► ENRICH (mock registry, with retries)
                │              │                    │
             INVALID        DUPLICATE            FAILED (retries stop → dead-letter)
           (rejected,     (return existing
            logged)        result, logged)
                                                    ▼
                                         ELIGIBILITY DECISION
                                          │               │
                                    NOT_ELIGIBLE       ELIGIBLE
                                    (reasons logged)       ▼
                                                  POPULATE TEMPLATE (preview)
                                                           ▼
                                                  PENDING_APPROVAL  ◄── human reviews
                                                     │         │
                                                 REJECTED   APPROVED
                                                               ▼
                                              MOCK "SEND" (writes to outbox/, no network)
                                                               ▼
                                                             SENT
```

| No. | Step | What the step does | Status |
|---|---|---|---|
| 1 | Trigger | A webhook or a JSON file starts the pipeline. | To do |
| 2 | Validation | The validator checks all fields. It rejects an event that has errors. | Done |
| 3 | Duplicate check | The pipeline looks for the `event_id` in the state store. It does not process the same event two times. | To do |
| 4 | Enrichment | The pipeline gets the participant record from the mock registry. If the registry fails, the pipeline tries again. It tries a maximum of 3 times. | To do |
| 5 | Eligibility decision | The checker compares the data with the rules. It gives a list of reasons for each failure. | Done |
| 6 | Transformation | The template engine puts the data into the certificate template. The preview has a watermark. | To do |
| 7 | Human approval | A person must approve the preview. Without approval, the pipeline does not send the certificate. | To do |
| 8 | Mock delivery | The delivery connector writes files to `output/outbox/`. It does not use the network. | To do |

## 3. Tools

| Tool | Version | Use |
|---|---|---|
| Python | 3.15 (the brief requires 3.11 or higher) | Language for all code |
| Flask | 3.x | Local webhook. It listens on `127.0.0.1` only. |
| pytest | 9.x | Unit tests and acceptance tests |
| Python standard library | — | `json`, `logging`, `string.Template`, `hashlib`, `pathlib`, `dataclasses`, `re` |

The prototype does not use an AI API or a cloud service. Such a call is an external action, and the brief does not permit external actions.

## 4. Code structure

All code is in the `python/` folder. The code has layers. A layer calls only the layer below it.

| Layer | Location | Function |
|---|---|---|
| Entry points | `workflow/run.py`, `workflow/approve.py`, `workflow/server.py` | Receive a trigger. Show or return the result. |
| Orchestrator | `workflow/pipeline.py` | Runs the steps in the correct sequence. Sets the status of the event. |
| Services | `workflow/services/` | Business logic: validation, eligibility, template, retry. |
| Infrastructure | `workflow/infra/` | Logging and the state store. These parts read and write files. |
| Connectors | `mocks/` | Mock external systems: participant registry and delivery. |
| Models | `workflow/models.py` | Typed data objects. All layers use them. |
| Configuration | `workflow/config.py` | Eligibility rules, retry settings and file paths. |

Day 1 files: `models.py`, `config.py`, `services/schema.py`, `services/eligibility.py`, four test events and two unit test files.

## 5. Key features

*To be completed on Day 3.*

## 6. Design decisions

This section gives each decision that the brief does not specify. Each decision has a reason.

**D1. All code is in the `python/` folder.**
Reason: This keeps the code separate from the documents. Run all commands from the `python/` folder.

**D2. The code uses a layered structure, not MVC.**
Reason: MVC (Model-View-Controller) is for applications with a user interface. This prototype is a pipeline. Layers keep each part small and easy to test.

**D3. A `models.py` file contains typed data objects.**
The brief does not include this file. The objects are frozen dataclasses.
Reason: A frozen object cannot change. Thus, one step cannot change data that a different step uses. An incorrect field name causes an error immediately.

**D4. The eligibility rules are in a frozen dataclass, not a dictionary.**
The brief recommends a dictionary.
Reason: The dataclass also keeps all rules in one location. It also gives type hints and default values.

**D5. The validator collects all errors before it stops.**
Reason: The log entry shows all problems of an event at the same time. For example, `invalid.json` gives 3 errors in one result.

**D6. The validator uses strict types.**
A boolean value is not a number. The text `"yes"` is not a boolean value.
Reason: Python reads `true` as the number 1. Without this check, `"score": true` is a valid score of 1.

**D7. The thresholds include the limit values.**
A score of 70 passes. An attendance of 80% passes.
Reason: The brief uses `>=` for the two rules.

**D8. The eligibility checker does not read files or call services.**
The pipeline gets the registry record. Then it gives the record to the checker.
Reason: The checker is easy to test. All retry logic stays in one location.

**D9. The validator gets the current date from a function that you can replace.**
Reason: The test for "completion date not in the future" does not change when the real date changes.

**D10. The test data uses fictional names and `example.com` email addresses.**
Reason: The repository must not contain real personal data.

## 7. Testing

Run the tests from the `python/` folder:

```powershell
venv\Scripts\activate
pytest -v
```

Day 1 result: 22 unit tests pass.

| Test file | What it checks |
|---|---|
| `tests/test_schema.py` | Each validation rule. A payload that is not a JSON object does not cause a crash. |
| `tests/test_eligibility.py` | Each eligibility rule. The limit values. Rules that come from the configuration. |

Acceptance checks:

| No. | Acceptance check | How the prototype shows it | Status |
|---|---|---|---|
| 1 | Normal event gives a populated preview | *To be completed* | To do |
| 2 | Invalid event is rejected safely | *To be completed* | To do |
| 3 | Simulated failure is logged and retried | *To be completed* | To do |
| 4 | No real external action occurs | *To be completed* | To do |
| 5 | Duplicate events are handled as documented | *To be completed* | To do |

## 8. Limits

*To be completed on Day 3.*

## 9. Next steps

*To be completed on Day 3.*
