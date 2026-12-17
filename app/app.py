"""
IT-Inventar – einfache Testanwendung für die Docker-Swarm-Testumgebung.

Verwaltet Mitarbeiter, Geräte (PC-ID) und WLAN-Netze in einer PostgreSQL-Datenbank.
Die Anwendung ist zustandslos (keine lokalen Daten), damit sie mit mehreren
Replikaten hinter dem Swarm-Routing-Mesh laufen kann.

Hinweis: KI-gestützt erstellt (Claude, Anthropic). Dient nur als Workload für die
Infrastruktur und ist nicht Bestandteil der Projektleistung.
"""
import os
import socket
import time

import psycopg
from flask import Flask, redirect, render_template, request, url_for

app = Flask(__name__)


# ---------------------------------------------------------------------------
# Konfiguration über Umgebungsvariablen
# ---------------------------------------------------------------------------
DB_HOST = os.environ.get("DB_HOST", "haproxy")
DB_PORT = int(os.environ.get("DB_PORT", "5432"))
DB_NAME = os.environ.get("DB_NAME", "inventar")
DB_USER = os.environ.get("DB_USER", "postgres")
SEED_DEMO = os.environ.get("SEED_DEMO", "false").lower() == "true"


def db_password():
    """Passwort aus Docker Secret (DB_PASSWORD_FILE) oder Umgebungsvariable lesen."""
    path = os.environ.get("DB_PASSWORD_FILE")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()  # strip(): Zeilenumbruch am Ende entfernen
    return os.environ.get("DB_PASSWORD", "")


def connect(dbname=None):
    """Neue Verbindung pro Anfrage.

    Wichtig für Hochverfügbarkeit: Nach einem Failover leitet HAProxy die nächste
    neue Verbindung automatisch zum neuen Primary.
    """
    return psycopg.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=dbname or DB_NAME,
        user=DB_USER,
        password=db_password(),
        connect_timeout=5,
    )


# ---------------------------------------------------------------------------
# Datenbank vorbereiten (beim Start)
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS mitarbeiter (
    id         SERIAL PRIMARY KEY,
    vorname    VARCHAR(50)  NOT NULL,
    nachname   VARCHAR(50)  NOT NULL,
    abteilung  VARCHAR(50)
);

CREATE TABLE IF NOT EXISTS wlan_netze (
    id          SERIAL PRIMARY KEY,
    ssid        VARCHAR(32) NOT NULL UNIQUE,
    vlan_id     INTEGER     CHECK (vlan_id BETWEEN 1 AND 4094),
    sicherheit  VARCHAR(30) NOT NULL,
    beschreibung VARCHAR(100)
);

CREATE TABLE IF NOT EXISTS geraete (
    id              SERIAL PRIMARY KEY,
    pc_id           VARCHAR(20)  NOT NULL UNIQUE,
    geraetename     VARCHAR(50)  NOT NULL,
    typ             VARCHAR(20)  NOT NULL,
    standort        VARCHAR(50),
    mitarbeiter_id  INTEGER REFERENCES mitarbeiter(id) ON DELETE SET NULL,
    wlan_id         INTEGER REFERENCES wlan_netze(id)  ON DELETE SET NULL
);
"""

DEMO_DATEN = """
INSERT INTO mitarbeiter (vorname, nachname, abteilung) VALUES
  ('Anna', 'Muster', 'Verwaltung'),
  ('Ben', 'Beispiel', 'IT'),
  ('Clara', 'Test', 'Vertrieb');
INSERT INTO wlan_netze (ssid, vlan_id, sicherheit, beschreibung) VALUES
  ('FIRMA-INTERN', 10, 'WPA3-Enterprise', 'Mitarbeiternetz'),
  ('FIRMA-GAST',   30, 'WPA2-Personal',   'Gästenetz, getrennt');
INSERT INTO geraete (pc_id, geraetename, typ, standort, mitarbeiter_id, wlan_id) VALUES
  ('PC-0001', 'NB-VERW-01', 'Notebook', 'Raum 1.01', 1, 1),
  ('PC-0002', 'PC-IT-01',   'Desktop',  'Raum 2.04', 2, 1),
  ('PC-0003', 'NB-VERT-01', 'Notebook', 'Raum 1.12', NULL, 1);
"""


def datenbank_vorbereiten(versuche=30):
    """Datenbank und Tabellen anlegen. Wartet, bis die Datenbank erreichbar ist."""
    for versuch in range(1, versuche + 1):
        try:
            # 1) Datenbank anlegen, falls sie fehlt (über die Standard-DB "postgres")
            with connect("postgres") as conn:
                conn.autocommit = True
                vorhanden = conn.execute(
                    "SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,)
                ).fetchone()
                if not vorhanden:
                    try:
                        conn.execute(f'CREATE DATABASE "{DB_NAME}"')
                    except psycopg.errors.DuplicateDatabase:
                        pass  # ein anderes Replikat war schneller

            # 2) Tabellen anlegen – Advisory Lock verhindert, dass mehrere
            #    Replikate gleichzeitig dasselbe Schema anlegen
            with connect() as conn:
                conn.execute("SELECT pg_advisory_lock(4711)")
                conn.execute(SCHEMA)
                if SEED_DEMO:
                    leer = conn.execute("SELECT count(*) FROM mitarbeiter").fetchone()[0] == 0
                    if leer:
                        conn.execute(DEMO_DATEN)
                conn.commit()
                conn.execute("SELECT pg_advisory_unlock(4711)")
            print("Datenbank bereit.", flush=True)
            return
        except psycopg.OperationalError as fehler:
            print(f"Datenbank nicht erreichbar (Versuch {versuch}): {fehler}", flush=True)
            time.sleep(2)
    raise SystemExit("Datenbank nach mehreren Versuchen nicht erreichbar.")


# ---------------------------------------------------------------------------
# Hilfsfunktion für die Anzeige
# ---------------------------------------------------------------------------
@app.context_processor
def container_info():
    # Zeigt, welches Replikat (Container) die Seite ausgeliefert hat
    return {"container": socket.gethostname()}


# ---------------------------------------------------------------------------
# Seiten
# ---------------------------------------------------------------------------
@app.route("/")
def start():
    with connect() as conn:
        zahlen = {
            "mitarbeiter": conn.execute("SELECT count(*) FROM mitarbeiter").fetchone()[0],
            "geraete": conn.execute("SELECT count(*) FROM geraete").fetchone()[0],
            "wlan": conn.execute("SELECT count(*) FROM wlan_netze").fetchone()[0],
        }
    return render_template("start.html", zahlen=zahlen)


# --- Mitarbeiter -------------------------------------------------------------
@app.route("/mitarbeiter", methods=["GET", "POST"])
def mitarbeiter():
    with connect() as conn:
        if request.method == "POST":
            conn.execute(
                "INSERT INTO mitarbeiter (vorname, nachname, abteilung) VALUES (%s, %s, %s)",
                (request.form["vorname"], request.form["nachname"], request.form.get("abteilung")),
            )
            return redirect(url_for("mitarbeiter"))
        liste = conn.execute(
            "SELECT id, vorname, nachname, abteilung FROM mitarbeiter ORDER BY nachname"
        ).fetchall()
    return render_template("mitarbeiter.html", liste=liste)


@app.post("/mitarbeiter/<int:mid>/loeschen")
def mitarbeiter_loeschen(mid):
    with connect() as conn:
        conn.execute("DELETE FROM mitarbeiter WHERE id = %s", (mid,))
    return redirect(url_for("mitarbeiter"))


# --- WLAN-Netze --------------------------------------------------------------
@app.route("/wlan", methods=["GET", "POST"])
def wlan():
    fehler = None
    with connect() as conn:
        if request.method == "POST":
            try:
                conn.execute(
                    "INSERT INTO wlan_netze (ssid, vlan_id, sicherheit, beschreibung) "
                    "VALUES (%s, %s, %s, %s)",
                    (
                        request.form["ssid"],
                        request.form.get("vlan_id") or None,
                        request.form["sicherheit"],
                        request.form.get("beschreibung"),
                    ),
                )
                return redirect(url_for("wlan"))
            except psycopg.errors.UniqueViolation:
                conn.rollback()
                fehler = "Diese SSID existiert bereits."
            except psycopg.errors.CheckViolation:
                conn.rollback()
                fehler = "VLAN-ID muss zwischen 1 und 4094 liegen."
        liste = conn.execute(
            "SELECT id, ssid, vlan_id, sicherheit, beschreibung FROM wlan_netze ORDER BY ssid"
        ).fetchall()
    return render_template("wlan.html", liste=liste, fehler=fehler)


@app.post("/wlan/<int:wid>/loeschen")
def wlan_loeschen(wid):
    with connect() as conn:
        conn.execute("DELETE FROM wlan_netze WHERE id = %s", (wid,))
    return redirect(url_for("wlan"))


# --- Geräte ------------------------------------------------------------------
@app.route("/geraete", methods=["GET", "POST"])
def geraete():
    fehler = None
    with connect() as conn:
        if request.method == "POST":
            try:
                conn.execute(
                    "INSERT INTO geraete (pc_id, geraetename, typ, standort, mitarbeiter_id, wlan_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (
                        request.form["pc_id"],
                        request.form["geraetename"],
                        request.form["typ"],
                        request.form.get("standort"),
                        request.form.get("mitarbeiter_id") or None,
                        request.form.get("wlan_id") or None,
                    ),
                )
                return redirect(url_for("geraete"))
            except psycopg.errors.UniqueViolation:
                conn.rollback()
                fehler = "Diese PC-ID existiert bereits."

        # JOIN: Gerät + zugewiesener Mitarbeiter + WLAN-Netz in einer Liste
        liste = conn.execute(
            """
            SELECT g.id, g.pc_id, g.geraetename, g.typ, g.standort,
                   m.vorname || ' ' || m.nachname AS mitarbeiter,
                   w.ssid
            FROM geraete g
            LEFT JOIN mitarbeiter m ON m.id = g.mitarbeiter_id
            LEFT JOIN wlan_netze  w ON w.id = g.wlan_id
            ORDER BY g.pc_id
            """
        ).fetchall()
        personen = conn.execute(
            "SELECT id, vorname || ' ' || nachname FROM mitarbeiter ORDER BY nachname"
        ).fetchall()
        netze = conn.execute("SELECT id, ssid FROM wlan_netze ORDER BY ssid").fetchall()
    return render_template(
        "geraete.html", liste=liste, personen=personen, netze=netze, fehler=fehler
    )


@app.post("/geraete/<int:gid>/loeschen")
def geraet_loeschen(gid):
    with connect() as conn:
        conn.execute("DELETE FROM geraete WHERE id = %s", (gid,))
    return redirect(url_for("geraete"))


# ---------------------------------------------------------------------------
# Verständliche Meldung, wenn die Datenbank kurz nicht erreichbar ist
# (z. B. während eines Failovers)
# ---------------------------------------------------------------------------
@app.errorhandler(psycopg.OperationalError)
def datenbank_nicht_erreichbar(fehler):
    return (
        "<h1>Datenbank vorübergehend nicht erreichbar</h1>"
        "<p>Bitte in einigen Sekunden neu laden.</p>"
        f"<p><small>Container: {socket.gethostname()}</small></p>",
        503,
    )


# ---------------------------------------------------------------------------
# Healthcheck für Docker/Swarm
# ---------------------------------------------------------------------------
@app.route("/health")
def health():
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok", "container": socket.gethostname()}, 200
    except psycopg.Error as fehler:
        return {"status": "fehler", "detail": str(fehler)}, 503


# Beim Import (auch unter Gunicorn) einmal die Datenbank vorbereiten
if os.environ.get("SKIP_DB_INIT", "false").lower() != "true":
    datenbank_vorbereiten()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
