# Implementation Notes: Certificate Preview Workflow (AUTO-036)

> Language: ASD-STE100 Simplified Technical English.
> Status: Day 2 complete. Sections marked *To be completed* get their content on Day 3.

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
| 1 | Trigger | A webhook or a JSON file starts the pipeline. | File trigger done. Webhook to do. |
| 2 | Validation | The validator checks all fields. It rejects an event that has errors. | Done |
| 3 | Duplicate check | The pipeline looks for the `event_id` in the state store. It does not process the same event two times. | Done |
| 4 | Enrichment | The pipeline gets the participant record from the mock registry. If the registry fails, the pipeline tries again. It tries a maximum of 3 times. | Done |
| 5 | Eligibility decision | The checker compares the data with the rules. It gives a list of reasons for each failure. | Done |
| 6 | Transformation | The template engine puts the data into the certificate template. The preview has a watermark. | Done |
| 7 | Human approval | A person must approve the preview. Without approval, the pipeline does not send the certificate. | Done |
| 8 | Mock delivery | The delivery connector writes files to `output/outbox/`. It does not use the network. | Done |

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

Day 2 files:

| File | Function |
|---|---|
| `workflow/infra/logger.py` | Writes JSON Lines to `logs/workflow.log`. Removes emails and secrets before it writes. |
| `workflow/infra/state.py` | Keeps the status of each `event_id` in `data/state.json`. |
| `workflow/infra/clock.py` | Gives the current UTC time in one format. |
| `workflow/services/retry.py` | Tries a failed call again. The maximum is 3 attempts. |
| `workflow/services/template_engine.py` | Puts the data into the HTML template. Makes the certificate ID. |
| `workflow/pipeline.py` | Runs the steps from trigger to `PENDING_APPROVAL`. |
| `workflow/approval.py` | Approves or rejects a preview. Sends an approved certificate to the mock delivery connector. |
| `workflow/run.py` | File trigger (command line). |
| `workflow/approve.py` | Approval tool (command line). |
| `mocks/registry.py` | Mock participant registry. It can fail on purpose. |
| `mocks/delivery.py` | Mock delivery. It writes files to `output/outbox/`. |
| `templates/certificate_template.html` | The certificate template. |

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

**D11. The `event_id` can contain only letters, digits, `.`, `_` and `-`. The maximum length is 64 characters.**
The brief requires only a non-empty text.
Reason: The `event_id` becomes part of a file name. A value such as `../../x` can write a file outside the output folder.

**D12. The state store does not keep invalid events.**
Reason: In the workflow diagram, validation comes before the duplicate check. The sender can correct an invalid event. Then the sender can send it again with the same `event_id`.

**D13. The pipeline can process a `FAILED` event again.**
All other statuses stop a second process of the same `event_id`.
Reason: A failure is temporary. A new send of the event is the method to recover it.

**D14. With 3 attempts, the retry waits are 0.5 s and 1 s.**
The brief gives three waits (0.5 s, 1 s, 2 s). But 3 attempts need only two waits.
The formula is `base × 2^(attempt − 1)`. If you set `RETRY_MAX_ATTEMPTS=4`, the third wait is 2 s.

**D15. The retry policy retries only `MockServiceError`.**
Reason: This error is temporary. A different error, for example a validation error or a code error, does not change on a second attempt.

**D16. The template engine escapes all values before it puts them into the HTML.**
Reason: A value such as `<script>` shows as text. It cannot run in a browser.

**D17. The delivered certificate has no watermark.**
The pipeline saves the certificate fields in the state store. After approval, the approval service makes the certificate again from these fields. It uses an empty watermark.
Reason: The final certificate shows the same data that the reviewer approved.

**D18. An unexpected error does not stop the trigger.**
The pipeline sets the status to `FAILED`. It saves the event in `data/dead_letter/`.
Reason: One bad event must not stop the processing of other events.

**D19. The logger is a small custom class. It does not use the Python `logging` module.**
Reason: Each log entry must have the same six fields. A small class makes this easy to read and to test.

**D20. If delivery fails after approval, the status stays `APPROVED`.**
Reason: The reviewer can approve again. The second approval tries the delivery again. A `SENT` event never gets a second delivery.

**D21. The command-line tools write the step log to stderr and the result to stdout.**
The exit code of `workflow.run` is 0 for a processed event. It is 1 for `INVALID` or `FAILED`. It is 2 if the file cannot be read.
Reason: A script can read the result and the exit code. A person can read the step log.

**D22. The redactor uses these rules:**
- It changes an email address to the first letter plus `***@domain`.
- It changes the value after a key name such as `api_key`, `token`, `secret` or `password` to `***REDACTED***`.
- It changes `Bearer` tokens and keys with known prefixes (`sk-`, `ghp_`, and others) to `***REDACTED***`.
- It changes the exact value of `MOCK_API_KEY` to `***REDACTED***`.

## 7. Testing

Run the tests from the `python/` folder:

```powershell
venv\Scripts\activate
pytest -v
```

Day 2 result: 40 unit tests pass.

| Test file | What it checks |
|---|---|
| `tests/test_schema.py` | Each validation rule. A payload that is not a JSON object does not cause a crash. |
| `tests/test_eligibility.py` | Each eligibility rule. The limit values. Rules that come from the configuration. |
| `tests/test_infra.py` | The redaction rules. The log has no raw email or secret. The state store stops duplicates. |
| `tests/test_retry_and_mocks.py` | The retry waits. The maximum number of attempts. The mock connectors. |

Day 2 manual runs: all event files and the approval tool give the expected status. The log has no raw email address.

Acceptance checks:

| No. | Acceptance check | How the prototype shows it | Status |
|---|---|---|---|
| 1 | Normal event gives a populated preview | *To be completed* | To do |
| 2 | Invalid event is rejected safely | *To be completed* | To do |
| 3 | Simulated failure is logged and retried | *To be completed* | To do |
| 4 | No real external action occurs | *To be completed* | To do |
| 5 | Duplicate events are handled as documented | *To be completed* | To do |

## 8. Limits

*To be completed on Day 3.* Known limits after Day 2:

- The state store lock works in one process only. Do not run the file trigger and the webhook at the same time on the same event.
- If the process stops during a run, the event stays at `RECEIVED`. The pipeline then ignores a new send of this event as a duplicate.
- The state store keeps the recipient email address, because the delivery step needs it. The file is local and git does not track it.

## 9. Next steps

*To be completed on Day 3.*
