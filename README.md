# Marktwache

Spielgeld-Trading mit Meldungs-Radar. Kein Zugriff auf ein Depot, keine Anlageberatung.

- `radar.py` liest Nachrichten-Feeds, filtert nach festen Regeln, sendet Hinweise über ntfy und misst danach den Kursverlauf.
- `.github/workflows/radar.yml` startet den Radar etwa alle 10 Minuten. Die Ergebnisse liegen im Zweig `daten`.
- `index.html` ist die App.

Nötig ist das Repository Secret `NTFY_TOPIC` mit dem Themennamen aus der ntfy-App.
