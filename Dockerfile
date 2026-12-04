# The demo in a container, for anybody who has Docker and wants to install nothing else.
#
#   docker build -t receipts-demo .
#   docker run --rm --network none receipts-demo            the demo
#   docker run --rm --network none receipts-demo --all      every check that needs no node, about a quarter of an hour
#
# The build fetches Debian's packages, the coincurve package from PyPI and the checker's crates from crates.io.
# A run needs no network, and --network none holds it to that.
FROM debian:trixie-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates python3 python3-venv cargo g++ \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /receipts
COPY . .
RUN sh try.sh --build
ENTRYPOINT ["sh", "try.sh"]
