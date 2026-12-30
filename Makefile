PYTHON ?= .venv/bin/python
PORT ?= 8000

.PHONY: site serve reader

reader: site serve

site:
	$(PYTHON) -m src.book_pipeline.site

# Local server: the site plus the API of practice mode (needs the Azure keys in .env).
serve:
	$(PYTHON) -m src.practice.server --port $(PORT)
