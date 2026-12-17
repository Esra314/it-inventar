# IT-Inventar – Testanwendung (Workload für die Swarm-Testumgebung)
FROM python:3.13-slim

# Nicht als root laufen (Least Privilege)
RUN useradd --create-home --uid 1000 app
WORKDIR /app

# Abhängigkeiten zuerst kopieren → Docker-Cache wird bei Codeänderungen genutzt
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ .
USER app

EXPOSE 5000

# Gesundheitsprüfung: /health prüft auch die Datenbankverbindung
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:5000/health', timeout=4).status == 200 else 1)"

# Gunicorn: produktionsfähiger Webserver statt Flask-Entwicklungsserver
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "app:app"]
