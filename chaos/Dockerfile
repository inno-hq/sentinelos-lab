FROM python:3.12-slim

# Install kubectl
RUN apt-get update && apt-get install -y curl && \
    curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/arm64/kubectl" && \
    install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl && \
    rm kubectl && apt-get clean

WORKDIR /app
COPY engine.py .

# No extra deps needed — just stdlib + subprocess(kubectl)
CMD ["python", "engine.py", "run"]
