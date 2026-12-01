# Imagen del Proyecto III: API + dashboard. Construir desde proyecto_ii/:
#   docker build -t tenis-ml .
#   docker run -p 8000:8000 tenis-ml
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY tenis_ml ./tenis_ml
COPY data ./data
COPY reports ./reports
# Se entrena al construir la imagen para que el .joblib coincida con la versión de scikit-learn.
RUN mkdir -p models && python -m tenis_ml.cli train

ENV EXPLAIN_CLIENT=mock
EXPOSE 8000
HEALTHCHECK CMD python -c "import os, urllib.request; urllib.request.urlopen('http://localhost:%s/health' % os.getenv('PORT', '8000'))"
# Render/Railway asignan el puerto en $PORT; en local se usa 8000.
CMD ["sh", "-c", "uvicorn tenis_ml.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
