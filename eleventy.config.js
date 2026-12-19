// Stichting Zienderogen – statische site (Eleventy).
// Inhoud staat in src/ als Markdown-bestanden; de beheerder bewerkt ze via Pages CMS (.pages.yml).
// Foto's in de tekst worden bij het bouwen automatisch verkleind en omgezet naar WebP (eleventy-img).
import imageSize from "image-size";
import { geoNaturalEarth1, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import { readFileSync } from "node:fs";

const WERELD = JSON.parse(readFileSync(new URL("./node_modules/world-atlas/countries-110m.json", import.meta.url)));
const PLAATSEN = JSON.parse(readFileSync(new URL("./src/_data/plaatsen.json", import.meta.url)));
const esc = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");

// Wereldkaart met een stip per bestemming, gemaakt tijdens het bouwen (geen kaartdienst, geen trackers).
function wereldkaart(projecten) {
  const per = {};
  for (const p of projecten) {
    const l = p.data.land;
    if (!PLAATSEN[l]) continue;
    (per[l] ||= []).push({ t: p.data.titel, u: p.url, j: new Date(p.data.datum).getFullYear() });
  }
  const landen = feature(WERELD, WERELD.objects.countries).features.filter((f) => f.properties.name !== "Antarctica");
  const W = 1000, H = 520;
  const proj = geoNaturalEarth1().fitExtent([[0, -40], [W, H + 70]], { type: "FeatureCollection", features: landen });
  const pad = geoPath(proj);
  const bezocht = new Set(Object.keys(per).map((l) => PLAATSEN[l].land).filter(Boolean));
  const vormen = landen.map((f) => `<path d="${pad(f)}"${bezocht.has(f.properties.name) ? ' class="bezocht"' : ""}/>`).join("");
  const stippen = Object.entries(per)
    .sort((a, b) => b[1].length - a[1].length) // grote eerst, kleine erbovenop
    .map(([l, lijst]) => {
      const [x, y] = proj(PLAATSEN[l].xy);
      const r = (3.6 + Math.sqrt(lijst.length) * 1.7).toFixed(1);
      lijst.sort((a, b) => b.j - a.j);
      return `<a class="stip" href="/projecten/?land=${encodeURIComponent(l)}" data-land="${esc(l)}" data-missies='${esc(JSON.stringify(lijst))}' aria-label="${esc(l)}: ${lijst.length} ${lijst.length === 1 ? "missie" : "missies"}"><circle class="halo" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${(+r + 3).toFixed(1)}"/><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r}"/><title>${esc(l)} (${lijst.length})</title></a>`;
    })
    .join("");
  return `<svg class="kaart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Wereldkaart met de bestemmingen van onze missies"><g class="landen">${vormen}</g><g class="stippen">${stippen}</g></svg>`;
}

const UIT = process.env.ZO_UIT || "_site";

const MAANDEN = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"];

export default function (cfg) {
  // "Nog niet publiceren" in het invulscherm: zo'n bericht wordt helemaal overgeslagen.
  cfg.addPreprocessor("concept", "md", (data) => { if (data.concept) return false; });
  cfg.addPassthroughCopy({ "src/assets": "assets" });
  cfg.addPassthroughCopy({ "src/favicon.png": "favicon.png" });
  cfg.addPassthroughCopy({ "src/formulier.php": "formulier.php" });

  cfg.addPassthroughCopy({ "src/media": "media" });
  // Foto's worden getoond zoals ze zijn (de originelen van de stichting). Nieuwe uploads verkleint de bouwstap op GitHub
  // vooraf tot maximaal 2400 pixels breed (zie .github/workflows/bouwen.yml).

  const op = (a, b) => (b.data.datum ?? b.date) - (a.data.datum ?? a.date);
  cfg.addCollection("projecten", (c) => c.getFilteredByGlob("src/projecten/*.md").sort(op));
  cfg.addCollection("nieuws", (c) => c.getFilteredByGlob("src/nieuws/*.md").sort(op));

  cfg.addFilter("datumNL", (d) => {
    const x = new Date(d);
    return isNaN(x) ? "" : `${x.getDate()} ${MAANDEN[x.getMonth()]} ${x.getFullYear()}`;
  });
  cfg.addFilter("maandJaar", (d) => {
    const x = new Date(d);
    return isNaN(x) ? "" : `${MAANDEN[x.getMonth()]} ${x.getFullYear()}`;
  });
  cfg.addFilter("eerste", (arr, n) => (arr || []).slice(0, n));
  cfg.addFilter("jaar", (d) => new Date(d).getFullYear());
  cfg.addFilter("wereldkaart", wereldkaart);
  // YouTube-adres (of alleen de code) naar de videocode
  cfg.addFilter("youtubeId", (u) => {
    const m = String(u || "").match(/(?:v=|youtu\.be\/|embed\/|shorts\/)([A-Za-z0-9_-]{11})/) || String(u || "").match(/^([A-Za-z0-9_-]{11})$/);
    return m ? m[1] : "";
  });
  // Breedte van een foto in pixels (0 als onbekend): een kleine foto wordt nooit opgeblazen tot een grote openingsfoto.
  cfg.addFilter("fotoBreedte", (pad) => {
    try { return imageSize(readFileSync(new URL("./src" + pad, import.meta.url))).width || 0; } catch { return 0; }
  });
  cfg.addFilter("landen", (arr) => [...new Set((arr || []).map((p) => p.data.land).filter(Boolean))].sort((a, b) => a.localeCompare(b, "nl")));
  cfg.addFilter("zelfdeLand", (arr, land, url) => (arr || []).filter((p) => p.data.land === land && p.url !== url));
  cfg.addFilter("aantalFotos", (d) => (d.fotos || []).length + (d.hoofdfoto ? 1 : 0));

  // Foto's uit de tekst (Markdown) netjes tonen: een foto met titel krijgt een onderschrift,
  // meerdere foto's direct onder elkaar worden een fotorij. Zo blijft de tekst in het invulscherm gewone Markdown.
  cfg.addTransform("fotos", function (html) {
    if (!this.page.outputPath || !this.page.outputPath.endsWith(".html")) return html;
    const figuur = (img) => {
      const t = img.match(/\stitle="([^"]*)"/) || img.match(/\salt="([^"]+)"/);
      const kaal = img.replace(/\stitle="[^"]*"/, "");
      return `<figure>${kaal}${t && t[1] ? `<figcaption>${t[1]}</figcaption>` : ""}</figure>`;
    };
    return html.replace(/<p>((?:\s*<img [^>]+>\s*)+)<\/p>/g, (_, binnen) => {
      const imgs = binnen.match(/<img [^>]+>/g);
      return imgs.length > 1 ? `<div class="fotorij">${imgs.map(figuur).join("")}</div>` : figuur(imgs[0]);
    });
  });

  // Cijferregels in een verslag ("1298 oogmetingen") als opvallende cijferblokken tonen.
  cfg.addTransform("cijfers", function (html) {
    if (!this.page.outputPath || !this.page.outputPath.endsWith(".html")) return html;
    return html.replace(/(?:<p><strong>\d[\d.,]*\s[^<]{2,60}<\/strong><\/p>\s*){2,}/g, (blok) => {
      const items = [...blok.matchAll(/<p><strong>(\d[\d.,]*)\s+([^<]+)<\/strong><\/p>/g)]
        .map((m) => `<div class="cijfer"><b>${m[1]}</b><span>${m[2]}</span></div>`).join("");
      return `<div class="cijfers">${items}</div>`;
    });
  });

  return {
    dir: { input: "src", output: UIT, includes: "_includes", data: "_data" },
    markdownTemplateEngine: false,
    htmlTemplateEngine: "njk",
  };
}
