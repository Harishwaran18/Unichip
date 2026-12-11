.PHONY: help install dev lint format test cov run clean

help:
	@echo "UniChip targets:"
	@echo "  make install   Install the package (pip install -e .)"
	@echo "  make dev       Install with test/lint extras"
	@echo "  make lint      Ruff lint + format check"
	@echo "  make format    Auto-format with Ruff"
	@echo "  make test      Run the test suite"
	@echo "  make cov       Run tests with coverage"
	@echo "  make run       Run every example design into build/"
	@echo "  make clean     Remove build and cache directories"

install:
	python -m pip install -e .

dev:
	python -m pip install -e ".[dev]"

lint:
	ruff check unichip tests
	ruff format --check unichip tests

format:
	ruff format unichip tests
	ruff check --fix unichip tests

test:
	pytest -q

cov:
	pytest --cov=unichip --cov-report=term-missing

run:
	@for spec in examples/*.yaml; do \
		echo "== $$spec"; \
		unichip run "$$spec" -o "build/$$(basename $$spec .yaml)" || exit 1; \
	done

clean:
	rm -rf build dist .pytest_cache .ruff_cache .coverage htmlcov
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
