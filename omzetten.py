#!/usr/bin/env python3
"""Zet de pdf-reisverslagen en -nieuwsbrieven van Stichting Zienderogen om naar Markdown-pagina's met foto's.

Gebruik: python3 omzetten.py INVENTARIS PDFMAP WPJSON UITMAP
- INVENTARIS: inventaris.txt (slug|titel|datum|categorieën|pdfpad)
- PDFMAP: map met de gedownloade pdf's
- WPJSON: posts.json uit de WordPress-API (voor berichten zonder pdf en voor tekst die al op de pagina stond)
- UITMAP: de src-map van de site (schrijft projecten/, nieuws/ en media/)

Per pdf: tekstblokken en foto's in leesvolgorde, kop- en voetregels weg, koppen herkend aan de lettergrootte,
fotobijschriften ("FOTO: ...") bij de foto gezet. Pdf's zonder tekst (alleen afbeeldingen) gaan door OCR (tesseract, nld).
"""
import collections, hashlib, math, html, io, json, os, re, subprocess, sys, unicodedata
import pymupdf
from PIL import Image

INV, PDFMAP, WPJSON, UIT = sys.argv[1:5]
REGIO = {"17": "Afrika", "18": "Azië", "19": "Europa", "20": "Zuid-Amerika"}
MAX_PX = 3000          # originele foto's (de site maakt zelf kleinere versies voor elk scherm)
MIN_PX = 160           # kleiner = logo of icoon
LANDNAAM = {"Oeganda": "Oeganda", "Uganda": "Oeganda", "Mauretanië": "Mauritanië", "Zuid": "Zuid-Afrika"}

def land_uit_titel(t):
    t = re.sub(r"\s*\(.*?\)|\s*\d{4}(-\d{4})?.*$", "", t).strip()
    return LANDNAAM.get(t, t)

def schoon(t):
    t = unicodedata.normalize("NFC", t).replace("\u00ad", "").replace("\ufffd", "")
    t = re.sub(r"[ \t\u00a0]+", " ", t)
    return t.strip()

def md_escape(t):
    return re.sub(r"^(\d+)\. ", r"\1\\. ", t)   # "1298. ..." niet als lijst laten lezen

# ---- foto's ----
alle_hashes = collections.Counter()

def foto_bytes(doc, xref):
    try:
        pix = pymupdf.Pixmap(doc, xref)
        if pix.alpha or pix.colorspace is None or pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        im = Image.open(io.BytesIO(pix.tobytes("png")))
    except Exception:
        try:
            im = Image.open(io.BytesIO(doc.extract_image(xref)["image"]))
        except Exception:
            return None
    return im

def bewaar(im, pad):
    im = im.convert("RGB")
    if max(im.size) > MAX_PX:
        im.thumbnail((MAX_PX, MAX_PX), Image.LANCZOS)
    im.save(pad, "JPEG", quality=90, optimize=False, progressive=True)

# ---- tekst ----
def regels_van(doc):
    """Alle items per pagina: ('tekst', y, x, grootte, vet, cursief, tekst) of ('foto', y, x, xref, w, h)."""
    paginas = []
    for p in doc:
        items = []
        d = p.get_text("dict")
        for b in d["blocks"]:
            if b["type"] != 0:
                continue
            spans = [s for l in b["lines"] for s in l["spans"] if s["text"].strip()]
            if not spans:
                continue
            tekst = " ".join(schoon(" ".join(s["text"] for s in l["spans"])) for l in b["lines"])
            tekst = re.sub(r"(\w)- ([a-zà-ÿ])", r"\1\2", schoon(tekst))
            groot = max(s["size"] for s in spans)
            vet = all(s["flags"] & 16 or "Bold" in s["font"] for s in spans)
            cursief = all(s["flags"] & 2 or "Italic" in s["font"] for s in spans)
            items.append(["tekst", b["bbox"][1], b["bbox"][0], groot, vet, cursief, tekst, b["bbox"][3]])
        for info in p.get_image_info(xrefs=True):
            x = info.get("xref") or 0
            bb = info["bbox"]
            if x and (bb[2] - bb[0]) > 40 and (bb[3] - bb[1]) > 40:
                t = info.get("transform") or (1, 0, 0, 1, 0, 0)
                hoek = round(math.degrees(math.atan2(t[1], t[0])) / 90) * 90 % 360
                items.append(["foto", bb[1], bb[0], x, info["width"], info["height"], bb[3], hoek])
        items.sort(key=lambda i: (round(i[1] / 6), i[2]))
        paginas.append((p.rect.height, items))
    return paginas

def kop_voet(paginas):
    """Tekst die op meerdere pagina's op (bijna) dezelfde plek staat = kop- of voetregel."""
    tel = collections.Counter()
    for h, items in paginas:
        for i in items:
            if i[0] == "tekst" and (i[1] < 0.1 * h or i[1] > 0.88 * h):
                tel[re.sub(r"\d+", "#", i[6].lower())] += 1
    return {k for k, v in tel.items() if v >= 2 and len(paginas) >= 2}

def ocr(doc):
    uit = []
    for p in doc:
        pix = p.get_pixmap(dpi=200)
        r = subprocess.run(["tesseract", "-", "-", "-l", "nld", "--psm", "3"], input=pix.tobytes("png"), capture_output=True)
        uit.append(r.stdout.decode("utf-8", "ignore"))
    return uit

def ocr_markdown(teksten):
    alinea, uit = [], []
    for t in teksten:
        for r in t.splitlines() + [""]:
            r = schoon(r)
            if not r:
                if alinea:
                    s = re.sub(r"(\w)- ([a-zà-ÿ])", r"\1\2", " ".join(alinea))
                    if len(re.findall(r"[A-Za-zÀ-ÿ]{2,}", s)) >= 3:
                        uit.append(md_escape(s))
                    alinea = []
            else:
                alinea.append(r)
    return uit

def zet_om(slug, titel, pad, mediamap, webmap):
    doc = pymupdf.open(pad)
    paginas = regels_van(doc)
    tekens = sum(len(i[6]) for _, items in paginas for i in items if i[0] == "tekst")
    os.makedirs(mediamap, exist_ok=True)
    fotos, blokken, gezien = [], [], set()
    n = 0

    def foto(xref, w, h, hoek=0):
        nonlocal n
        if w < MIN_PX or h < MIN_PX or w / h > 3.2 or h / w > 3.2:
            return None
        im = foto_bytes(doc, xref)
        if im is None:
            return None
        if hoek:
            im = im.rotate(-hoek, expand=True)
        hs = hashlib.md5(im.tobytes()).hexdigest()
        if hs in gezien or alle_hashes[hs] >= 3:
            return None
        gezien.add(hs)
        alle_hashes[hs] += 1
        n += 1
        naam = f"{n:02d}.jpg"
        bewaar(im, os.path.join(mediamap, naam))
        return f"{webmap}/{naam}"

    if tekens < 200:   # alleen afbeeldingen: OCR + de grote foto's eruit halen
        for p in doc:
            for img in p.get_images(full=True):
                u = foto(img[0], img[2], img[3])
                if u:
                    fotos.append(u)
        tekst = ocr_markdown(ocr(doc))
        return tekst, fotos, True

    weg = kop_voet(paginas)
    grootste = max((i[3] for _, items in paginas for i in items if i[0] == "tekst"), default=12)
    gewoon = collections.Counter(round(i[3]) for _, items in paginas for i in items if i[0] == "tekst").most_common(1)[0][0]
    titel_gehad = False
    wachtende_foto = None
    BIJ = re.compile(r"[〔\[(]?\s*foto\s*:\s*(.+?)\s*[〕\])]?", re.I)
    bij_foto = {}
    for h, items in paginas:
        fotos_p = [i for i in items if i[0] == "foto"]
        for i in list(items):
            if i[0] != "tekst":
                continue
            m = BIJ.fullmatch(i[6])
            klein_cursief = i[5] and i[3] < gewoon and len(i[6]) < 160
            if not (m or klein_cursief) or not fotos_p:
                continue
            afstand = lambda f: 0 if f[1] - 5 <= i[1] <= f[6] + 5 else min(abs(i[1] - f[6]), abs(i[7] - f[1]))
            f = min(fotos_p, key=afstand)
            if afstand(f) < 80 and id(f) not in bij_foto:
                bij_foto[id(f)] = m.group(1) if m else i[6]
                items.remove(i)
    for h, items in paginas:
        for i in items:
            if i[0] == "foto":
                u = foto(i[3], i[4], i[5], i[7])
                if u:
                    blokken.append(["foto", u, bij_foto.get(id(i), "")])
                    wachtende_foto = blokken[-1]
                continue
            _, y, x, groot, vet, cursief, t, _y1 = i
            if re.match(r"stichting zienderogen\s*[|•]", t.lower()):
                continue
            if re.sub(r"\d+", "#", t.lower()) in weg or re.fullmatch(r"(pagina\s*)?\d+(\s*van\s*\d+)?", t.lower()):
                continue
            m = re.fullmatch(r"[〔\[(]?\s*foto\s*:\s*(.+?)\s*[〕\])]?", t, re.I)
            if m or (cursief and groot < gewoon and len(t) < 160 and wachtende_foto and not wachtende_foto[2]):
                bijschrift = m.group(1) if m else t
                doel = wachtende_foto if wachtende_foto and not wachtende_foto[2] else None
                if doel is None:   # bijschrift staat boven de foto: aan de volgende foto hangen
                    blokken.append(["bijschrift", bijschrift])
                else:
                    doel[2] = bijschrift
                continue
            if not titel_gehad and groot >= grootste - 0.5:
                titel_gehad = True
                continue
            if t[:1].isdigit() and len(t) < 80:
                blokken.append(["vet", t])
            elif groot >= gewoon + 4 or (vet and groot >= gewoon + 2 and len(t) < 80):
                blokken.append(["kop", t])
            elif vet and len(t) < 120:
                blokken.append(["vet", t])
            else:
                blokken.append(["tekst", t])
            wachtende_foto = None

    # losse bijschriften boven een foto koppelen
    uit = []
    for j, b in enumerate(blokken):
        if b[0] == "bijschrift":
            volgende = next((c for c in blokken[j + 1:j + 3] if c[0] == "foto" and not c[2]), None)
            if volgende:
                volgende[2] = b[1]
            continue
        uit.append(b)
    return uit, fotos, False

def naar_markdown(blokken):
    regels = []
    for b in blokken:
        if b[0] == "kop":
            regels.append(f"## {b[1].rstrip(':')}")
        elif b[0] == "vet":
            regels.append(f"**{b[1]}**")
        elif b[0] == "tekst":
            regels.append(md_escape(b[1]))
        elif b[0] == "foto":
            onder = (b[2] or "").replace('"', "”").replace("]", "")
            regels.append(f'![{onder}]({b[1]} "{onder}")' if onder else f"![]({b[1]})")
    # opeenvolgende foto's in een fotorij
    rij = []
    for r in regels:
        if r.startswith("![") and rij and rij[-1].startswith("!["):
            rij.append(rij.pop() + "\n" + r)   # foto's direct onder elkaar = fotorij
        else:
            rij.append(r)
    regels = rij
    # tekstblokken die midden in een zin zijn afgebroken samenvoegen
    samen = []
    for r in regels:
        if samen and not samen[-1].startswith(("#", "!", "**")) and not r.startswith(("#", "!", "**")) \
                and samen[-1] and samen[-1][-1] not in ".!?:;”\"')…" and (r[:1].islower() or r[:1].isdigit() or len(samen[-1]) > 40):
            samen[-1] += " " + r
        else:
            samen.append(r)
    return "\n\n".join(samen)

def zinnen_herstellen(md):
    """Alinea's die midden in een zin zijn afgebroken (pdf-regels, paginagrenzen) weer aan elkaar zetten."""
    uit = []
    for a in (x.strip() for x in md.split("\n\n")):
        if not a:
            continue
        gewoon = lambda t: not t.startswith(("#", "!", "**", "- ", "<", "|"))
        if uit and gewoon(uit[-1]) and gewoon(a) and uit[-1][-1] not in ".!?:;”\"')…" \
                and (a[:1].islower() or a[:1].isdigit() or len(uit[-1]) > 40):
            uit[-1] += " " + a
        else:
            uit.append(a)
    return "\n\n".join(uit)


def html_naar_md(h):
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", h)
    h = re.sub(r"(?is)<h[1-6][^>]*>(.*?)</h[1-6]>", lambda m: "\n\n## " + re.sub("<[^>]+>", "", m.group(1)).strip() + "\n\n", h)
    h = re.sub(r"(?is)<(strong|b)>(.*?)</\1>", r"**\2**", h)
    h = re.sub(r"(?is)<(em|i)>(.*?)</\1>", r"*\2*", h)
    h = re.sub(r'(?is)<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', r"[\2](\1)", h)
    h = re.sub(r"(?is)<li[^>]*>", "\n- ", h)
    h = re.sub(r"(?is)<br\s*/?>", "\n", h)
    h = re.sub(r"(?is)</(p|div|ul|ol|li)>", "\n\n", h)
    h = re.sub(r"<[^>]+>", "", h)
    h = html.unescape(h)
    h = "\n\n".join(schoon(a) for a in re.split(r"\n\s*\n", h)
                     if schoon(a) and ".pdf" not in a.lower() and not re.fullmatch(r"\[?Download(en)?\]?.*", schoon(a)))
    h = re.sub(r"\*\*\s*\*\*", "", h)
    return h

def yaml_str(s):
    return json.dumps(s, ensure_ascii=False)

def samenvatting_uit(md):
    for a in md.split("\n\n"):
        a = re.sub(r"[*#<].*?$", "", a) if a.startswith(("<", "#")) else a.replace("**", "")
        a = a.strip()
        if len(a) > 60:
            zinnen = re.split(r"(?<=[.!?])\s+", a)
            s = ""
            for z in zinnen:
                if len(s) + len(z) > 200:
                    break
                s += (" " if s else "") + z
            return (s or a[:197].rsplit(" ", 1)[0] + "…").strip()
    return ""

def main():
    posts = {p["slug"]: p for p in json.load(open(WPJSON, encoding="utf-8"))}
    rapport = []
    for r in open(INV, encoding="utf-8"):
        r = r.strip()
        if not r:
            continue
        slug, titel, datum, cats, pdf = (r.split("|") + [""] * 5)[:5]
        cats = cats.split("/")
        nieuws = "6" in cats
        regio = next((REGIO[c] for c in cats if c in REGIO), "")
        soort = "nieuws" if nieuws else "projecten"
        mediamap = os.path.join(UIT, "media", slug)
        webmap = f"/media/{slug}"
        jaar = re.search(r"(19|20)\d\d", titel)
        if not nieuws and jaar:
            datum = f"{jaar.group(0)}-01-01" if (datum.startswith(("2024-07", "2024-06")) or datum[:4] != jaar.group(0)) else datum
        wp = posts.get(slug, {})
        wp_md = html_naar_md(wp.get("content", {}).get("rendered", "")) if wp else ""
        fotos, ocr_gebruikt, body = [], False, ""
        if pdf and os.path.exists(os.path.join(PDFMAP, os.path.basename(pdf))):
            blokken, fotos, ocr_gebruikt = zet_om(slug, titel, os.path.join(PDFMAP, os.path.basename(pdf)), mediamap, webmap)
            body = "\n\n".join(blokken) if ocr_gebruikt else naar_markdown(blokken)
            # korte tekst die al op de WordPress-pagina stond, bovenaan houden (als hij niet al in de pdf zit)
            wp_md = "\n\n".join(a for a in wp_md.split("\n\n") if a.strip().lower() != titel.lower())
            vlak = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())
            stukjes = [vlak(wp_md)[k:k + 30] for k in (5, len(vlak(wp_md)) // 2, max(0, len(vlak(wp_md)) - 40))]
            if wp_md and len(wp_md) > 120 and not any(x and x in vlak(body) for x in stukjes):
                body = wp_md + "\n\n" + body
        else:
            body = wp_md
        # hoofdfoto: de eerste foto
        m = re.search(r'!\[([^\]]*)\]\((\S+?)(?: "[^"]*")?\)\n?', body)
        hoofdfoto, hoofdtekst = "", ""
        if m:
            hoofdfoto, hoofdtekst = m.group(2), m.group(1)
            body = body.replace(m.group(0), "", 1).strip()
        elif fotos:
            hoofdfoto, fotos = fotos[0], fotos[1:]
        body = zinnen_herstellen(body)
        fm = ["---", f"titel: {yaml_str(titel)}"]
        if not nieuws:
            fm.append(f"land: {yaml_str("Moldavië" if "moldavie" in slug else land_uit_titel(titel))}")
            if regio:
                fm.append(f"regio: {yaml_str(regio)}")
        fm.append(f"datum: {datum}")
        fm.append(f"samenvatting: {yaml_str(samenvatting_uit(body))}")
        if hoofdfoto:
            fm.append(f"hoofdfoto: {hoofdfoto}")
            if hoofdtekst:
                fm.append(f"hoofdfoto_tekst: {yaml_str(hoofdtekst)}")
        if fotos:
            fm.append("fotos:")
            fm += [f"  - foto: {f}" for f in fotos]
        if pdf:
            fm.append(f"oud_pdf: {pdf}")
        fm.append("---")
        os.makedirs(os.path.join(UIT, soort), exist_ok=True)
        with open(os.path.join(UIT, soort, f"{slug}.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(fm) + "\n\n" + body.strip() + "\n")
        if os.path.isdir(mediamap) and not os.listdir(mediamap):
            os.rmdir(mediamap)
        rapport.append(f"{slug}\t{soort}\t{len(body.split())} woorden\t{len(os.listdir(mediamap)) if os.path.isdir(mediamap) else 0} foto's\t{'OCR' if ocr_gebruikt else ''}")
    print("\n".join(rapport))

main()
