.PHONY: install test cov lint format typecheck check build docker-build clean

PYTHON ?= python

install:
	$(PYTHON) -m pip install -e ".[dev]"

test:
	pytest

cov:
	pytest --cov=file_warden --cov-report=term-missing --cov-report=html

lint:
	ruff check src tests
	ruff format --check src tests

format:
	ruff check --fix src tests
	ruff format src tests

typecheck:
	mypy src tests

check: lint typecheck cov

build:
	$(PYTHON) -m build

docker-build:
	docker build -t file-warden:latest .

clean:
	rm -rf build dist .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage *.egg-info
