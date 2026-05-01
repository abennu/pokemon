HOST ?= 127.0.0.1
PORT ?= 8000
VENV_PYTHON := .venv/bin/python
PYTHON ?= $(if $(wildcard $(VENV_PYTHON)),$(VENV_PYTHON),python3)

.PHONY: run

run:
	$(PYTHON) -m uvicorn app.main:app --reload --host $(HOST) --port $(PORT)
