FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl wget git nano procps iputils-ping ca-certificates \
    build-essential nodejs npm zip unzip && rm -rf /var/lib/apt/lists/*
WORKDIR /root
COPY bot.py /opt/bot.py
CMD ["python", "-u", "/opt/bot.py"]
