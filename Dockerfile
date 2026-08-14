FROM python:3.12-slim

# ffmpeg est requis par yt-dlp pour fusionner vidéo+audio et extraire le mp3
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

# Render (et la plupart des hébergeurs) injectent la variable PORT au démarrage
CMD ["python", "app.py"]
