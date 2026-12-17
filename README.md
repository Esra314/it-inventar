# IT-Inventar – Testanwendung

Einfache Webanwendung zur Verwaltung von **Geräten (PC-ID)**, **Mitarbeitern** und
**WLAN-Netzen**. Sie dient ausschließlich als **Workload (Testanwendung)** für die
Docker-Swarm-Testumgebung mit hochverfügbarer PostgreSQL-Datenbank.

> **Hinweis:** Die Anwendung wurde KI-gestützt erstellt (Claude, Anthropic) und ist
> **nicht Bestandteil der Projektleistung**. Sie enthält nur Testdaten. WLAN-Passwörter
> werden bewusst nicht gespeichert.

## Aufbau
| Bestandteil | Beschreibung |
|---|---|
| `app/app.py` | Flask-Anwendung (Seiten, Datenbankzugriff, Healthcheck `/health`) |
| `app/templates/` | HTML-Seiten (einfaches Layout) |
| `Dockerfile` | Image auf Basis `python:3.13-slim`, läuft als Nicht-root-Benutzer, Gunicorn |
| `stack-ausschnitt.yml` | Dienst-Definition für die bestehende `docker-stack.yml` |

Datenbanktabellen (werden beim ersten Start automatisch angelegt):
- `mitarbeiter` (id, vorname, nachname, abteilung)
- `wlan_netze` (id, ssid, vlan_id, sicherheit, beschreibung)
- `geraete` (id, pc_id, geraetename, typ, standort, mitarbeiter_id → mitarbeiter, wlan_id → wlan_netze)

## Konfiguration (Umgebungsvariablen)
| Variable | Standard | Bedeutung |
|---|---|---|
| `DB_HOST` | `haproxy` | Datenbank-Host (HAProxy → aktueller Primary) |
| `DB_PORT` | `5432` | Port |
| `DB_NAME` | `inventar` | Datenbank, wird bei Bedarf angelegt |
| `DB_USER` | `postgres` | Benutzer |
| `DB_PASSWORD_FILE` | – | Pfad zum Docker Secret (z. B. `/run/secrets/DB_PASSWORD`) |
| `SEED_DEMO` | `false` | `true` = Testdaten einfügen, wenn die Tabellen leer sind |

## Verhalten bei Hochverfügbarkeit
- **Neue Datenbankverbindung pro Anfrage:** Nach einem Patroni-Failover leitet HAProxy
  die nächste Verbindung automatisch zum neuen Primary – kein Neustart der App nötig.
- Während des Failovers zeigt die App kurz „Datenbank vorübergehend nicht erreichbar“ (HTTP 503).
- Die Fußzeile zeigt den **Container**, der die Seite ausgeliefert hat → Lastverteilung
  des Routing Mesh sichtbar.
- `/health` prüft App **und** Datenbank (für Docker-HEALTHCHECK).

## Bauen und veröffentlichen (auf ubuntu1)
```bash
docker build -t akesra/it-inventar:1.0 .
docker push akesra/it-inventar:1.0
```

## Bereitstellen
Dienst aus `stack-ausschnitt.yml` in die `docker-stack.yml` einfügen, dann:
```bash
docker stack deploy -c docker-stack.yml gymnasium-ha
```
Aufruf: `http://<Knoten-IP>:8000`
