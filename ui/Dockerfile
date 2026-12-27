# Small image for the Streamlit chat UI only.
# The API needs torch and many parsers; the UI needs 4 packages.
FROM python:3.11-slim-bookworm

WORKDIR /app

RUN pip install --no-cache-dir \
    streamlit==1.58.0 \
    requests==2.33.1 \
    logfire==4.32.1 \
    python-dotenv==1.2.2

COPY ui/ ./ui/
# The Evaluation page reads the saved report, so the image needs that one file.
COPY evals/report.json ./evals/report.json
COPY .streamlit/ ./.streamlit/

RUN useradd -m appuser && chown -R appuser /app
USER appuser

EXPOSE 8501

CMD ["sh", "-c", "streamlit run ui/app.py --server.port ${PORT:-8501} --server.address 0.0.0.0"]
