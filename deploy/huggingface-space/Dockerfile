FROM python:3.13-slim

RUN useradd --create-home --uid 1000 user
USER user

ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    QQ_API_CORS_ORIGINS=https://exergyfactor.com,https://www.exergyfactor.com \
    QQ_API_REQUIRE_KEY=0 \
    QQ_MCP_HTTP_ENABLED=0 \
    EXERGY_LEDGER_DB=/home/user/app/data/exergy_ledger.sqlite \
    ADVISOR_MODEL=meta/muse-ember-1.1:free

WORKDIR /home/user/app

RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir \
      "quantity-and-quality[api,mcp,fluids]==0.14.1" \
      "exergy-ledger==0.4.3" \
      "exergy-imperative==0.11.0" \
      "information-physics==0.2.1" \
      "httpx>=0.27.0" \
      "pypdf>=5.0.0" \
      "pypdfium2>=4.30.0" \
      "Pillow>=10.4.0" \
      "python-docx>=1.1.0" \
      "openpyxl>=3.1.0" \
      "python-pptx>=1.0.0" \
      "fpdf2>=2.8.0" \
    && python -c "from exergy_ledger.db_cache import download_published_db; download_published_db(dest='/home/user/app/data/exergy_ledger.sqlite')"

COPY --chown=user app.py advisor_standard_tools.py advisor_pdf_vision.py advisor_file_tools.py advisor_economics_engine.py advisor_environmental_engine.py advisor_policy_engine.py advisor_tools.py advisor_agent.py advisor_router.py /home/user/app/

EXPOSE 7860 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '7860') + '/v1/health', timeout=4)"]

CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips '*'"]
