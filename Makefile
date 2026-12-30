PYTHON ?= .venv/bin/python
PORT ?= 8000

.PHONY: site serve reader

reader: site serve

site:
	$(PYTHON) -m src.book_pipeline.site

serve:
	$(PYTHON) -m http.server $(PORT) -d docs
