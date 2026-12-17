"""Gera o site estático em public/ a partir de src/.

Corre com: python3 scripts/build.py

- src/content/<pt|en>.json: todos os textos de cada língua (menu, rodapé, páginas, 404).
  Os textos são HTML de confiança: podem ter <a>, <strong>, <span class="accent">, <br>.
- src/layout.html: esqueleto da página; o resto sai dos componentes abaixo.

Cada página é uma cabeça (hero ou page) seguida de secções. Cada secção tem um "type"
(cards, ticks, projects, steps, services, split, facts, ficha, features, stats, narracao, faq, prose, text, cta) e,
se tiver "label", leva uma etiqueta numerada (01), (02)… pela ordem em que aparece. Uma secção com
"hidden": true fica nos conteúdos mas não sai no HTML nem conta para a numeração.

As imagens são <picture> com AVIF e WebP (#34): larguras e sizes em src/images/images.json, proporção
da imagem-mestre em src/images/, ficheiros gerados por scripts/images.py. O alt vem dos conteúdos.
A pixel art ("pixel_art" no images.json) vai só em WebP sem perdas.

SEO técnico: cada página leva um JSON-LD (Organization, WebSite e, conforme a página, BreadcrumbList,
CreativeWork, a app do caso e FAQPage) feito com os dados de site.organization e das páginas, e o sitemap.xml leva em cada <url> o
<lastmod> da última alteração da página no git.
"""
import hashlib
import json
import re
import shutil
import struct
import subprocess
from datetime import date
from functools import lru_cache
from html import escape, unescape
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SRC = BASE / "src"
OUT = BASE / "public"
SITE = "https://thr33.xyz"

# nome da página → (URL PT, URL EN)
ROUTES = {
    "inicio": ("/", "/en/"),
    "sobre": ("/sobre/", "/en/about/"),
    "servicos": ("/servicos/", "/en/services/"),
    "produtos": ("/produtos/", "/en/products/"),
    "contacto": ("/contacto/", "/en/contact/"),
    "privacidade": ("/privacidade/", "/en/privacy/"),
    "termos": ("/termos/", "/en/terms/"),
    "cookies": ("/cookies/", "/en/cookies/"),
    "get-it-vac": ("/produtos/get-it-vac/", "/en/products/get-it-vac/"),
    "obidos": ("/produtos/obidos/", "/en/products/obidos/"),
}

NAV = ["servicos", "produtos", "sobre", "contacto"]
# Subpáginas: o item do menu da secção-mãe fica marcado com aria-current="true".
PARENT = {"get-it-vac": "produtos", "obidos": "produtos"}
COMPLAINTS_URL = "https://www.livroreclamacoes.pt/Inicio/"
EMAIL = "hello@thr33.xyz"


# O <use> não herda os atributos do <svg> raiz do sprite: vão em cada <symbol>.
ICON_PAINT = 'fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"'
ICON_SHAPES = re.compile(r"<(path|circle|rect|line|polyline|polygon|ellipse)\b([^>]*?)\s*/>")


def write_icons():
    """Sprite com os ícones Lucide (ISC) de src/icons/: um <symbol> por ficheiro, traço 1.5 px.

    Cada forma leva pathLength="1" para o traço se poder desenhar com stroke-dashoffset.
    """
    symbols = []
    for f in sorted((SRC / "icons").glob("*.svg")):
        svg = f.read_text(encoding="utf-8")
        view_box = re.search(r'viewBox="([^"]+)"', svg).group(1)
        shapes = "".join(f'<{tag}{attrs} pathLength="1"/>' for tag, attrs in ICON_SHAPES.findall(svg))
        symbols.append(f'<symbol id="{f.stem}" viewBox="{view_box}" {ICON_PAINT}>{shapes}</symbol>')
    sprite = '<svg xmlns="http://www.w3.org/2000/svg">\n' + "\n".join(symbols) + "\n</svg>\n"
    (OUT / "assets" / "icons.svg").write_text(sprite, encoding="utf-8")
    licence = (SRC / "icons" / "LICENSE-lucide.txt").read_text(encoding="utf-8")
    (OUT / "assets" / "icons-LICENSE.txt").write_text(licence, encoding="utf-8")


def icon(name):
    """Ícone decorativo do sprite, dentro de um círculo na cor da secção."""
    return (f'<span class="card-icon" aria-hidden="true"><svg class="icon" width="24" height="24" '
            f'aria-hidden="true" focusable="false"><use href="/assets/icons.svg#{name}"></use></svg></span>')


def load_content(lang):
    return json.loads((SRC / "content" / f"{lang}.json").read_text(encoding="utf-8"))


def url_for(lang, name):
    return ROUTES[name][0 if lang == "pt" else 1]


def attr(value):
    return escape(value, quote=True)


# ---------------------------------------------------------------- imagens

IMAGES = json.loads((SRC / "images" / "images.json").read_text(encoding="utf-8"))
IMG_URL = "/assets/img/"


def master_size(name):
    """Largura e altura da imagem-mestre (PNG: cabeçalho IHDR), para o width/height do <img>."""
    data = (SRC / "images" / f"{name}.png").read_bytes()
    return struct.unpack(">II", data[16:24])


def picture(image, eager=False, cls=None):
    """<picture> com AVIF e WebP em 3 larguras. Só a imagem do hero carrega logo (#34).

    A pixel art ("pixel_art" no images.json) vai só em WebP sem perdas, mais leve e exato do que o AVIF."""
    name = image["name"]
    spec = IMAGES[name]
    width, height = master_size(name)
    if width != max(spec["widths"]):
        raise SystemExit(f"src/images/{name}.png tem de ter {max(spec['widths'])} px de largura")
    sizes = attr(spec["sizes"])

    def srcset(ext):
        return ", ".join(f"{IMG_URL}{name}-{w}.{ext} {w}w" for w in spec["widths"])

    fallback = f"{IMG_URL}{name}-{spec['widths'][1]}.webp"
    load = 'fetchpriority="high"' if eager else 'loading="lazy" decoding="async"'
    css = f' class="{cls}"' if cls else ""
    avif = "" if spec.get("pixel_art") else f'<source type="image/avif" srcset="{srcset("avif")}" sizes="{sizes}">'
    return (f'<picture{css}>{avif}'
            f'<source type="image/webp" srcset="{srcset("webp")}" sizes="{sizes}">'
            f'<img src="{fallback}" alt="{attr(image["alt"])}" width="{width}" height="{height}" {load}></picture>')


# ---------------------------------------------------------------- componentes

def label(text=None, num=None, page=False):
    """Etiqueta em mono: (01) Serviços numa secção, (Serviços) na cabeça de página."""
    if page:
        return f'<p class="label">({text})</p>'
    num_html = f'<span class="label-num">({num:02d})</span>'
    return f'<p class="label">{num_html} {text}</p>' if text else f'<p class="label">{num_html}</p>'


def button(action):
    external = ' target="_blank" rel="noopener noreferrer"' if action.get("external") else ""
    return f'<a class="btn btn-{action["style"]}" href="{attr(action["href"])}"{external}>{action["text"]}</a>'


def actions(items):
    if not items:
        return ""
    return '<div class="actions">\n          ' + "\n          ".join(button(a) for a in items) + "\n        </div>"


def ticks(items):
    lis = "\n          ".join(f"<li>{i}</li>" for i in items)
    return f'<ul class="ticks">\n          {lis}\n        </ul>'


def card(item, num=None):
    parts = [f'<h3>{item["title"]}</h3>']
    if "icon" in item:
        parts = [icon(item["icon"]), f'<span class="num">{num:02d}</span>'] + parts
    if "text" in item:
        parts.append(f'<p>{item["text"]}</p>')
    if "address" in item:
        parts.append(f'<address class="dim">{item["address"]}</address>')
    if "link" in item:
        # "Ver mais" numa linha; o destino vai em .sr-only para o link não ser ambíguo (WCAG 2.4.4).
        link = item["link"]
        sr = f'<span class="sr-only"> {link["sr"]}</span>' if link.get("sr") else ""
        parts.append(f'<a class="more" href="{attr(link["href"])}">{link["text"]}{sr}</a>')
    cls = "card card-service" if "icon" in item else "card"
    return f'<li class="{cls}">\n            ' + "\n            ".join(parts) + "\n          </li>"


def cards(section):
    items = "\n          ".join(card(i, n) for n, i in enumerate(section["items"], 1))
    reveal = " data-reveal" if any("icon" in i for i in section["items"]) else ""
    return f'<ul class="grid grid-{section["columns"]}"{reveal}>\n          {items}\n        </ul>'


def steps(section):
    items = "\n          ".join(
        f'<li class="card card-step">\n            {icon(i["icon"])}\n            <span class="num">{n:02d}</span>'
        f'<h3>{i["title"]}</h3><p>{i["text"]}</p>\n          </li>'
        for n, i in enumerate(section["items"], 1)
    )
    return f'<ol class="grid grid-{len(section["items"])}" role="list" data-reveal>\n          {items}\n        </ol>'


def facts(section):
    rows = "\n          ".join(f'<div><dt>{i["term"]}</dt><dd>{i["value"]}</dd></div>' for i in section["items"])
    html = f'<dl class="facts">\n          {rows}\n        </dl>'
    if "note" in section:
        html += f'\n        <p class="note">{section["note"]}</p>'
    return html


def ficha(section):
    """(Ficha) no fim da página Sobre (#33): chave/valor em mono, como os créditos de um filme."""
    rows = "\n          ".join(f'<div><dt>{i["term"]}</dt><dd>{i["value"]}</dd></div>' for i in section["items"])
    return f'<dl class="ficha">\n          {rows}\n        </dl>'


# Ilustração dos cartões de projeto (#63): o SVG que o scripts/art.py gera em src/art/cartoes/, posto inline no
# cartão para o site.css animar as peças (<g class="art-...">). Sempre a 16:10.
CARD_ART = SRC / "art" / "cartoes"


def card_art(image):
    """O SVG da ilustração, inline, com role="img" e o alt no aria-label (o texto é o mesmo em PT e EN)."""
    name = image["art"]
    svg = (CARD_ART / f"{name}.svg").read_text(encoding="utf-8").strip()
    opening = re.match(r"<svg ([^>]*)>", svg)
    attrs = re.sub(r'\s*(?:xmlns|width|height)="[^"]*"', "", opening.group(1)).strip()
    return (f'<svg class="art art-{name}" {attrs} role="img" aria-label="{attr(image["alt"])}">'
            + svg[opening.end():])


def project_card(item):
    """Cartão de projeto (#59, #63): o mesmo componente no Início e em Projetos, para todos os projetos.

    Ilustração, nome, descrição curta e um link. O link cobre o cartão todo (.card-link::before); um link
    externo abre noutro separador e leva a seta ↗ (CSS). data-art: o site.js anima a ilustração (hover, foco,
    entrada no ecrã tátil e toque)."""
    link = item["link"]
    external = ' target="_blank" rel="noopener noreferrer"' if link.get("external") else ""
    parts = [
        f'<div class="card-media" data-art>{card_art(item["image"])}</div>',
        f'<h3 id="{item["id"]}" class="product-name">{item["name"]}</h3>',
        f'<p>{item["text"]}</p>',
        f'<a class="card-link" href="{attr(link["href"])}"{external}>{link["text"]}</a>',
    ]
    return '<li class="card card-project">\n            ' + "\n            ".join(parts) + "\n          </li>"


def projects(section, items):
    """Projetos lado a lado numa grelha de 2 (#53), com ações da secção por baixo. Os cartões vêm da lista
    "projects" de cada língua, a mesma no Início e em Projetos (#59)."""
    items = "\n          ".join(project_card(i) for i in items)
    html = heading(section) + "\n        " + intro(section)
    html += f'\n        <ul class="grid grid-2 projects">\n          {items}\n        </ul>'
    if section.get("actions"):
        html += "\n        " + actions(section["actions"])
    return html


def features(section):
    """O que construímos: uma linha por peça, com texto à esquerda e imagens (0 a 2) à direita."""
    rows = []
    for n, item in enumerate(section["items"], 1):
        text = (f'<div>\n              <span class="num">{n:02d}</span>\n'
                f'              <h3>{item["title"]}</h3>\n              <p>{item["text"]}</p>\n            </div>')
        images = item.get("images", [])
        media = ""
        if images:
            pics = "".join(picture(i) for i in images)
            media = f'\n            <div class="case-media case-media-{len(images)}">{pics}</div>'
        elif item.get("stores"):
            media = "\n            " + store_links(item["stores"], item["stores_note"])
        cls = "case-feature" if images or item.get("stores") else "case-feature case-feature-text"
        rows.append(f'<li class="{cls}">\n            {text}{media}\n          </li>')
    return (heading(section) + "\n        " + intro(section)
            + '\n        <ol class="case-features" role="list">\n          ' + "\n          ".join(rows) + "\n        </ol>")


def store_links(stores, note):
    """Selos oficiais das lojas (App Store e Google Play), um por cima do outro, no lugar da imagem.
    Ficheiros da Apple e da Google, alojados em /assets/img/lojas/; a nota das marcas vai por baixo."""
    links = "".join(
        f'<li><a class="loja" href="{attr(st["href"])}" target="_blank" rel="noopener noreferrer">'
        f'<img src="{attr(st["badge"])}" alt="{attr(st["alt"])}" width="{st["width"]}" height="{st["height"]}"></a></li>'
        for st in stores)
    return (f'<div class="case-stores"><ul class="lojas" role="list">{links}</ul>'
            f'<p class="lojas-nota">{note}</p></div>')


def stats(section):
    """Resultados em números grandes: valor (dd) por cima da descrição (dt)."""
    rows = "\n          ".join(f'<div><dt>{i["term"]}</dt><dd>{i["value"]}</dd></div>' for i in section["items"])
    html = heading(section) + "\n        " + intro(section) + f'\n        <dl class="stats">\n          {rows}\n        </dl>'
    if "note" in section:
        html += f'\n        <p class="note">{section["note"]}</p>'
    if section.get("actions"):
        html += "\n        " + actions(section["actions"])
    return html


def heading(section):
    return f'<h2 id="{section["id"]}">{section["h2"]}</h2>'


# ---------------------------------------------------------------- leitor da narração (Óbidos v1.1)

AUDIO_URL = "/assets/audio/"
# Ícones do leitor (formas do Lucide, ISC, como o sprite): inline porque só existem aqui.
PLAYER_ICONS = {
    "back": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
    "forward": '<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/>',
    "play": '<polygon class="leitor-i-play" points="6 3 20 12 6 21 6 3"/>'
            '<g class="leitor-i-pause"><rect x="14" y="4" width="4" height="16" rx="1"/><rect x="6" y="4" width="4" height="16" rx="1"/></g>',
}


def player_icon(name):
    return (f'<svg class="icon" width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" focusable="false" '
            f'{ICON_PAINT}>{PLAYER_ICONS[name]}</svg>')


def clock(seconds):
    s = round(seconds)
    return f"{s // 60}:{s % 60:02d}"


def narration_figure(image, ui):
    """Uma imagem do leitor: a foto de hoje (autor e licença com link) ou uma reconstituição com IA (etiqueta
    visível, autor e licença, como na app; AI Act, art. 50.º)."""
    if image.get("ai"):
        caption = (f'<span class="leitor-selo" aria-hidden="true">{ui["ai_badge"]} ✦</span> '
                   f'{ui["ai_image"]} · {image["era"]} · {image["author"]}, {image["licence"]}')
    else:
        caption = (f'{ui["photo"]}: {image["author"]}, <a href="{attr(image["link"])}" target="_blank" '
                   f'rel="noopener noreferrer">{image["licence"]}</a>')
    ai = " data-ia" if image.get("ai") else ""
    return (f'<figure class="leitor-img" data-img="{image["key"]}"{ai}>{picture(image)}'
            f'<figcaption>{caption}</figcaption></figure>')


def narration_item(item, ui):
    """Uma narração da app: imagens, quem conta, o <audio> nativo (sem JS) e os controlos do leitor (com JS,
    o site.js tira o hidden e esconde o nativo), a transcrição frase a frase e a nota de IA junto ao áudio."""
    nid = item["id"]
    figures = "".join(narration_figure(i, ui) for i in item["images"])
    lines = "".join(
        f'<li data-inicio="{start:g}" data-fim="{end:g}"' + (f' data-img="{img}"' if img else "") + f">{escape(text, quote=False)}</li>"
        for start, end, text, img in item["lines"])
    portrait = picture(item["portrait"], cls="leitor-retrato")
    controls = (
        f'<div class="leitor-controlos" hidden>\n'
        f'            <input class="leitor-barra" type="range" min="0" max="{item["duration"]:g}" step="0.1" value="0" '
        f'aria-label="{attr(ui["seek"])}">\n'
        f'            <p class="leitor-tempos" aria-hidden="true"><span class="leitor-tempo">0:00</span>'
        f'<span>{clock(item["duration"])}</span></p>\n'
        f'            <div class="leitor-botoes">'
        f'<button type="button" class="leitor-recuar" aria-label="{attr(ui["back"])}">{player_icon("back")}</button>'
        f'<button type="button" class="leitor-tocar" aria-label="{attr(ui["play"])}" data-label-play="{attr(ui["play"])}" '
        f'data-label-pause="{attr(ui["pause"])}">{player_icon("play")}</button>'
        f'<button type="button" class="leitor-avancar" aria-label="{attr(ui["forward"])}">{player_icon("forward")}</button>'
        f'</div>\n          </div>')
    return (
        f'<article class="narracao" id="{nid}" aria-labelledby="{nid}-nome" data-narracao>\n'
        f'          <div class="leitor-palco">{figures}'
        f'<p class="leitor-legenda" aria-hidden="true"><span class="leitor-antes"></span> <span class="leitor-agora"></span></p></div>\n'
        f'          <div class="leitor-quem">{portrait}<div>'
        f'<p class="leitor-onde">{ui["now"]} · {item["place"]}</p>'
        f'<h3 id="{nid}-nome">{item["narrator"]}</h3><p class="leitor-epoca">{item["era"]}</p></div></div>\n'
        f'          <audio controls preload="none" src="{AUDIO_URL}{item["audio"]}"></audio>\n'
        f'          {controls}\n'
        f'          <details class="leitor-transcricao"><summary>{ui["transcript"]}</summary><ol>{lines}</ol></details>\n'
        f'          <p class="leitor-nota">{ui["ai_voice"]}</p>\n'
        f'        </article>')


def narration(section):
    """Ouvir e recuar no tempo (Óbidos v1.1): separadores com o retrato de quem conta e uma narração por
    separador. Sem JS os separadores são links para cada narração, todas visíveis; com JS só a escolhida."""
    ui = section["ui"]
    tabs = "".join(
        f'<li><a class="leitor-tab" href="#{i["id"]}">{picture(i["portrait"], cls="leitor-tab-retrato")}'
        f'<span><strong>{i["narrator"]}</strong> <span class="leitor-tab-onde">{i["place"]}</span></span></a></li>'
        for i in section["items"])
    items = "\n        ".join(narration_item(i, ui) for i in section["items"])
    return (heading(section) + "\n        " + intro(section)
            + f'\n        <div class="leitor theme-ink" data-leitor>\n'
            f'        <nav class="leitor-escolha" aria-label="{attr(ui["choose"])}"><ul>{tabs}</ul></nav>\n'
            f'        <div class="leitor-narracoes">\n        {items}\n        </div>\n        </div>')


SCENES = {"cta": "telha"}


def band(section, num, body, lab=None):
    """Secção padrão: etiqueta numerada (se houver), título e corpo.

    O CTA veste Telha (#31): classe scene-* para a cor sem JS e data-scene para o site.js
    mudar a cor da página inteira. Projetos já não veste Tinta (no tema claro escurecia a página).
    """
    if lab is None:
        lab = label(section["label"], num) if num else ""
    inner = "\n        ".join(x for x in (lab, body) if x)
    scene = SCENES.get(section["type"])
    attrs = f'class="band scene-{scene}" data-scene="{scene}"' if scene else 'class="band"'
    return (f'    <section {attrs} aria-labelledby="{section["id"]}">\n'
            f'      <div class="wrap">\n        {inner}\n      </div>\n    </section>')


def services(section, counter):
    out = []
    for item in section["items"]:
        num = next(counter)
        examples = ticks(item["examples"])
        out.append(
            f'      <section class="service" id="{item["id"]}" aria-labelledby="{item["heading_id"]}" data-reveal>\n'
            f'        <div class="service-head">\n          {icon(item["icon"])}\n          {label(num=num)}\n        </div>\n'
            f'        <div class="service-grid">\n'
            f'          <div>\n            <h2 id="{item["heading_id"]}">{item["h2"]}</h2>\n'
            f'            <p>{item["text"]}</p>\n          </div>\n'
            f'          <div>\n            <p class="examples-title">{item["examples_title"]}</p>\n'
            f'            {examples}\n          </div>\n'
            f'        </div>\n      </section>'
        )
    return '    <div class="wrap">\n' + "\n\n".join(out) + "\n    </div>"


def prose(section):
    out = []
    for b in section["blocks"]:
        if "updated" in b:
            out.append(f'<p class="updated">{b["updated"]}</p>')
        elif "h2" in b:
            out.append(f'<h2 id="{b["id"]}">{b["h2"]}</h2>' if b.get("id") else f'<h2>{b["h2"]}</h2>')
        elif "h3" in b:
            out.append(f'<h3>{b["h3"]}</h3>')
        elif "p" in b:
            out.append(f'<p>{b["p"]}</p>')
        elif "ul" in b:
            out.append("<ul>\n        " + "\n        ".join(f"<li>{li}</li>" for li in b["ul"]) + "\n      </ul>")
    return '    <div class="wrap prose">\n      ' + "\n\n      ".join(out) + "\n    </div>"


def faq(section):
    """Perguntas frequentes à vista (sem <details>: o texto não fica escondido), com o mesmo texto do FAQPage."""
    items = "\n          ".join(
        f'<div class="faq-item">\n            <h3>{i["q"]}</h3>\n'
        f'            <div class="faq-answer"><p>{i["a"]}</p></div>\n          </div>' for i in section["items"])
    return heading(section) + f'\n        <div class="faq">\n          {items}\n        </div>'


def section_html(section, counter, project_items=()):
    kind = section["type"]
    if kind == "services":
        return services(section, counter)
    if kind == "prose":
        return prose(section)
    if kind == "ficha":
        return band(section, None, heading(section) + "\n        " + ficha(section), label(section["label"], page=True))
    num = next(counter) if section.get("label") else None
    if kind == "split":
        paras = "\n            ".join(f"<p>{p}</p>" for p in section["paragraphs"])
        body = (f'<div class="service-grid">\n          {heading(section)}\n'
                f'          <div class="prose">\n            {paras}\n          </div>\n        </div>')
        return band(section, num, body)
    body = {
        "cards": lambda s: heading(s) + "\n        " + cards(s),
        "steps": lambda s: heading(s) + "\n        " + steps(s),
        "ticks": lambda s: heading(s) + "\n        " + ticks(s["items"]),
        "facts": lambda s: heading(s) + "\n        " + facts(s),
        "projects": lambda s: projects(s, project_items),
        "features": features,
        "stats": stats,
        "narracao": narration,
        "text": lambda s: "\n        ".join(x for x in (heading(s), intro(s), actions(s["actions"])) if x),
        "faq": faq,
        "cta": cta,
    }[kind](section)
    return band(section, num, body)


def cta(section):
    """CTA final (#32): título em tamanho de hero (o site.js escala-o de 0.8 a 1 no scroll) e email grande."""
    title = f'<h2 class="cta-title" id="{section["id"]}" data-cta-scale>{section["h2"]}</h2>'
    email = f'<p class="cta-mail"><a class="cta-email" href="mailto:{EMAIL}">{EMAIL}</a></p>'
    return "\n        ".join(x for x in (title, intro(section), email, actions(section["actions"])) if x)


def intro(section):
    return f'<p class="band-intro">{section["text"]}</p>' if section.get("text") else ""


def breadcrumb(crumb):
    """Caminho até à página (Projetos / Get It Vac): a última é a atual, sem link."""
    items = [f'<li><a href="{attr(c["href"])}">{c["text"]}</a><span class="breadcrumb-sep" aria-hidden="true">/</span></li>'
             for c in crumb["items"]]
    items.append(f'<li aria-current="page">{crumb["current"]}</li>')
    return (f'<nav class="breadcrumb" aria-label="{attr(crumb["label"])}"><ol>'
            + "".join(items) + "</ol></nav>")


# Espectro do hero (#63): a camada cónica e 5 manchas (Telha, Lagoa, Atlântico e dois tons entre eles).
HERO_GRADIENT = ('<div class="hero-gradient" aria-hidden="true"><span class="spectrum"></span>'
                 + "".join(f'<span class="blob blob-{c}"></span>' for c in ("ameixa", "telha", "mar", "atlantico", "lagoa"))
                 + "</div>")


def page_head(head):
    """Cabeça da página. O hero (página inicial) leva o gradiente-assinatura (manchas em deriva, #58) e a indicação de scroll.

    O <h1> leva data-split: o site.js parte-o em linhas para o reveal; sem JS fica como está.
    """
    is_hero = head["kind"] == "hero"
    if "breadcrumb" in head:
        lab = breadcrumb(head["breadcrumb"])
    else:
        lab = label(head["label"], page=True)
    if head.get("label_after"):
        lab = lab.replace("</p>", f' {head["label_after"]}</p>')
    parts = [lab, f'<h1 data-split>{head["h1"]}</h1>']
    if head.get("subtitle"):
        parts.append(f'<p class="hero-subtitle">{head["subtitle"]}</p>')
    if head.get("eyebrow"):
        parts.append(f'<p class="examples-title">{head["eyebrow"]}</p>')
    parts.append(f'<p class="lead">{head["lead"]}</p>')
    if head.get("actions"):
        parts.append(actions(head["actions"]))
    if head.get("image"):
        parts.append(f'<figure class="case-hero">{picture(head["image"], eager=True)}</figure>')
    if head.get("image_actions"):
        parts.append(actions(head["image_actions"]))  # botões logo a seguir à imagem principal (Get It Vac: Jogar)
    if head.get("scroll_hint"):
        parts.append(f'<p class="hero-scroll" aria-hidden="true">{head["scroll_hint"]}</p>')
    cls = "hero" if is_hero else "page-head"
    gradient = f"\n      {HERO_GRADIENT}" if is_hero else ""
    return (f'    <section class="{cls}">{gradient}\n      <div class="wrap">\n        '
            + "\n        ".join(parts) + "\n      </div>\n    </section>")


def counter_from(start=1):
    n = start
    while True:
        yield n
        n += 1


def marquee(data):
    """Competências em loop. A segunda lista só existe para o loop: aria-hidden, não é lida."""
    lis = "".join(f"<li>{i}</li>" for i in data["items"])
    return (f'    <div class="marquee" data-marquee>\n'
            f'      <div class="marquee-track">\n'
            f'        <ul class="marquee-list" aria-label="{attr(data["label"])}">{lis}</ul>\n'
            f'        <ul class="marquee-list" aria-hidden="true">{lis}</ul>\n'
            f'      </div>\n    </div>')


def main_html(page, project_items=()):
    counter = counter_from()
    blocks = [page_head(page["head"])]
    if "marquee" in page:
        blocks.append(marquee(page["marquee"]))
    # "hidden": true guarda uma secção nos conteúdos sem a publicar (Óbidos: os Resultados esperam por números).
    blocks += [section_html(s, counter, project_items) for s in page["sections"] if not s.get("hidden")]
    return "\n\n".join(blocks)


def site_header(site, lang, current, other_url, other_lang):
    """Cabeçalho: marca à esquerda, menu numerado (01–05) com a língua no fim."""
    items = []
    for n, name in enumerate(NAV, 1):
        aria = ' aria-current="page"' if name == current else ""
        if PARENT.get(current) == name:
            aria = ' aria-current="true"'
        items.append(f'<li><a href="{url_for(lang, name)}"{aria}><span class="nav-num" aria-hidden="true">{n:02d}</span>'
                     f'{site["nav"][name]}</a></li>')
    # WCAG 2.5.3: o nome acessível começa pelo texto visível (EN/PT); o nome completo vai em .sr-only.
    items.append(f'<li><a class="lang" href="{other_url}" hreflang="{other_lang}" lang="{other_lang}">'
                 f'<span class="nav-num" aria-hidden="true">05</span>'
                 f'{site["other_label"]}<span class="sr-only"> {site["other_name"]}</span></a></li>')
    lis = "\n          ".join(items)
    return f'''  <header class="site-header" data-header>
    <div class="wrap header-inner">
      <a class="wordmark" href="{url_for(lang, "inicio")}">Thr33 Labs</a>
      <button class="menu-toggle" type="button" aria-expanded="false" aria-controls="menu" aria-label="{site["menu_open"]}" data-label-open="{site["menu_open"]}" data-label-close="{site["menu_close"]}">
        <span class="menu-toggle-icon" aria-hidden="true"></span>
        <span class="menu-toggle-text">{site["menu_label"]}</span>
      </button>
      <nav class="menu" id="menu" aria-label="{site["nav_label"]}">
        <ul>
          {lis}
        </ul>
      </nav>
    </div>
  </header>'''


def site_footer(site, lang):
    """Rodapé legal sucinto em duas linhas (#32). O art. 171.º do CSC pede os dados indicados
    claramente: baixa-se o peso visual da linha 2, não se esconde nada."""
    items = [
        f"© {date.today().year} Thr33 Labs",
        f'<a href="mailto:{EMAIL}">{EMAIL}</a>',
        '<a href="tel:+351936466845">+351 936 466 845</a>',
        *(f'<a href="{attr(s["url"])}" target="_blank" rel="noopener noreferrer">{s["name"]}</a>'
          for s in site["organization"]["social"]),
        f'<a href="{url_for(lang, "privacidade")}">{site["nav"]["privacidade"]}</a>',
        f'<a href="{url_for(lang, "termos")}">{site["nav"]["termos"]}</a>',
        f'<a href="{url_for(lang, "cookies")}">{site["nav"]["cookies"]}</a>',
        f'<a href="{COMPLAINTS_URL}" target="_blank" rel="noopener noreferrer">{site["complaints"]}</a>',
    ]
    line1 = "\n        ".join(f"<li>{i}</li>" for i in items)
    # Reabre o banner de cookies; sem JS fica escondido, porque sem JS também não há GA.
    settings = (f'<li hidden><button class="footer-button" type="button" data-consent-open>'
                f'{site["cookie_settings"]}</button></li>')
    line1 = line1.replace("\n        <li><a href=\"" + COMPLAINTS_URL, "\n        " + settings + "\n        <li><a href=\"" + COMPLAINTS_URL)
    return f'''  <footer class="site-footer">
    <div class="wrap">
      <ul class="footer-line">
        {line1}
      </ul>
      <p class="legal">{site["legal"]}</p>
    </div>
  </footer>'''


def cookie_banner(site, lang):
    """Banner de consentimento (Lei 41/2004, art. 5.º, e RGPD): aceitar e recusar lado a lado, na mesma camada.

    Começa com hidden: o consent.js mostra-o se ainda não houver escolha. O GA só carrega depois de aceitar.
    """
    b = site["cookie_banner"]
    return f'''  <div class="cookie-banner" id="cookie-banner" role="region" aria-labelledby="cookie-banner-title" hidden>
    <p class="cookie-banner-title" id="cookie-banner-title">{b["title"]}</p>
    <p>{b["text"]} <a href="{url_for(lang, "cookies")}">{b["policy"]}</a></p>
    <div class="actions">
      <button class="btn btn-ghost" type="button" data-consent="denied">{b["reject"]}</button>
      <button class="btn btn-primary" type="button" data-consent="granted">{b["accept"]}</button>
    </div>
  </div>'''


# ---------------------------------------------------------------- dados estruturados (JSON-LD)

ORG_ID = f"{SITE}/#organization"


def plain(text):
    """Texto dos conteúdos sem HTML (os conteúdos podem ter <br>, <strong>…), para o JSON-LD."""
    text = re.sub(r"<br\s*/?>", " ", text)
    return " ".join(unescape(re.sub(r"<[^>]+>", "", text)).split())


def organization(site, lang):
    """A Thr33 Labs como Organization (não LocalBusiness: a sede não recebe público).

    O @id é o mesmo em todas as páginas e línguas: é por ele que a Google, o Bing e as IAs juntam a entidade.
    A Navego vai como brand (Organization, não Brand) com o @id que o navego.pt usa para si próprio.
    """
    org = site["organization"]
    address = org["address"]
    brand = org["brand"]
    return {
        "@type": "Organization",
        "@id": ORG_ID,
        "name": org["name"],
        "legalName": org["legal_name"],
        "url": SITE + "/",
        "logo": SITE + org["logo"],
        "image": SITE + org["logo"],  # a Google lê-a também como Local business (tem morada), que pede image
        "email": org["email"],
        "telephone": org["telephone"],
        "taxID": org["tax_id"],
        "foundingDate": org["founding_date"],
        "address": {
            "@type": "PostalAddress",
            "streetAddress": address["street"],
            "postalCode": address["postal_code"],
            "addressLocality": address["locality"],
            "addressCountry": address["country"],
        },
        "areaServed": [{"@type": a["type"], "name": a["name"]} for a in org["area_served"]],
        "sameAs": [s["url"] for s in org["social"]],
        "contactPoint": {
            "@type": "ContactPoint",
            "contactType": org["contact_type"],
            "email": org["email"],
            "telephone": org["telephone"],
            "url": SITE + url_for(lang, "contacto"),
            "availableLanguage": ["pt-PT", "en"],
        },
        "brand": {"@type": "Organization", "@id": brand["id"], "name": brand["name"], "url": brand["url"]},
    }


def website(site, lang):
    home = SITE + url_for(lang, "inicio")
    return {"@type": "WebSite", "@id": home + "#website", "name": site["organization"]["name"], "url": home,
            "inLanguage": site["html_lang"], "publisher": {"@id": ORG_ID}}


def breadcrumb_list(site, lang, name, page):
    """Início › Secção › Página. A secção-mãe só existe nas subpáginas (PARENT)."""
    trail = [(site["nav"]["inicio"], url_for(lang, "inicio"))]
    if name in PARENT:
        trail.append((site["nav"][PARENT[name]], url_for(lang, PARENT[name])))
    current = page["head"]["breadcrumb"]["current"] if "breadcrumb" in page["head"] else site["nav"][name]
    trail.append((current, url_for(lang, name)))
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": n, "name": plain(text), "item": SITE + url}
        for n, (text, url) in enumerate(trail, 1)]}


def creative_work(site, lang, name, page):
    """Página de caso: o projeto como CreativeWork, com a imagem de partilha e a Thr33 Labs como autora."""
    url = SITE + url_for(lang, name)
    work = {"@type": "CreativeWork", "@id": url + "#work", "name": plain(page["head"]["h1"]),
            "description": plain(page["description"]), "url": url, "inLanguage": site["html_lang"],
            "image": SITE + page["og_image"], "author": {"@id": ORG_ID}, "publisher": {"@id": ORG_ID}}
    if "app" in page:
        work["about"] = {"@id": url + "#app"}
    return work


def application(site, lang, name, page):
    """O produto da página de caso (page.app): MobileApplication ou SoftwareApplication, com o site do produto
    em url e as lojas em sameAs. Feito pela Thr33 Labs e publicado com a marca Navego."""
    app = page["app"]
    node = {"@type": app["type"], "@id": SITE + url_for(lang, name) + "#app", "name": plain(page["head"]["h1"]),
            "description": plain(page["head"]["lead"]), "url": app["url"],
            "applicationCategory": app["category"], "operatingSystem": app["os"]}
    if app.get("stores"):
        node["sameAs"] = app["stores"]
    if app.get("languages"):
        node["inLanguage"] = app["languages"]
    if app.get("free"):
        node["offers"] = {"@type": "Offer", "price": "0", "priceCurrency": "EUR"}
    node["author"] = {"@id": ORG_ID}
    node["publisher"] = {"@id": site["organization"]["brand"]["id"]}
    return node


def faq_page(site, lang, name, page):
    """FAQPage com o texto do FAQ visível (secção faq), sem HTML."""
    faq = next(s for s in page["sections"] if s["type"] == "faq")
    return {"@type": "FAQPage", "@id": SITE + url_for(lang, name) + "#" + faq["id"], "inLanguage": site["html_lang"],
            "mainEntity": [{"@type": "Question", "name": plain(i["q"]),
                            "acceptedAnswer": {"@type": "Answer", "text": plain(i["a"])}} for i in faq["items"]]}


def json_ld(site, lang, name=None, page=None):
    """Um só <script type="application/ld+json"> com @graph. É um bloco de dados: a CSP não o bloqueia."""
    graph = [organization(site, lang), website(site, lang)]
    if name and name != "inicio":
        graph.append(breadcrumb_list(site, lang, name, page))
    if name in PARENT:
        graph.append(creative_work(site, lang, name, page))
    if page and "app" in page:
        graph.append(application(site, lang, name, page))
    if page and any(s["type"] == "faq" for s in page["sections"]):
        graph.append(faq_page(site, lang, name, page))
    data = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False, indent=2)
    data = data.replace("</", "<\\/")  # nunca fecha o <script> antes do tempo
    return '  <script type="application/ld+json">\n' + data + "\n  </script>"


def head_meta(site, other_site, page, url, pt_url, en_url):
    title = attr(page["title"])
    description = attr(page["description"])
    return f'''  <meta name="description" content="{description}">
  <link rel="canonical" href="{SITE + url}">
  <link rel="alternate" hreflang="pt-PT" href="{SITE + pt_url}">
  <link rel="alternate" hreflang="en" href="{SITE + en_url}">
  <link rel="alternate" hreflang="x-default" href="{SITE + pt_url}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="Thr33 Labs">
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{description}">
  <meta property="og:url" content="{SITE + url}">
  <meta property="og:locale" content="{site["og_locale"]}">
  <meta property="og:locale:alternate" content="{other_site["og_locale"]}">
  <meta property="og:image" content="{SITE}{page.get("og_image", "/assets/og-image.png")}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:image:alt" content="{attr(page.get("og_image_alt", site["og_image_alt"]))}">
  <meta name="twitter:card" content="summary_large_image">'''


# Ficheiros que mudam entre deploys: o HTML refere-os com ?v=<hash do conteúdo>, para o
# Cloudflare e os browsers irem buscar a versão nova sem limpar a cache. As fontes ficam sem
# versão: o URL do preload tem de ser igual ao do @font-face no tokens.css.
VERSIONED = ["/assets/css/tokens.css", "/assets/site.css", "/assets/js/site.js", "/assets/js/consent.js",
             "/assets/icons.svg"]


def versioned(html):
    for path in VERSIONED:
        digest = hashlib.sha256((OUT / path.lstrip("/")).read_bytes()).hexdigest()[:8]
        html = re.sub(rf'((?:href|src)="{re.escape(path)})(?=["#])', rf"\g<1>?v={digest}", html)
    return html


def fill(layout, values):
    html = layout
    for key, value in values.items():
        html = html.replace("{{" + key + "}}", value)
    leftover = re.findall(r"\{\{\w+\}\}", html)
    if leftover:
        raise SystemExit(f"marcadores por preencher {leftover}")
    return versioned(html)


def write(url, html):
    target = OUT / url.lstrip("/") / "index.html" if url.endswith("/") else OUT / url.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")


def render(lang, name, layout, content):
    site, other = content[lang]["site"], content["en" if lang == "pt" else "pt"]["site"]
    other_lang = "en" if lang == "pt" else "pt"
    page = content[lang]["pages"][name]
    url = url_for(lang, name)
    pt_url, en_url = ROUTES[name]
    html = fill(layout, {
        "html_lang": site["html_lang"],
        "title": escape(page["title"], quote=False),
        "head_meta": head_meta(site, other, page, url, pt_url, en_url) + "\n" + json_ld(site, lang, name, page),
        "skip": site["skip"],
        "header": site_header(site, lang, name, url_for(other_lang, name), other["html_lang"]),
        "main": main_html(page, content[lang]["projects"]),
        "footer": site_footer(site, lang),
        "cookie_banner": cookie_banner(site, lang),
    })
    write(url, html)
    return url


def render_404(layout, content):
    """404 em PT com um bloco em EN (lang="en"), servido pelo nginx em qualquer caminho."""
    site, en = content["pt"]["site"], content["en"]
    nf = content["pt"]["notfound"]
    en_band = (f'    <section class="band" lang="en">\n      <div class="wrap">\n'
               f'        <h2>{en["notfound"]["h2"]}</h2>\n'
               f'        <p class="band-intro">{en["notfound"]["text"]}</p>\n'
               f'        {actions([en["notfound"]["action"]])}\n      </div>\n    </section>')
    html = fill(layout, {
        "html_lang": site["html_lang"],
        "title": escape(nf["title"], quote=False),
        "head_meta": '  <meta name="robots" content="noindex">\n' + json_ld(site, "pt"),
        "skip": site["skip"],
        "header": site_header(site, "pt", None, "/en/", en["site"]["html_lang"]),
        "main": page_head(nf["head"]) + "\n\n" + en_band,
        "footer": site_footer(site, "pt"),
        "cookie_banner": cookie_banner(site, "pt"),
    })
    (OUT / "404.html").write_text(html, encoding="utf-8")


# ---------------------------------------------------------------- <lastmod> do sitemap

def git(*args):
    return subprocess.run(["git", *args], cwd=BASE, capture_output=True, text=True, check=True).stdout


def dirty(path):
    """O ficheiro tem alterações por commitar (o build corre antes do commit)."""
    return bool(git("status", "--porcelain", "--", path).strip())


def page_sources(content, lang, name):
    """O que é desta página nos conteúdos (a página e, se mostrar cartões de projeto, a lista "projects") e os
    ficheiros das imagens que mostra. O cabeçalho, o rodapé e o layout são de todas as páginas e não contam."""
    page = content[lang]["pages"][name]
    shows_projects = any(s["type"] == "projects" for s in page["sections"])
    data = {"page": page, "projects": content[lang]["projects"] if shows_projects else None}
    raw = json.dumps(page)
    files = sorted({f"src/images/{n}.png" for n in re.findall(r'"name": "([^"]+)"', raw) if n in IMAGES})
    if shows_projects:
        files += [f"src/art/cartoes/{p['image']['art']}.svg" for p in content[lang]["projects"]]
    return data, files


@lru_cache(maxsize=None)
def content_history(path):
    """[(data do commit, conteúdos nesse commit)] do mais recente para o mais antigo."""
    history = []
    for line in git("log", "--format=%H %cs", "--", path).splitlines():
        sha, day = line.split()
        try:
            history.append((day, json.loads(git("show", f"{sha}:{path}"))))
        except (subprocess.CalledProcessError, ValueError):
            break
    return history


def content_lastmod(lang, name, current):
    """Data do commit mais recente que mudou esta parte do src/content/<lang>.json.

    Compara só a parte da página, não o ficheiro inteiro: mudar uma página não muda o lastmod das outras.
    Se a parte da página ainda não está igual no último commit (build antes do commit), a data é hoje."""
    newest = None
    for day, old in content_history(f"src/content/{lang}.json"):
        pages = old.get("pages") if isinstance(old, dict) else None
        old_data = {"page": (pages or {}).get(name),
                    "projects": old.get("projects") if current["projects"] is not None else None}
        if old_data != current:
            break  # este commit tinha outra versão: a alteração é do commit seguinte (newest)
        newest = day
    return newest or date.today().isoformat()


def file_lastmod(path):
    if dirty(path):
        return date.today().isoformat()
    return git("log", "-1", "--format=%cs", "--", path).strip() or date.today().isoformat()


def lastmod(content, lang, name):
    data, files = page_sources(content, lang, name)
    return max([content_lastmod(lang, name, data)] + [file_lastmod(f) for f in files])


def write_sitemap(content):
    entries = []
    for name, (pt_url, en_url) in ROUTES.items():
        for lang, url in (("pt", pt_url), ("en", en_url)):
            entries.append(
                "  <url>\n"
                f"    <loc>{SITE}{url}</loc>\n"
                f"    <lastmod>{lastmod(content, lang, name)}</lastmod>\n"
                f'    <xhtml:link rel="alternate" hreflang="pt-PT" href="{SITE}{pt_url}"/>\n'
                f'    <xhtml:link rel="alternate" hreflang="en" href="{SITE}{en_url}"/>\n'
                f'    <xhtml:link rel="alternate" hreflang="x-default" href="{SITE}{pt_url}"/>\n'
                "  </url>"
            )
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
        + "\n".join(entries)
        + "\n</urlset>\n",
        encoding="utf-8",
    )


def copy_audio():
    """O áudio (src/audio/) vai tal como está para public/assets/audio/; só se copia o que mudou."""
    for f in sorted((SRC / "audio").rglob("*.mp3")):
        target = OUT / "assets" / "audio" / f.relative_to(SRC / "audio")
        if not target.exists() or target.read_bytes() != f.read_bytes():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, target)


def main():
    layout = (SRC / "layout.html").read_text(encoding="utf-8")
    copy_audio()
    content = {lang: load_content(lang) for lang in ("pt", "en")}
    write_icons()  # antes das páginas: a versão do icons.svg no HTML vem do sprite novo
    urls = [render(lang, name, layout, content) for lang in ("pt", "en") for name in ROUTES]
    render_404(layout, content)
    write_sitemap(content)
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n", encoding="utf-8")
    print(f"{len(urls)} páginas e a 404 geradas em public/")


if __name__ == "__main__":
    main()
