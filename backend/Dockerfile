FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Run as a normal user, not root. The app looks for these folders next to /app (as on the laptop):
# /uploads (residents' photos), /data (house rules, contractor panel) and /eval (AI test set).
# docker-compose.yml mounts them; /uploads and /data (the seed writes the codes file) must be writable.
RUN useradd --create-home appuser && mkdir -p /uploads /data /eval && chown appuser /uploads /data
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
