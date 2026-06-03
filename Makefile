.PHONY: install api dashboard pipeline test docker demo clean

install:        ## create venv deps (run inside an activated venv)
	pip install -e .

api:            ## run the FastAPI server + autoplay stream
	uvicorn storeiq.api.main:app --host 0.0.0.0 --port 8000

dashboard:      ## run the Streamlit dashboard (API must be up)
	STOREIQ_API_URL=$${STOREIQ_API_URL:-http://localhost:8000} \
	  streamlit run src/storeiq/dashboard/app.py

pipeline:       ## run the streaming pipeline once, print a summary
	python scripts/run_pipeline.py --source synthetic --speed 300 --summary

test:           ## run the test suite
	pytest -q

docker:         ## production-shaped stack (redis + api + dashboard)
	docker compose up --build

clean:
	rm -f data/*.duckdb data/*.duckdb.wal
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
