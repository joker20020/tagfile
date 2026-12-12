FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/tagfile-relay

RUN pip install --no-cache-dir cryptography==51.0.1
COPY src-serpens/tagfile/__init__.py tagfile/
COPY src-serpens/tagfile/sync/identity.py src-serpens/tagfile/sync/relay_wire.py src-serpens/tagfile/sync/relay_server.py tagfile/sync/

USER 10001:10001
EXPOSE 7443/tcp
ENTRYPOINT ["python", "-m", "tagfile.sync.relay_server"]
