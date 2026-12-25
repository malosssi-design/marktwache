# Marktwache

Spielgeld-Trading mit Meldungs-Radar. Kein Zugriff auf ein Depot, keine Anlageberatung.

- `radar.py` liest Nachrichten-Feeds, filtert nach festen Regeln, sendet Hinweise über ntfy und misst danach den Kursverlauf.
- `.github/workflows/radar.yml` startet den Radar mehrmals pro Stunde. Die Ergebnisse liegen im Zweig `daten`.
- `markt.py` berechnet die aktuelle Lage je Markt und prüft die Einschätzungen nach 7 Tagen nach.
- `index.html` ist die App, `trader.html` das alte Regel-Labor.

Nötig ist das Repository Secret `NTFY_TOPIC` mit dem Themennamen aus der ntfy-App.
