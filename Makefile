.PHONY: all run check lint test format icons arrows site gif build clean docs

all: check

run:
	uv run python -m calculon

docs:
	uv run python -m http.server -b 127.0.0.1 -d docs

check: lint test

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest

format:
	uv run ruff format .

icons:
	QT_QPA_PLATFORM=offscreen uv run python scripts/make_icons.py

arrows:
	uv run python -m scripts.make_arrows

site:
	QT_QPA_PLATFORM=offscreen uv run python -m scripts.build_site

gif:
	QT_QPA_PLATFORM=offscreen uv run python -m scripts.make_gif

build:
	uv run python scripts/write_version.py $(TAG)
	uv run pyinstaller calculon.spec --clean --noconfirm

clean:
	rm -rf build dist calculon/_version.py .pytest_cache .ruff_cache
	find . \( -path "./.venv" -o -path "./venv" \) -prune \
		-o -type d -name "__pycache__" -prune -exec rm -rf {} +
