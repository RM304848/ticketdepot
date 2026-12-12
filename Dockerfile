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

# zugang (login building block, Pocket ID on the home server), gefuehl (shared design
# package, for the rebuild) and melden (Web-Push, home server only) as built wheels,
# exactly these versions; the checksums are in vendor/SHA256SUMS and are checked here.
COPY vendor ./vendor
RUN cd vendor && sha256sum -c SHA256SUMS && pip install --no-deps ./melden-*.whl ./zugang-*.whl ./gefuehl-*.whl

# Then the app itself (a plain package, started with `python -m ticketdepot`).
COPY ticketdepot ./ticketdepot
RUN pip check

# Run as an ordinary user, not root.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /daten /home/app/Downloads \
    && chown app:app /daten /home/app/Downloads
USER app

# All data (database, PDFs, delay data cache, zugang's sessions) lives in /daten, a
# bind mount. Many PDFs at once: `docker compose exec ticketdepot python -m ticketdepot
# --import <folder>`; the page has no "Downloads" button on the home server.
ENV TICKETDEPOT_DATA=/daten \
    TICKETDEPOT_HOST=0.0.0.0

EXPOSE 8790
# On 0.0.0.0 the server starts only with a login (TICKETDEPOT_LOGIN=pocket-id and the
# client settings, see ticketdepot/web/anmeldung.py) or, without one, with
# TICKETDEPOT_ONLY_THIS_COMPUTER=1 and the port published on 127.0.0.1 only.
# Same port inside and outside: the app checks the Host header including the port.
CMD ["python", "-m", "ticketdepot", "--port", "8790", "--no-open", "--no-tray"]
