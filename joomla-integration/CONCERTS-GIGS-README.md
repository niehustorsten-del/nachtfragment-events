# Konzerte & Gigs – gemeinsame Joomla-Einbindung

Die Joomla-Seite **https://nachtfragment.de/index.php/konzerte-gigs** ist der zentrale Einstieg für sämtliche Nachtfragment-Veranstaltungen. Konzerttermine und internationale Dark-Music-Szene-Events werden in einer gemeinsamen Übersicht dargestellt.

## Joomla-Code
- `joomla-integration/concerts-gigs.html` – vollständiger HTML-/CSS-/JavaScript-Block für den Joomla-Beitrag.
- Die Einbindung lädt drei Datenquellen:
  - `data/concert_candidates.json` – Konzert- und Gig-Funde
  - `data/scene_events.json` – redaktionell freigegebene internationale Szene-Events
  - `data/scene_event_candidates.json` – internationale Recherchekandidaten

## Einbau / Aktualisierung
Den vollständigen Inhalt von `concerts-gigs.html` in den bestehenden Joomla-Beitrag **Konzerte & Gigs** übernehmen. Der Beitrag bleibt die einzige öffentliche Seite für diesen Bereich. Eine separate Szene-Events-Seite wird nicht mehr verwendet.

## Anzeige und redaktionelle Sicherheit
- Alle freigegebenen Einträge erscheinen gemeinsam.
- Ungeprüfte Konzert- und Szenefunde sind standardmäßig ausgeblendet.
- Über die Checkbox können Recherchefunde ausdrücklich eingeblendet werden; sie sind als ungeprüft markiert.
- Vergangene und ungültige Datumsangaben werden nicht angezeigt.
- Die Einbindung verändert keine Daten und greift nicht in die redaktionelle Freigabe ein.
- Die bestehende Konzertsuche und der Zeitraumfilter gelten für beide Bereiche.

Vor Ticketkauf und Anreise bitte immer die verlinkte Künstler-, Veranstalter- oder Venue-Seite prüfen.
