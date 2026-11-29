# Wonderflow / Deep Zoom on Cloud Run. Build: gcloud builds submit --tag <image> (see deploy/gcp.sh).
# Stage 1: the React app (web/dist)
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# Stage 2: the stdlib Python server + GCP storage client libraries
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HOST=0.0.0.0 PORT=8080 TRUST_PROXY=1 \
    DEEPZOOM_NO_BROWSER=1 DEEPZOOM_VOICE=browser STORAGE=gcp
WORKDIR /app
COPY requirements-cloud.txt ./
RUN pip install --no-cache-dir -r requirements-cloud.txt
COPY deepzoom.py explainer.py exprcheck.py schemas.py verification.py storage.py storage_gcp.py flows.py svgsafe.py ./
COPY data/ ./data/
COPY --from=web /web/dist ./web/dist
# deepzoom_cache/ is written next to the code; fonts/ is not shipped (licence) and /fonts/... answers 404
RUN useradd --system --uid 10001 --no-create-home app \
    && mkdir -p deepzoom_cache deepzoom_data && chown -R app:app /app
USER app
EXPOSE 8080
CMD ["python", "-u", "deepzoom.py"]
