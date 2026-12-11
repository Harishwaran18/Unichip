# Reproducible UniChip environment with the open-source EDA toolchain.
#
#   docker build -t unichip:dev .
#   docker run --rm -v "$PWD:/work" -w /work unichip:dev run examples/pwm_led.yaml -o build/demo
#
# Add CadQuery (STEP/STL kernel, ~300 MB) with:
#   docker build --build-arg WITH_CADQUERY=1 -t unichip:full .
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        python3-venv \
        build-essential \
        git \
        ca-certificates \
        verilator \
        iverilog \
        yosys \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/unichip
COPY pyproject.toml README.md LICENSE ./
COPY unichip ./unichip
RUN python3 -m pip install --break-system-packages --no-cache-dir -e ".[dev]"

ARG WITH_CADQUERY=0
RUN if [ "$WITH_CADQUERY" = "1" ]; then \
        python3 -m pip install --break-system-packages --no-cache-dir "cadquery>=2.4"; \
    fi

COPY . .

ENTRYPOINT ["unichip"]
CMD ["doctor"]
