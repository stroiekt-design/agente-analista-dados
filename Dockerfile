FROM python:3.15-slim
WORKDIR /app
COPY README.md pyproject.toml requirements.txt ./
COPY src ./src
COPY data ./data
RUN pip install --no-cache-dir -e ".[api]" && python data/generate_data.py  # CSV sintético determinístico (seed fixa)
EXPOSE 8000
USER nobody
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"
# Para código não confiável, rode com: --network none --read-only --tmpfs /tmp --cap-drop ALL --memory 512m --pids-limit 128
CMD ["uvicorn", "analista.api:app", "--host", "0.0.0.0", "--port", "8000"]
