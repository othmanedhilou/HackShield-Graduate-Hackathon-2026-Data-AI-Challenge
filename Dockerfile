# VeriClaim : image legere (pipeline + API + interface web), sans le modele de vision.
# Sans best.pt, les photos reelles sont marquees "non analysees" et envoyees en revue humaine ;
# les dessins SVG des cas officiels sont lus par leur legende.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
