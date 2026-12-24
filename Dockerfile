# syntax=docker/dockerfile:1
ARG PYTHON_VERSION=3.11.6
FROM python:${PYTHON_VERSION}-slim

ENV PYTHONUNBUFFERED=1

ARG UID=10001
RUN adduser \
    --disabled-password \
    --gecos "" \
    --home "/home/appuser" \
    --shell "/sbin/nologin" \
    --uid "${UID}" \
    appuser

# Install system dependencies needed for PyAudio and building packages
RUN apt-get update && apt-get install -y \
    build-essential \
    gcc \
    python3-dev \
    portaudio19-dev \
    libffi-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /home/appuser

COPY requirements.txt .

# Install Python dependencies globally (without --user)
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Create and set ownership for .cache directory
RUN mkdir -p /home/appuser/.cache
RUN chown -R appuser:appuser /home/appuser/.cache

# Switch to appuser for running the app
USER appuser

#TODO Modify port number
EXPOSE 8036

ENTRYPOINT ["python", "main.py", "start"]
