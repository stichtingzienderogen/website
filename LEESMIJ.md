# Website Stichting Zienderogen

De website van Stichting Zienderogen (stichtingzienderogen.nl).

- **Teksten, reisverslagen en foto's aanpassen:** via het invulscherm op [app.pagescms.org](https://app.pagescms.org). Inloggen met de uitnodiging per e-mail; een handleiding staat in het projectdocument.
- **Hoe het werkt:** elke wijziging wordt hier bewaard. Daarna bouwt GitHub de site opnieuw (map `.github/workflows`) en zet die op de tak `gebouwd`. De webserver haalt die tak op.
- **Opbouw:** `src/projecten` (reisverslagen), `src/nieuws`, `src/paginas`, `src/media` (foto's), `src/_includes` en `src/assets` (opmaak). Instellingen van het invulscherm: `.pages.yml`.

Technisch: Eleventy (statische site) met Pagefind (zoeken). Lokaal bouwen: `npm ci && npm run build`.
