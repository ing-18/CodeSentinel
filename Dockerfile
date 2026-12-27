FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY codesentinel ./codesentinel
COPY benchmarks ./benchmarks

RUN pip install --no-cache-dir .

ENTRYPOINT ["python", "-m", "codesentinel.cli"]
