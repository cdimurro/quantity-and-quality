# syntax=docker/dockerfile:1
FROM python:3.13-slim

ARG ADVISOR_BUILD_ID=""
ARG ADVISOR_LOCAL_WHEELS=0

RUN useradd --create-home --uid 1000 user && install -d -o user -g user /home/user/app
USER user

ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    QQ_API_CORS_ORIGINS=https://exergyfactor.com,https://www.exergyfactor.com \
    QQ_API_REQUIRE_KEY=0 \
    QQ_MCP_HTTP_ENABLED=0 \
    EXERGY_LEDGER_DB=/home/user/app/data/exergy_ledger.sqlite \
    ADVISOR_BUILD_ID=${ADVISOR_BUILD_ID} \
    ADVISOR_MODEL=meta/muse-ember-1.1

WORKDIR /home/user/app

RUN --mount=type=bind,target=/release \
    if [ "$ADVISOR_LOCAL_WHEELS" = "1" ]; then \
      python -m pip install --no-cache-dir --no-index --no-deps \
        /release/wheelhouse/quantity_and_quality-0.15.1-py3-none-any.whl \
        /release/wheelhouse/exergy_ledger-0.5.1-py3-none-any.whl \
        /release/wheelhouse/exergy_imperative-0.12.1-py3-none-any.whl \
        /release/wheelhouse/information_physics-1.1.1-py3-none-any.whl \
        /release/wheelhouse/exergy_lab-0.5.0-py3-none-any.whl || exit 1; \
    fi \
    && python -m pip install --no-cache-dir \
      "quantity-and-quality[api,fluids]==0.15.1" \
      "exergy-ledger==0.5.1" \
      "exergy-imperative==0.12.1" \
      "information-physics==1.1.1" \
      "exergy-lab==0.5.0" \
      "httpx>=0.27.0" \
      "pypdf>=5.0.0" \
      "pypdfium2>=4.30.0" \
      "Pillow>=10.4.0" \
      "python-docx>=1.1.0" \
      "openpyxl>=3.1.0" \
      "python-pptx>=1.0.0" \
      "fpdf2==2.9.0"

COPY --chown=user app.py advisor_security.py advisor_standard_tools.py advisor_pdf_vision.py advisor_pdf_export.py advisor_file_tools.py advisor_economics_engine.py advisor_environmental_engine.py advisor_policy_engine.py advisor_tools.py advisor_agent.py advisor_router.py advisor_release.py /home/user/app/
COPY --chown=user fonts/ /home/user/app/fonts/

RUN python -c "import os; from pathlib import Path; from advisor_release import LEDGER_DATA_VERSION, inspect_ledger; from exergy_ledger.db_cache import download_published_db; dest = Path(os.environ['EXERGY_LEDGER_DB']); download_published_db(dest=dest, version=LEDGER_DATA_VERSION); assert inspect_ledger(dest)['verified'], 'Ledger release data failed verification'"

EXPOSE 7860 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '7860') + '/v1/health', timeout=4)"]

CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
