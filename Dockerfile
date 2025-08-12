FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \ 
    wget gnupg ca-certificates fonts-liberation libnss3 libxkbcommon0 libasound2 \ 
    libgbm1 libgtk-3-0 libx11-xcb1 xvfb && \ 
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && \ 
    python -m playwright install firefox

COPY . /app

CMD ["python", "start.py"]
