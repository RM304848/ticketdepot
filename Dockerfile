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

EXPOSE 8790
# Same port inside and outside: the app checks the Host header including the port.
CMD ["python", "-m", "ticketdepot", "--port", "8790", "--no-open", "--no-tray"]
