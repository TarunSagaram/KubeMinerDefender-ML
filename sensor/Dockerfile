FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends bpftrace && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY agent.py trace.bt ./
CMD ["sleep", "infinity"]
