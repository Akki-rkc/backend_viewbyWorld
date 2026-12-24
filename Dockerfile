FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV VBW_AI_MODEL_DIR=/app/models
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . ./
RUN python scripts/download_neural_models.py && python manage.py collectstatic --noinput
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate && exec waitress-serve --threads=${WAITRESS_THREADS:-4} --listen=0.0.0.0:${PORT:-8000} config.wsgi:application"]
