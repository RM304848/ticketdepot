# Ticketdepot as a container for the home server (../homeserver/docker-compose.yml).
# Official slim Python image, exact version: arm64 (Mac mini) and amd64 both exist.
FROM python:3.12.16-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first: this layer is only rebuilt when the lockfile changes.
COPY requirements.lock ./
RUN pip install --no-deps -r requirements.lock

# zugang (login building block, for the Pocket ID gate) and gefuehl (shared design
# package, for the rebuild) as built wheels, exactly these versions; the checksums are
# in vendor/SHA256SUMS and are checked here.
COPY vendor ./vendor
RUN cd vendor && sha256sum -c SHA256SUMS && pip install --no-deps ./zugang-*.whl ./gefuehl-*.whl

# Then the app itself (a plain package, started with `python -m ticketdepot`).
COPY ticketdepot ./ticketdepot
RUN pip check

# Run as an ordinary user, not root.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /daten /home/app/Downloads \
    && chown app:app /daten /home/app/Downloads
USER app

# All data (database, PDFs, delay data cache) lives in /daten, a bind mount.
# The "Downloads" button imports from ~/Downloads, mounted from the inbox folder.
ENV TICKETDEPOT_DATA=/daten \
    TICKETDEPOT_HOST=0.0.0.0

EXPOSE 8790 8791
# Without a login of its own the server listens on 0.0.0.0 only with
# TICKETDEPOT_ONLY_THIS_COMPUTER=1 (compose sets it, with the port on 127.0.0.1 only).
# The same image runs the Pocket ID gate: `python -m ticketdepot.pforte` (port 8791).
# Same port inside and outside: the app checks the Host header including the port.
CMD ["python", "-m", "ticketdepot", "--port", "8790", "--no-open", "--no-tray"]
