FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

COPY requirements.txt pyproject.toml ./
COPY src ./src
RUN pip install -e .

COPY data ./data
COPY config ./config
COPY scripts ./scripts

EXPOSE 8000 8501

# default: the API (override command in compose for the dashboard service)
CMD ["uvicorn", "storeiq.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
