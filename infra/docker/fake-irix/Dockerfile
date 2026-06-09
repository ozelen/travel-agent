# Fake IRIX provider for local dev — see TA-014.
# Deliberately minimal so the team can extend fixtures without rebuilding.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "pydantic>=2.7,<3"

COPY app.py /app/app.py
COPY fixtures /app/fixtures

EXPOSE 9090
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9090"]
