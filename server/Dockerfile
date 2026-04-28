FROM python:3.9-slim

LABEL description="UI Diff Tool - Visual Regression Testing Service"

RUN apt-get update && apt-get install -y --no-install-recommends \
    libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 \
    libcups2 libdrm2 libxkbcommon0 libxcomposite1 \
    libxdamage1 libxfixes3 libxrandr2 libgbm1 \
    libpango-1.0-0 libcairo2 libasound2 libatspi2.0-0 \
    libdbus-1-3 libx11-xcb1 libxcb1 libxext6 libx11-6 \
    fonts-noto-cjk fonts-noto-color-emoji \
    libgl1-mesa-glx libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN playwright install chromium

COPY . .

RUN mkdir -p /app/data /app/screenshots

EXPOSE 8080

CMD ["python", "main.py"]
