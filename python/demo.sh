#!/usr/bin/env bash
# One-command tour of the prototype: runs each acceptance check in order.
#   bash python/demo.sh                    (pauses between steps)
#   DEMO_NO_PAUSE=1 bash python/demo.sh    (runs straight through)
# It starts from empty runtime folders (logs/, output/, data/) so results are repeatable.
set -u
cd "$(dirname "$0")"

pause() { if [ "${DEMO_NO_PAUSE:-0}" != "1" ]; then read -r -p "  Press Enter to continue..." _; fi; }
title() { printf '\n\033[1;34m=== %s ===\033[0m\n' "$1"; }

title "Reset runtime folders"
rm -rf logs output data
echo "logs/, output/ and data/ removed"

title "AC1  A valid event gives a preview"
python -m workflow.run test_events/valid.json
pause

title "Human approval gate: list, then approve"
python -m workflow.approve --list
python -m workflow.approve evt-001 --approve --reviewer "Assessor"
pause

title "AC2  An invalid event is rejected safely"
python -m workflow.run test_events/invalid.json
pause

title "Decision: a valid event that is not eligible (score 55)"
python -m workflow.run test_events/not_eligible.json
pause

title "AC3  Registry outage: 3 failed attempts, then dead-letter"
MOCK_REGISTRY_FAIL_TIMES=3 python -m workflow.run test_events/failure.json
ls data/dead_letter
pause

title "AC3  Recovery: the same event again, 2 failures, then success"
MOCK_REGISTRY_FAIL_TIMES=2 python -m workflow.run test_events/failure.json
pause

title "AC5  Duplicate event and duplicate approval"
python -m workflow.run test_events/valid.json
python -m workflow.approve evt-001 --approve --reviewer "Assessor"
pause

title "AC4  Delivery wrote local files only (no network)"
ls output/outbox
cat output/outbox/evt-001.json
echo
pause

title "Automated tests (unit, acceptance, regression)"
python -m pytest -q

title "Done"
echo "Full log:        python/logs/workflow.log"
echo "Preview:         python/output/previews/evt-001.html  (watermark)"
echo "Final:           python/output/outbox/evt-001.html    (no watermark)"
echo "To view an HTML file: right-click it in the Explorer > 'Show Preview'."
