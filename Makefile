.PHONY: install install-js demo demo-all test eval eval-slice report clean

PYTHON ?= python3
PIP ?= $(PYTHON) -m pip

install:
	$(PIP) install -e ".[dev]"
	$(MAKE) install-js

install-js:
	npm install

demo:
	HEADROOM_OFFLINE=1 HEADROOM_BEACON=off HEADROOM_TELEMETRY=off \
		$(PYTHON) scripts/run_demo.py --only-verified --report-out artifacts/results/REPORT.md

demo-all:
	HEADROOM_OFFLINE=1 HEADROOM_BEACON=off HEADROOM_TELEMETRY=off \
		$(PYTHON) scripts/run_demo.py --report-out artifacts/results/REPORT.md

test:
	HEADROOM_OFFLINE=1 $(PYTHON) -m pytest

eval:
	npx promptfoo eval -c promptfooconfig.yaml --no-cache

eval-slice:
	npx promptfoo eval -c promptfooconfig.yaml --filter-pattern 'case-0[12]' --no-cache

report:
	$(PYTHON) scripts/report.py --out artifacts/results/REPORT.md

clean:
	rm -rf artifacts/results/*.json artifacts/results/REPORT.md artifacts/langfuse_traces/*.jsonl \
		benchmark/snapshots/pallets-click/.code-review-graph .pytest_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
