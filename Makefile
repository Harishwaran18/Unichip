.PHONY: help install dev lint format test cov run bench docker clean

help:
	@echo "UniChip targets:"
	@echo "  make install   Install the package (pip install -e .)"
	@echo "  make dev       Install with test/lint extras"
	@echo "  make lint      Ruff lint + format check"
	@echo "  make format    Auto-format with Ruff"
	@echo "  make test      Run the test suite"
	@echo "  make cov       Run tests with coverage"
	@echo "  make run       Run every example design into build/"
	@echo "  make bench     Run examples and write benchmarks/results.md"
	@echo "  make docker    Build the container with the open EDA toolchain"
	@echo "  make clean     Remove build and cache directories"

install:
	python -m pip install -e .

dev:
	python -m pip install -e ".[dev]"

lint:
	ruff check unichip tests scripts
	ruff format --check unichip tests scripts

format:
	ruff format unichip tests scripts
	ruff check --fix unichip tests scripts

test:
	pytest -q

cov:
	pytest --cov=unichip --cov-report=term-missing

run:
	@for spec in examples/*.yaml; do \
		echo "== $$spec"; \
		unichip run "$$spec" -o "build/$$(basename $$spec .yaml)" || exit 1; \
	done

bench:
	python3 scripts/benchmark.py

docker:
	docker build -t unichip:dev .

clean:
	rm -rf build dist .pytest_cache .ruff_cache .coverage htmlcov
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
