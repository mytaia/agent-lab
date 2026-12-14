FROM python:3.12-slim
ARG SERVICE
WORKDIR /lab
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WORKSPACE=/workspace
COPY apps/${SERVICE}/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && mkdir /workspace && chown 10001 /workspace
RUN if [ "$SERVICE" = worker ]; then pip install --no-cache-dir -c /tmp/requirements.txt a2a-sdk==1.4.1; fi
COPY packages packages
COPY apps/${SERVICE} apps/${SERVICE}
USER 10001
