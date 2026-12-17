FROM python:3.13-slim AS app

RUN apt-get update \
    && apt-get install -y --no-install-recommends xdelta3 git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# legacy patcher (unlicense) drives x/y legacy builds; pinned so its internals don't move under us
ARG LEGACY_PATCHER_REV=8cd0e892d594d70920edd1a9672b68146553396e
RUN git clone -q https://github.com/cRz-Shadows/Legacy_Patcher /opt/legacy-patcher \
    && git -C /opt/legacy-patcher checkout -q "$LEGACY_PATCHER_REV" \
    && pip install --no-cache-dir py7zr==1.1.3 psutil certifi
ENV PYTHONPATH=/opt/legacy-patcher \
    HACKWATCH_LEGACY_TOOLS=/opt/legacy-tools \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && python -m hackwatch.legacy_driver --prefetch /opt/legacy-tools \
    && chmod -R a+rX /opt/legacy-tools

CMD ["python", "-m", "hackwatch", "--config", "/data/hackwatch/hacks.yaml"]

# docker build --target test . runs the suite inside the real image (xdelta3 included)
FROM app AS test
COPY tests ./tests
COPY hacks.example.yaml ./
RUN pip install --no-cache-dir pytest && python -m pytest -q -p no:cacheprovider

FROM app
