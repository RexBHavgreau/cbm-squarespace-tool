"""
CBM Article Converter - conversion core.
Version 1.0.0
"""
import re, math, copy, datetime, pathlib, unicodedata, zipfile
import mammoth
from bs4 import BeautifulSoup, Tag, NavigableString

VERSION = "1.10.0"

# Kept so anything that still asks for a build number gets something sensible.
BUILD = VERSION
WORDS_PER_MINUTE = 200


# ---------------------------------------------------------------- options ---
# Everything adjustable lives here. "Reset to defaults" restores exactly this,
# so as the house style settles these values move and everyone follows.

PROFILE_BASE = "/profile/"
# Squarespace serves anything uploaded through Settings > Files from here, so
# the address is predictable from the file name alone.
PDF_BASE = "/s/"


def author_slug(name):
    """'Scott N. Callaham' -> 'scott-n-callaham'. The same rule every time, so
    the link the article carries and the page the designer makes agree."""
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return text


def split_authors(text):
    """Names as the editor wrote them, in the editor's order."""
    text = re.sub(r"(?i)^\s*(?:by|written by)\s+", "", str(text).strip())
    parts = re.split(r"\s*(?:,|;|&|\band\b)\s*", text)
    return [p.strip() for p in parts if p.strip()]


BLOCK_LABELS = {
    "byline": "Byline (By \u2026)",
    "blurb": "Blurb",
    "note": "Article note",
    "read": "Reading time",
    "pdf": "PDF link",
    "body": "Article body",
    "share": "Share this article",
    "bio": "Author bio",
}
# ------------------------------------------------ what each style becomes ---
# A row per kind of paragraph: the style names it answers to, what is done with
# it, and whether an article is expected to have one. The editor can change any
# of these and add more; only the rows that differ are kept in the settings.

ACTIONS = [
    ("title", "Title, above the code"),
    ("author", "Author, and the byline"),
    ("blurb", "Blurb"),
    ("note", "Article note"),
    ("author_bio", "Author bio"),
    ("pull", "Pull quote, alternating sides"),
    ("pull_left", "Pull quote on the left"),
    ("pull_right", "Pull quote on the right"),
    ("verse", "Verse"),
    ("quote", "Block quotation"),
    ("h2", "Heading 2"),
    ("h3", "Heading 3"),
    ("h4", "Heading 4"),
    ("body", "Ordinary paragraph"),
    ("class", "Own CSS class, where it stands"),
    ("block", "Own CSS class, placed in Preferences"),
    ("drop", "Leave it out of the article"),
]
OWN_CLASS_ACTIONS = ("class", "block")


def _rule(id_, names, action, expected=False):
    return {"id": id_, "names": names, "action": action, "css_class": "",
            "similar": True, "expected": expected}


# In this order: "Author Bio" has to be tried before "Author".
DEFAULT_RULES = [
    _rule("title", ["Title"], "title", True),
    _rule("author_bio", ["Author Bio"], "author_bio", True),
    _rule("author", ["Author", "Byline"], "author", True),
    _rule("blurb", ["Blurb", "Deck", "Summary", "Standfirst"], "blurb", True),
    _rule("note", ["Article Note"], "note"),
    _rule("pull_left", ["Left Side Bar"], "pull_left"),
    _rule("pull_right", ["Right Side Bar"], "pull_right"),
    _rule("pull", ["Side Bar", "Pull Quote"], "pull"),
    _rule("verse", ["Verse", "Poetry"], "verse"),
    _rule("quote", ["Block Text", "Block Quote", "Quotation"], "quote"),
]
BUILTIN_RULES = {row["id"] for row in DEFAULT_RULES}

# What is printed above the code, in order. Title, author, PDF and profile
# pages are worked out by the converter; anything else takes the text of a
# paragraph in one of its styles, or failing that its own text.
DEFAULT_HEADER = [
    {"id": "title", "heading": "TITLE", "on": True},
    {"id": "author", "heading": "AUTHOR", "on": True},
    {"id": "seo", "heading": "SEO DESCRIPTION", "on": True,
     "names": ["SEO Description", "Meta Description"], "text": "{blurb}",
     "limit": 160},
    {"id": "tags", "heading": "TAGS TO SET", "on": True},
    {"id": "scripture", "heading": "SCRIPTURE FOUND", "on": True},
    {"id": "pdf", "heading": "PDF TO UPLOAD", "on": True},
    {"id": "profiles", "heading": "PROFILE PAGES NEEDED", "on": True},
]
BUILTIN_HEADER = {row["id"] for row in DEFAULT_HEADER}
COMPUTED_HEADER = {"title", "author", "tags", "scripture", "pdf", "profiles"}
# What the editor says about an article, as a labelled line ("Topics: ...") or
# a paragraph in a style of that name. Stored in the page, never shown.
META_FIELDS = {"type": "type", "series": "series", "part": "part",
               "topic": "topics", "topics": "topics", "scripture": "scripture"}
HEADER_TOKENS = ("title", "author", "blurb", "minutes", "words", "slug")


def split_names(text):
    return [n.strip() for n in str(text).split(",") if n.strip()]


def css_class(text, fallback="own"):
    """A usable class name from whatever was typed, always cbm- prefixed."""
    name = re.sub(r"[^a-z0-9_-]+", "-", _plain_lower(text)).strip("-")
    if name in ("", "cbm"):
        name = fallback
    return name if name.startswith("cbm-") else "cbm-" + name


def _plain_lower(text):
    text = unicodedata.normalize("NFKD", str(text))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def merged_rows(saved, defaults):
    """The default rows with the saved changes over them, then any added."""
    saved = [dict(x) for x in saved if isinstance(x, dict) and x.get("id")] \
        if isinstance(saved, list) else []
    by_id = {x["id"]: x for x in saved}
    known = {x["id"] for x in defaults}
    return ([{**row, **by_id.get(row["id"], {})} for row in copy.deepcopy(defaults)]
            + [x for x in saved if x["id"] not in known])


def merged_rules(saved):
    blank = _rule("", [], "body")
    rows = [{**blank, "similar": False, **row}
            for row in merged_rows(saved, DEFAULT_RULES)]
    for row in rows:
        if row["action"] in OWN_CLASS_ACTIONS:
            row["css_class"] = css_class(
                row["css_class"] or (row["names"] or ["own"])[0], row["id"])
    return rows


def changed_rules(rows):
    """Only what differs from the defaults, which is all that is saved."""
    defaults = {row["id"]: row for row in DEFAULT_RULES}
    return [row for row in rows if row != defaults.get(row["id"])]


def merged_header(saved):
    """Saved order is kept; anything the settings have not heard of is added."""
    rows = merged_rows(saved, DEFAULT_HEADER)
    places = [x.get("id") for x in saved if isinstance(x, dict)] \
        if isinstance(saved, list) else []
    rows.sort(key=lambda r: places.index(r["id"]) if r["id"] in places
              else len(places))
    return [{"names": [], "text": "", "limit": 0, "on": True, **row}
            for row in rows]


# The groups of other articles after each article. What a group can show:
GROUP_KINDS = {
    "next": "the next part of its series, and earlier ones",
    "series": "its series, from the first part",
    "topic": "articles that share a topic",
    "scripture": "articles tagged with the same book of the Bible",
    "author": "articles by the same author",
    "tag": "articles with one tag, chosen below",
    "newest": "the newest articles",
}
SERIES_KINDS = ("next", "series")       # nothing to show outside a series
# "count" is for an article in a series and "alone" for one that is not.
DEFAULT_GROUPS = [
    {"id": "series", "on": True, "heading": "More in This Series", "kind": "next",
     "tag": "", "count": 2, "alone": 0},
    {"id": "related", "on": True, "heading": "Related Articles", "kind": "topic",
     "tag": "", "count": 1, "alone": 3},
]


def merged_groups(saved, style=None):
    """The groups, in order. Until any are saved, the two to start with."""
    if not isinstance(saved, list):
        rows = copy.deepcopy(DEFAULT_GROUPS)
        # Before 1.10.0 the headings were set with the article styles.
        for row, key, old in ((rows[0], "more_heading", "More in this series"),
                              (rows[1], "more_other", "Related articles")):
            text = str((style or {}).get(key) or "").strip()
            if text and text != old:
                row["heading"] = text
        return rows
    blank = {"on": True, "heading": "", "kind": "topic", "tag": "", "count": 2,
             "alone": 3}
    return [{**blank, **row} for row in saved
            if isinstance(row, dict) and row.get("id")
            and row.get("kind", "topic") in GROUP_KINDS]


def own_block(rule):
    """The name a rule's movable block goes by in the order."""
    return "own:" + rule["id"]


def block_labels(rules):
    labels = dict(BLOCK_LABELS)
    for rule in rules:
        if rule["action"] == "block":
            labels[own_block(rule)] = (rule["names"] or [rule["css_class"]])[0]
    return labels


FIXED_BLOCK = "body"          # always present; may be moved
PINNED_LAST = "footnotes"     # generated from the body, so nothing follows it

DEFAULTS = {
    "order": ["byline", "blurb", "note", "read", "pdf", "body", "share", "bio"],
    "include": {"byline": True, "blurb": True, "note": True, "read": True,
                "pdf": False, "body": True, "share": False, "bio": True},
    "profile_base": PROFILE_BASE,
    "pdf_base": PDF_BASE,
    "known_authors": [],
    "style": {},
    # Left to the site by default: heading alignment is the only thing the
    # article declares that Squarespace's own Styles menu also controls.
    "heading_align": "none",        # left, center, right, or none
    "words_per_minute": 200,
    "style_rules": [],              # rows that differ from DEFAULT_RULES
    "header": [],                   # rows above the code, in order
    "articles_url": "https://cbm.tmai.org/articles",
    # {"name": ..., "also": [...], "kind": ...}, see settle_tag and tag_choices
    "tags": [],
    "groups": None,                 # shown after each article, see merged_groups
    "ask_details": True,            # ask for series and topics when converting
    "custom_css": "",               # added to the end of the stylesheet
    "output": "beside",             # beside the original, or a chosen folder
    "output_folder": "",
    "check_at_startup": True,
}


def options(settings=None):
    """Settings merged over the defaults, so a missing key is never fatal."""
    data = dict(DEFAULTS)
    data["include"] = dict(DEFAULTS["include"])
    data["order"] = list(DEFAULTS["order"])
    settings = settings or load_settings()
    data["style_rules"] = merged_rules(settings.get("style_rules"))
    data["header"] = merged_header(settings.get("header"))
    data["groups"] = merged_groups(settings.get("groups"), settings.get("style"))
    labels = block_labels(data["style_rules"])
    for key, value in settings.items():
        if key in ("style_rules", "header", "groups"):
            continue
        elif key == "include" and isinstance(value, dict):
            data["include"].update(value)
        elif key == "order" and isinstance(value, list):
            known = [b for b in value if b in labels]
            for b in DEFAULTS["order"]:
                if b not in known:
                    known.append(b)
            data["order"] = known
        elif key in data:
            data[key] = value
    # A block of the editor's own starts out just above the article body.
    for name in labels:
        if name not in data["order"]:
            data["order"].insert(data["order"].index(FIXED_BLOCK), name)
        data["include"].setdefault(name, True)
    data["include"] = {b: on for b, on in data["include"].items() if b in labels}
    data["include"][FIXED_BLOCK] = True
    return data


def non_default(opts):
    """The settings that differ from the defaults, for the file's stamp."""
    out = []
    built_in = [b for b in opts["order"] if b in BLOCK_LABELS]
    if built_in != DEFAULTS["order"]:
        out.append("order=" + ",".join(built_in))
    rules = len(changed_rules(opts.get("style_rules") or merged_rules(None)))
    if rules:
        out.append(f"style rules changed or added={rules}")
    if (opts.get("custom_css") or "").strip():
        out.append("own CSS=yes")
    off = [b for b, on in opts["include"].items() if not on and DEFAULTS["include"].get(b)]
    on = [b for b, v in opts["include"].items()
          if v and b in BLOCK_LABELS and not DEFAULTS["include"].get(b)]
    if off:
        out.append("off=" + ",".join(sorted(off)))
    if on:
        out.append("on=" + ",".join(sorted(on)))
    for key in ("heading_align", "words_per_minute"):
        if opts[key] != DEFAULTS[key]:
            out.append(f"{key}={opts[key]}")
    return out


# ------------------------------------------------- the look of an article ---
# One schema drives three things: the controls in the Designer panel, the
# stylesheet the app exports, and the copy attached to the .html for checking.
# Adding a control here is enough; nothing else needs changing.

STYLE_SCHEMA = [
    ("Blurb", [
        ("blurb_size", "Size", "em", 1.15),
        ("blurb_line", "Line height", "num", 1.5),
        ("blurb_align", "Alignment", "align", "center"),
        ("blurb_italic", "Italic", "bool", False),
    ]),
    ("Article note", [
        ("note_size", "Size", "em", 1.0),
        ("note_align", "Alignment", "align", "center"),
        ("note_italic", "Italic", "bool", True),
    ]),
    ("Byline", [
        ("byline_size", "Size", "em", 1.0),
        ("byline_align", "Alignment", "align", "center"),
        ("byline_italic", "Italic", "bool", False),
        ("byline_color", "Link colour", "color", "text"),
    ]),
    ("Reading time", [
        ("read_size", "Size", "em", 0.78),
        ("read_spacing", "Letter spacing", "em", 0.09),
        ("read_align", "Alignment", "align", "center"),
        ("read_caps", "Capitals", "bool", True),
        ("read_clock", "Show the clock", "bool", True),
    ]),
    ("Author bio", [
        ("bio_size", "Size", "em", 0.9),
        ("bio_align", "Alignment", "align", "center"),
        ("bio_italic", "Italic", "bool", True),
    ]),
    ("Headings", [
        ("heading_align", "Alignment", "align_none", "none"),
        ("h4_italic", "Heading 4 italic", "bool", True),
    ]),
    ("Verse", [
        ("verse_indent", "Indent", "em", 2.5),
        ("verse_hang", "Hanging indent", "em", 1.25),
    ]),
    ("Pull quotes", [
        ("pq_text_size", "Text size", "em", 1.25),
        ("pq_line", "Line height", "num", 1.4),
        ("pq_italic", "Italic", "bool", True),
        ("pq_border", "Rule weight", "px", 1),
        ("pq_width", "Width when floated", "pct", 38),
        ("pq_outdent", "Outdent", "in", 0.75),
        ("pq_float_at", "Float at or above", "px", 900),
    ]),
    ("Links", [
        ("link_underline", "Underline", "underline", "site"),
    ]),
    ("Share icons", [
        ("share_size", "Icon size", "em", 1.15),
        ("share_gap", "Spacing", "em", 0.45),
        ("share_label", "Label above the row", "text", "Share this article"),
    ]),
    ("Rules", [
        ("rule_weight", "Weight", "px", 1),
        ("rule_opacity", "Opacity", "pct", 25),
        ("rule_space", "Space above and below", "em", 1.6),
    ]),
    ("Pictures", [
        ("fig_space", "Space above and below", "em", 1.4),
        ("fig_caption_size", "Caption size", "em", 0.85),
        ("fig_caption_align", "Caption alignment", "align", "center"),
        ("fig_float_at", "Wrap text at or above", "px", 700),
        ("fig_outdent", "Outdent, as pull quotes float", "in", 0),
    ]),
    ("PDF link", [
        ("pdf_label", "Text", "text", "PDF"),
        ("pdf_size", "Size", "em", 0.78),
        ("pdf_align", "Alignment", "align", "center"),
        ("pdf_caps", "Capitals", "bool", True),
        ("pdf_boxed", "Draw a box round it", "bool", True),
        ("pdf_color", "Colour", "color_byline", "text"),
    ]),
    ("Article link cards", [
        ("card_title_size", "Title size", "em", 1.15),
        ("card_thumb_width", "Picture column", "em", 15),
        ("card_wide_at", "Side by side at or above", "em", 46),
    ]),
    ("Groups after the article", [
        ("more_size", "Title size", "em", 1.0),
        ("more_pictures", "Show pictures", "bool", True),
    ]),
    ("Footnotes", [
        ("fn_weight", "Number weight", "weight", 600),
    ]),
]

STYLE_DEFAULTS = {key: default
                  for _group, items in STYLE_SCHEMA
                  for key, _label, _kind, default in items}


HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def link_color(value, byline=None):
    """
    A colour setting as a declaration. "text" follows the surrounding text,
    "link" leaves it to the site's own link colour, a hex code is that colour,
    and "byline" is whatever the byline is set to. !important because
    Squarespace colours links in a Code Block with a more specific rule.
    """
    if value == "byline":
        return link_color(byline) if byline not in (None, "byline") else link_color("text")
    if value == "link":
        return ""
    if isinstance(value, str) and HEX_COLOR.match(value):
        return f"color:{value} !important;"
    return "color:inherit !important;"


# Offered when writing CSS, so nobody has to remember the names.
ARTICLE_CLASSES = [
    ("cbm-blurb", "Blurb"), ("cbm-note", "Article note"), ("cbm-byline", "Byline"),
    ("cbm-read", "Reading time"), ("cbm-bio", "Author bio"), ("cbm-verse", "Verse"),
    ("cbm-pullquote", "Pull quote"), ("cbm-pullquote-text", "Pull quote's words"),
    ("cbm-figure", "Picture"), ("cbm-pdf-link", "PDF link"),
    ("cbm-share-article", "Share row"), ("cbm-rule", "Hairline rule"),
    ("cbm-footnotes", "Footnotes"),
]


def css_classes(opts):
    """Every class an article can carry: the editor's own first."""
    own, seen = [], set()
    for rule in opts["style_rules"]:
        if rule["action"] in OWN_CLASS_ACTIONS and rule["css_class"] not in seen:
            seen.add(rule["css_class"])
            own.append((rule["css_class"], ", ".join(rule["names"])))
    return own + ARTICLE_CLASSES


def css_problem(css):
    """
    What is wrong with it, or None. Squarespace refuses to save the whole of
    Custom CSS over one stray brace, so that is caught here.
    """
    if CSS_BEGIN[3:18] in css or CSS_END[3:18] in css:
        return ("It contains the BEGIN or END line of the converter's stylesheet. "
                "Put only your own rules here.")
    if "<" in css and re.search(r"</?style", css, re.I):
        return "Leave out the <style> tags; only the rules belong here."
    bare = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    if "/*" in bare:
        return "A comment is opened with /* and never closed with */."
    bare = re.sub(r"\"[^\"\n]*\"|'[^'\n]*'", "", bare)
    depth = 0
    for c in bare:
        depth += {"{": 1, "}": -1}.get(c, 0)
        if depth < 0:
            return "There is a closing } with no opening { to match it."
    if depth:
        return "An opening { is never closed with }."
    return None


def style_values(opts=None):
    """The look settings, with anything unset falling back to the default."""
    opts = opts if opts is not None else options()
    values = dict(STYLE_DEFAULTS)
    for key, value in (opts.get("style") or {}).items():
        if key in values:
            values[key] = value
    # Heading alignment is also a conversion setting, so keep the two agreed.
    if opts.get("heading_align"):
        values["heading_align"] = opts["heading_align"]
    return values

STYLE = {
    "blurb":   "font-size:1.15em; line-height:1.5;",
    "note":    "font-style:italic;",
    "bio":     "text-align:center; font-style:italic; font-size:0.9em;",
    "read":    "text-align:center; font-size:0.78em; letter-spacing:0.09em; text-transform:uppercase;",
    "verse":   "margin-left:2.5em; text-indent:-1.25em;",
    "h2":      "text-align:center;",
    "h3":      "text-align:center;",
    "h4":      "text-align:left; font-style:italic;",
    "rule":    "border:none; border-top:1px solid currentColor; opacity:0.25; margin:1.6em 0;",
    "pq":      ("max-width:32em; margin:2em auto; padding:0.8em 0; "
                "border-top:1px solid currentColor; border-bottom:1px solid currentColor; "
                "text-align:center;"),
    "pqtext":  "margin:0 0 0.5em; font-style:italic; font-size:1.25em; line-height:1.4;",
    "pqshare": "margin:0; font-size:0.75em; letter-spacing:0.05em; text-transform:uppercase;",
}


# Every rule is scoped to .cbm-article, so none of it can reach the rest of
# the page. That is what makes a <style> block safe inside a Code Block, and
# it means floats and media queries work without anything set up site-wide.
CSS_BEGIN = "/* ===== BEGIN CBM article styles - generated, do not edit below ===== */"
CSS_END = "/* ===== END CBM article styles ===== */"


def article_css(opts=None, wrap=True):
    """
    The article's styling, built from the look settings. Everything is
    scoped to .cbm-article so none of it can reach the rest of the page,
    and colours are never named: currentColor follows the theme.
    """
    opts = opts if opts is not None else options()
    v = style_values(opts)
    # Last, so that it can override anything above it.
    own = (opts.get("custom_css") or "").strip()
    own = f"\n/* ---- Your own CSS, from the app -------- */\n{own}\n" if own else ""
    italic = lambda on: "italic" if on else "normal"
    if v["heading_align"] == "none":
        headings = "/* heading alignment left to the site */"
    else:
        headings = (f".cbm-article h2, .cbm-article h3 {{ text-align:{v['heading_align']}; }}\n"
                    f".cbm-article h4 {{ text-align:{v['heading_align']}; "
                    f"font-style:{italic(v['h4_italic'])}; }}")
    # Every text link in the article, footnote numbers included. Not the share
    # icons, and not a boxed PDF link, which the box already marks. The :not()s
    # also outrank the footnote and PDF rules, so this has the last word.
    if v["link_underline"] in ("underline", "none"):
        skip = ":not(.cbm-share-x):not(.cbm-share-fb):not(.cbm-share-email)"
        if v["pdf_boxed"]:
            skip += ":not(.cbm-pdf-link)"
        links = f".cbm-article a{skip} {{ text-decoration:{v['link_underline']}; }}"
    else:
        links = "/* link underlining left to the site */"
    css = f"""{CSS_BEGIN}
.cbm-article .cbm-blurb {{
  font-size:{v['blurb_size']}em; line-height:{v['blurb_line']};
  text-align:{v['blurb_align']}; font-style:{italic(v['blurb_italic'])};
}}
.cbm-article .cbm-note {{
  font-size:{v['note_size']}em; text-align:{v['note_align']};
  font-style:{italic(v['note_italic'])};
}}
.cbm-article .cbm-byline {{
  font-size:{v['byline_size']}em; text-align:{v['byline_align']};
  font-style:{italic(v['byline_italic'])}; margin:0 0 0.6em;
}}
.cbm-article .cbm-byline a {{ {link_color(v['byline_color'])} }}
.cbm-article .cbm-read {{
  font-size:{v['read_size']}em; letter-spacing:{v['read_spacing']}em;
  text-align:{v['read_align']};
  text-transform:{'uppercase' if v['read_caps'] else 'none'};
}}
.cbm-article .cbm-clock {{
  width:1em; height:1em; vertical-align:-0.13em; margin-right:0.45em;
  display:{'inline-block' if v['read_clock'] else 'none'};
}}
.cbm-article .cbm-bio {{
  font-size:{v['bio_size']}em; text-align:{v['bio_align']};
  font-style:{italic(v['bio_italic'])};
}}
{headings}
.cbm-article .cbm-verse {{
  margin-left:{v['verse_indent']}em; text-indent:-{v['verse_hang']}em;
}}
.cbm-article [lang="he"] {{ text-align:right; }}
.cbm-article .cbm-verse[lang="he"] {{ margin-left:0; margin-right:{v['verse_indent']}em; }}
.cbm-article .cbm-rule {{
  border:none; border-top:{v['rule_weight']}px solid currentColor;
  opacity:{float(v['rule_opacity']) / 100:.2f}; margin:{v['rule_space']}em 0;
}}
.cbm-article .cbm-pullquote {{
  max-width:32em; margin:2em auto; padding:0.8em 0;
  border-top:{v['pq_border']}px solid currentColor;
  border-bottom:{v['pq_border']}px solid currentColor;
  text-align:center;
}}
.cbm-article .cbm-pullquote-text {{
  margin:0 0 0.5em; font-size:{v['pq_text_size']}em;
  line-height:{v['pq_line']}; font-style:{italic(v['pq_italic'])};
}}
.cbm-article .cbm-share {{ margin:0; line-height:1; }}
.cbm-article .cbm-share a {{
  display:inline-block; margin:0 {v['share_gap']}em; color:currentColor;
  text-decoration:none; opacity:0.75;
}}
.cbm-article .cbm-share a:hover {{ opacity:1; }}
.cbm-article .cbm-share svg {{
  width:{v['share_size']}em; height:{v['share_size']}em; vertical-align:middle;
}}
.cbm-article .cbm-share-article {{ text-align:center; margin:1.2em 0; line-height:1; }}
.cbm-article .cbm-share-article::before {{
  content:"{v['share_label']}"; display:block; font-size:0.72em;
  letter-spacing:0.09em; text-transform:uppercase; opacity:0.7;
  margin-bottom:0.5em;
}}
.cbm-article .cbm-figure {{
  margin:{v['fig_space']}em auto; max-width:100%;
}}
.cbm-article .cbm-figure img {{ width:100%; height:auto; display:block; }}
.cbm-article .cbm-figure figcaption {{
  font-size:{v['fig_caption_size']}em; text-align:{v['fig_caption_align']};
  opacity:0.8; margin-top:0.5em;
}}
.cbm-article .cbm-image-missing {{
  border:2px dashed currentColor; padding:1.4em 1em; text-align:center;
  font-size:0.85em; line-height:1.7; opacity:0.85;
}}
.cbm-article .cbm-image-missing strong {{
  display:block; letter-spacing:0.08em;
}}
.cbm-article .cbm-image-missing span {{ display:block; font-size:0.9em; }}
.cbm-article .cbm-footnotes {{ list-style:none; padding-left:0; }}
.cbm-article .footnote-back {{ text-decoration:none; font-weight:{v['fn_weight']}; }}

/* Floated into the margin on a wide screen, alternating down the page.
   Narrower than this they stay centred blocks: a narrow floating box is
   unreadable. */
@media (min-width: {v['pq_float_at']}px) {{
  .cbm-article .cbm-pullquote {{
    width:{v['pq_width']}%; max-width:none; margin:0.4em 0 1em 0; text-align:left;
  }}
  .cbm-article .cbm-pq-left {{
    float:left; margin-left:-{v['pq_outdent']}in; margin-right:1.6em;
  }}
  .cbm-article .cbm-pq-right {{
    float:right; margin-right:-{v['pq_outdent']}in; margin-left:1.6em;
  }}
}}
/* Text wraps round a picture only when there is room for it to read. */
@media (min-width: {v['fig_float_at']}px) {{
  .cbm-article .cbm-figure-left {{
    float:left; margin:0.4em 1.6em 0.9em 0;
  }}
  .cbm-article .cbm-figure-right {{
    float:right; margin:0.4em 0 0.9em 1.6em;
  }}
}}
/* Narrower than that, a picture takes the full width. The width set on each
   figure is particular to that picture, so overriding it needs !important. */
@media (max-width: {int(v['fig_float_at']) - 1}px) {{
  .cbm-article .cbm-figure {{ width:100% !important; float:none; }}
}}
/* Out into the margin like the pull quotes, and only where they float:
   on a narrower screen there is no margin to spare. */
@media (min-width: {v['pq_float_at']}px) {{
  .cbm-article .cbm-figure-left {{ margin-left:-{v['fig_outdent']}in; }}
  .cbm-article .cbm-figure-right {{ margin-right:-{v['fig_outdent']}in; }}
}}
/* A picture and a pull quote should never float alongside each other. */
.cbm-article .cbm-figure-left + .cbm-pq-left,
.cbm-article .cbm-pq-left + .cbm-figure-left {{ clear:left; }}
.cbm-article .cbm-figure-right + .cbm-pq-right,
.cbm-article .cbm-pq-right + .cbm-figure-right {{ clear:right; }}

.cbm-article h2, .cbm-article h3, .cbm-article h4,
.cbm-article .cbm-rule, .cbm-article .cbm-footnotes,
.cbm-article section {{ clear:both; }}
.cbm-article .cbm-pdf {{ text-align:{v['pdf_align']}; margin:1em 0; }}
/* The box's lack of underline is !important for the same reason as the
   link colours: Squarespace's own rule for Code Block links outranks it. */
.cbm-article .cbm-pdf-link {{
  font-size:{v['pdf_size']}em; letter-spacing:0.09em;
  text-transform:{'uppercase' if v['pdf_caps'] else 'none'};
  {link_color(v['pdf_color'], v['byline_color'])}
  {'display:inline-block; border:1px solid currentColor; padding:0.4em 1.1em; text-decoration:none !important;' if v['pdf_boxed'] else 'text-decoration:underline;'}
}}
.cbm-article .cbm-pdf-link:hover {{ opacity:0.75; }}
{links}

/* ---- Article link cards, for the author profile pages ---------------- */
.cbm-cards {{ margin:2em 0; }}
.cbm-cards .cbm-card {{
  display:grid; grid-template-columns:1fr; gap:0.9em; padding:1.6em 0;
  border-top:1px solid color-mix(in srgb, currentColor 22%, transparent);
}}
.cbm-cards .cbm-card:last-child {{
  border-bottom:1px solid color-mix(in srgb, currentColor 22%, transparent);
}}
.cbm-cards img {{
  width:100%; height:auto; display:block; aspect-ratio:3/2; object-fit:cover;
}}
.cbm-cards h3 {{ margin:0 0 0.3em; font-size:{v['card_title_size']}em; line-height:1.3; }}
.cbm-cards h3 a {{ color:inherit; text-decoration:none; }}
.cbm-cards h3 a:hover {{ text-decoration:underline; }}
.cbm-cards .cbm-card-date {{
  margin:0 0 0.5em; font-size:0.75em; letter-spacing:0.08em;
  text-transform:uppercase; opacity:0.7;
}}
.cbm-cards .cbm-card-excerpt {{ margin:0; opacity:0.85; }}
/* A video's picture carries a play button, so it reads as one at a glance.
   Drawn in CSS: a dark disc with a white triangle, as video players do. */
.cbm-cards .cbm-card-video > a:first-child {{ position:relative; display:block; }}
.cbm-cards .cbm-card-video > a:first-child::before {{
  content:""; position:absolute; left:50%; top:50%; width:3.2em; height:3.2em;
  margin:-1.6em 0 0 -1.6em; border-radius:50%; background:rgba(0,0,0,0.6);
}}
.cbm-cards .cbm-card-video > a:first-child::after {{
  content:""; position:absolute; left:50%; top:50%; margin:-0.7em 0 0 -0.4em;
  border-style:solid; border-width:0.7em 0 0.7em 1.15em;
  border-color:transparent transparent transparent #fff;
}}
.cbm-cards .cbm-card-video > a:first-child:hover::before {{ background:rgba(0,0,0,0.8); }}
/* A book cover is shown whole and upright, not cropped to the landscape frame. */
.cbm-cards .cbm-card-book img {{
  aspect-ratio:auto; object-fit:contain; width:auto; max-width:100%; max-height:16em;
}}
@media (min-width:{v['card_wide_at']}em) {{
  .cbm-cards .cbm-card {{
    grid-template-columns:{v['card_thumb_width']}em 1fr; gap:1.6em; align-items:start;
  }}
}}

/* ---- More in this series, at the end of each article ----------------- */
.cbm-more {{
  clear:both; margin:3em 0 0; padding-top:1.6em;
  border-top:1px solid color-mix(in srgb, currentColor 22%, transparent);
}}
.cbm-more .cbm-more-heading {{ margin:0 0 1em; }}
.cbm-more .cbm-more-row {{
  display:grid; grid-template-columns:1fr; gap:1.6em;
}}
@media (min-width:640px) {{
  .cbm-more .cbm-more-row {{ grid-template-columns:repeat(3, 1fr); }}
}}
.cbm-more .cbm-more-card img {{
  width:100%; height:auto; aspect-ratio:3/2; object-fit:cover;
  display:{'block' if v['more_pictures'] else 'none'}; margin-bottom:0.8em;
}}
.cbm-more .cbm-more-label, .cbm-more .cbm-more-date {{
  margin:0 0 0.4em; font-size:0.72em; letter-spacing:0.08em;
  text-transform:uppercase; opacity:0.7;
}}
.cbm-more .cbm-more-title {{
  margin:0 0 0.4em; font-size:{v['more_size']}em; line-height:1.35;
}}
.cbm-more .cbm-more-title a {{ color:inherit !important; text-decoration:none !important; }}
.cbm-more .cbm-more-title a:hover {{ text-decoration:underline !important; }}
{own}{CSS_END}"""
    return f"<style>\n{css}\n</style>" if wrap else css



# Share icons, drawn inline so they take the text colour and need no files.
ICONS = {
    "x": ('<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
          '<path d="M18.9 2H22l-7.2 8.3L23.3 22h-6.6l-5.2-6.8L5.6 22H2.5l7.7-8.8L1.1 2h6.8'
          'l4.7 6.2zm-1.1 18h1.7L7.3 3.8H5.5z"/></svg>'),
    "fb": ('<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
           '<path d="M14 9h3V6h-3c-2.2 0-4 1.8-4 4v2H8v3h2v7h3v-7h3l1-3h-4v-2'
           'c0-.6.4-1 1-1z"/></svg>'),
    "email": ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
              'aria-hidden="true"><rect x="2.5" y="4.5" width="19" height="15" rx="2"/>'
              '<path d="M3 6l9 6.5L21 6" stroke-linecap="round" stroke-linejoin="round"/></svg>'),
}

CLOCK = ('<svg width="1em" height="1em" viewBox="0 0 16 16" fill="none" stroke="currentColor" '
         'stroke-width="1.5" aria-hidden="true" class="cbm-clock">'
         '<circle cx="8" cy="8" r="6.4" /><path d="M8 4.3V8.2l2.5 1.5" stroke-linecap="round" '
         'stroke-linejoin="round" /></svg>')

SHARE_SCRIPT = """
<script>
(function () {
  var here = window.location.href.split('#')[0];
  var url = encodeURIComponent(here);
  var rows = document.querySelectorAll('.cbm-share');
  for (var i = 0; i < rows.length; i++) {
    var row = rows[i];
    // A row inside a pull quote shares that sentence; the row that belongs
    // to the whole article shares the article's own title.
    var box = row.closest ? row.closest('.cbm-pullquote') : null;
    var quote = box ? box.querySelector('.cbm-pullquote-text') : null;
    var saying = quote ? quote.textContent.trim() : (document.title || '').trim();
    var text = encodeURIComponent(saying ? '\u201c' + saying + '\u201d' : '');
    var x = row.querySelector('.cbm-share-x');
    var f = row.querySelector('.cbm-share-fb');
    var e = row.querySelector('.cbm-share-email');
    if (x) x.href = 'https://twitter.com/intent/tweet?text=' + text + '&url=' + url;
    if (f) f.href = 'https://www.facebook.com/sharer/sharer.php?u=' + url;
    if (e) e.href = 'mailto:?subject=' + encodeURIComponent(document.title) +
                    '&body=' + text + '%20' + url;
  }
})();
</script>
"""

MORE_SCRIPT = r"""<script>
/* CBM Article Converter __VERSION__ - groups after each article.
   Goes once in Settings > Advanced > Code Injection > Footer. */
(function () {
  var GROUPS = __GROUPS__;
  var home = document.querySelector('.blog-item-content');
  if (!home || document.querySelector('.cbm-more')) { return; }
  var path = location.pathname.replace(/\/+$/, '');
  var blog = path.replace(/\/[^\/]*$/, '');
  if (!blog) { return; }

  function key(s) { return String(s || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ''); }
  function has(list, name) { return list.some(function (x) { return key(x) === key(name); }); }

  /* What the pages say about an article: its hidden metadata if it has any,
     otherwise what its title and tags show. */
  function describe(item) {
    var meta = {};
    var hidden = String(item.body || '')
      .match(/<script[^>]*cbm-meta[^>]*>([\s\S]*?)<\/script>/);
    if (hidden) { try { meta = JSON.parse(hidden[1]); } catch (e) {} }
    var m = String(item.title || '')
      .match(/^(.+?)[\s,:(\u2013\u2014-]*\b(?:pt|part)\.?\s*(\d+)\b/i);
    return {
      id: item.id, title: item.title, url: item.fullUrl, when: item.publishOn || 0,
      image: item.assetUrl || '', tags: item.tags || [],
      topics: (meta.topics || []).concat(item.categories || []),
      books: (meta.main_scripture || []).concat(meta.scripture || [])
        .map(function (x) { return String(x).replace(/\s+\d.*$/, ''); }),
      authors: meta.authors || [], series: meta.series || '',
      stem: m ? key(m[1].split(':')[0]) : '', part: parseInt(meta.part || (m && m[2]), 10) || 0
    };
  }

  function read(url) {
    return fetch(url, { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) { throw new Error(r.status); }
      return r.json();
    });
  }

  /* Without metadata, the byline says who wrote the article being read. */
  function byline() {
    var line = home.querySelector('.cbm-byline');
    return line ? line.textContent.replace(/^\s*by\s+/i, '')
      .split(/\s*(?:,|&|\band\b)\s*/i).map(function (x) { return x.trim(); })
      .filter(Boolean) : [];
  }

  /* Every article with a tag or category, or the first page of the newest,
     remembered for half an hour. */
  var zone;
  function list(kind, name) {
    var store = 'cbm-more:' + blog + ':' + kind + ':' + name;
    try {
      var kept = JSON.parse(sessionStorage.getItem(store));
      if (kept && Date.now() - kept.at < 1800000) { return Promise.resolve(kept.items); }
    } catch (e) {}
    var found = [];
    function page(offset, left) {
      return read(blog + '?format=json' +
                  (name ? '&' + kind + '=' + encodeURIComponent(name) : '') +
                  (offset ? '&offset=' + offset : '')).then(function (data) {
        found = found.concat((data.items || []).map(describe));
        var next = data.pagination && data.pagination.nextPageOffset;
        return next && left && name ? page(next, left - 1) : found;
      });
    }
    return page('', 5).then(function (items) {
      try {
        sessionStorage.setItem(store, JSON.stringify({ at: Date.now(), items: items }));
      } catch (e) {}
      return items;
    }, function () { return []; });
  }

  /* One after another, stopping as soon as `use` is satisfied, so a reader
     downloads no more than is needed. */
  function each(names, kind, use) {
    return names.reduce(function (before, name) {
      return before.then(function (done) {
        return done || list(kind, name).then(function (items) {
          return use(items, name);
        });
      });
    }, Promise.resolve(false));
  }

  function sameSeries(me, other) {
    if (me.series && other.series) { return key(me.series) === key(other.series); }
    if (me.series && has(other.tags, me.series)) { return true; }
    return !!me.stem && me.stem === other.stem;
  }

  function order(a, b) {
    return a.part && b.part && a.part !== b.part ? a.part - b.part : a.when - b.when;
  }

  /* The next part, then those before it, nearest first. Where there are too
     few before, more of those that follow. */
  function neighbours(me, series, want) {
    var before = series.filter(function (x) { return order(x, me) < 0; }).sort(order);
    var after = series.filter(function (x) { return order(x, me) >= 0; }).sort(order);
    var ahead = Math.max(Math.min(1, after.length), want - before.length);
    var picked = after.slice(0, ahead);
    return picked.concat(before.reverse().slice(0, want - picked.length));
  }

  function el(tag, name, text) {
    var made = document.createElement(tag);
    if (name) { made.className = name; }
    if (text) { made.textContent = text; }
    return made;
  }

  function card(item, label) {
    var box = el('div', 'cbm-more-card');
    if (item.image) {
      var link = el('a'), img = el('img');
      link.href = item.url;
      link.tabIndex = -1;
      link.setAttribute('aria-hidden', 'true');
      img.src = item.image + (item.image.indexOf('?') < 0 ? '?format=500w' : '');
      img.alt = '';
      img.loading = 'lazy';
      link.appendChild(img);
      box.appendChild(link);
    }
    if (label) { box.appendChild(el('p', 'cbm-more-label', label)); }
    var title = el('h4', 'cbm-more-title'), a = el('a', '', item.title);
    a.href = item.url;
    title.appendChild(a);
    box.appendChild(title);
    if (item.when) {
      var d = new Date(item.when), as = function (o) {
        if (zone) { o.timeZone = zone; }
        return d.toLocaleDateString('en-GB', o);
      };
      box.appendChild(el('p', 'cbm-more-date',
        as({ day: 'numeric', month: 'long', year: 'numeric' })));
    }
    return box;
  }

  function show(groups) {
    groups = groups.filter(function (g) { return g.items.length; });
    if (!groups.length) { return; }
    var block = el('div', 'cbm-more');
    groups.forEach(function (g, at) {
      var title = el('h3', 'cbm-more-heading', g.heading), row = el('div', 'cbm-more-row');
      if (at) { title.style.marginTop = '2em'; }
      g.items.forEach(function (x) { row.appendChild(card(x, g.label && g.label(x))); });
      block.appendChild(title);
      block.appendChild(row);
    });
    /* Two early posts carry a hand-made "Next in the Series"; not both. */
    var older = document.getElementById('cbm-next-in-series');
    if (older) { older.remove(); }
    home.appendChild(block);
  }

  function unique(names) {
    return names.filter(function (t, i, all) { return t && all.indexOf(t) === i; });
  }

  function run() {
    read(path + '?format=json').then(function (data) {
      if (!data.item) { return; }
      zone = data.website && data.website.timeZone;
      var me = describe(data.item), series = [], used = [me.id];
      if (!me.authors.length) { me.authors = byline(); }
      /* The series' own tag first, then any other the article has. */
      var tags = me.tags.filter(function (t) { return !has([me.series], t); });
      if (me.series) { tags.unshift(me.series); }
      var looking = me.series || me.stem
        ? each(tags, 'tag', function (items) {
            series = items.filter(function (x) {
              return x.id !== me.id && sameSeries(me, x);
            });
            return series.length > 0;
          })
        : Promise.resolve();

      function fill(g) {
        var want = series.length ? g.count : g.alone, out = [];
        var fresh = function (x) { return used.indexOf(x.id) < 0; };
        var done = function (label) {
          out.forEach(function (x) { used.push(x.id); });
          return { heading: g.heading, items: out, label: label };
        };
        if (!want) { return done(); }
        if (g.kind === 'next' || g.kind === 'series') {
          var parts = series.filter(fresh);
          out = g.kind === 'next' ? neighbours(me, parts, want)
            : parts.sort(order).slice(0, want);
          return done(g.kind === 'next' && function (x) {
            return order(x, me) >= 0 ? 'Next' : 'Earlier';
          });
        }
        var take = function (items) {
          items.filter(fresh).filter(function (x) {
            return !(g.kind === 'topic' && sameSeries(me, x)) &&
              !out.some(function (y) { return y.id === x.id; });
          }).sort(function (a, b) { return b.when - a.when; })
            .slice(0, want - out.length)
            .forEach(function (x) { out.push(x); });
          return out.length >= want;
        };
        var topics = unique(me.topics), names, also = [];
        if (g.kind === 'newest') { names = ['']; }
        else if (g.kind === 'tag') { names = also = [g.tag]; }
        else if (g.kind === 'author') { names = unique(me.authors); }
        else if (g.kind === 'scripture') {
          names = me.tags.filter(function (t) { return has(me.books, t); });
        } else { names = also = topics; }
        /* When no topic matches, whatever other tags it has. Never the
           series' or an author's name. */
        var rest = g.kind !== 'topic' ? [] : me.tags.filter(function (t) {
          return !has(topics, t) && !has([me.series], t) && !has(me.authors, t) &&
            !(me.stem && key(t) && me.stem.indexOf(key(t)) >= 0);
        });
        return each(names, 'tag', take)
          .then(function (full) { return full || each(also, 'category', take); })
          .then(function (full) { return full || each(rest, 'tag', take); })
          .then(function () { return done(); });
      }

      /* In order, so that no article is shown twice. */
      return looking.then(function () {
        return GROUPS.reduce(function (before, g) {
          return before.then(function (made) {
            return Promise.resolve(fill(g)).then(function (x) { return made.concat([x]); });
          });
        }, Promise.resolve([]));
      }).then(show);
    }).catch(function () {});       /* an article without it is still fine */
  }

  /* Nothing is fetched until the reader is nearing the end. */
  if (!window.IntersectionObserver) { run(); return; }
  var mark = el('div');
  home.appendChild(mark);
  var watch = new IntersectionObserver(function (seen) {
    if (seen.some(function (x) { return x.isIntersecting; })) {
      watch.disconnect();
      mark.remove();
      run();
    }
  }, { rootMargin: '1500px 0px' });
  watch.observe(mark);
})();
</script>"""


def more_script(opts=None):
    """The one script, for the whole site, that ends each article with others."""
    import json
    opts = opts if opts is not None else options()
    groups = [{key: row[key] for key in ("heading", "kind", "tag", "count", "alone")}
              for row in opts["groups"] if row["on"]]
    listed = ",\n    ".join(json.dumps(g, ensure_ascii=False).replace("<", "\\u003c")
                            for g in groups)
    return (MORE_SCRIPT.replace("__VERSION__", VERSION)
            .replace("__GROUPS__", "[\n    " + listed + "\n  ]"))


HEB = re.compile(r'[\u0590-\u05FF\uFB1D-\uFB4F]')
GRK = re.compile(r'[\u0370-\u03FF\u1F00-\u1FFF]')
LAT = re.compile(r'[A-Za-z]')


def _style_key(name):
    """Style names compared without case, spaces or punctuation, so the
    "Side-Bar" InDesign writes is the "Side Bar" in Word."""
    return re.sub(r"[\W_]+", "", str(name or "")).lower()


def role_of(name, opts=None):
    """
    Which rule a style or class name falls under: the rule's id, or
    "head-..." for a paragraph that goes above the code. An exact name always
    wins; then, for rules that allow it, a name containing one of theirs, so
    "Verse Block" is verse. Rules the editor added are tried first.
    """
    opts = opts or options()
    rules = opts.get("style_rules") or merged_rules(None)
    rules = ([r for r in rules if r["id"] not in BUILTIN_RULES]
             + [r for r in rules if r["id"] in BUILTIN_RULES])
    # InDesign adds override classes after the style's own.
    keys = {_style_key(name)} | {_style_key(part) for part in str(name or "").split()
                                 if "-" in part or "_" in part}
    for row in opts.get("header") or merged_header(None):
        if row["on"] and row["id"] not in COMPUTED_HEADER \
                and keys & {_style_key(n) for n in row["names"]}:
            return "head-" + row["id"]
    for rule in rules:
        if keys & {_style_key(n) for n in rule["names"]}:
            return rule["id"]
    for key in keys & set(META_FIELDS):
        return "meta-" + META_FIELDS[key]
    whole = _style_key(name)
    for rule in rules:
        for wanted in map(_style_key, rule["names"]) if rule["similar"] else ():
            # A subtitle is not a title.
            seen = whole if "subtitle" in wanted else whole.replace("subtitle", "|")
            if wanted and wanted in seen:
                return rule["id"]
    return None


def plain(node):
    t = node.get_text(" ", strip=True) if isinstance(node, Tag) else str(node)
    return re.sub(r"\s+", " ", t).strip()


def norm(text):
    t = (text.replace("\u00a0", " ").replace("\u2019", "'").replace("\u2018", "'")
             .replace("\u201c", '"').replace("\u201d", '"')
             .replace("\u2013", "-").replace("\u2014", "-"))
    return re.sub(r"\s+", " ", t).strip().lower()


def fragments(text):
    """Split a quote on ellipses and drop [bracketed] additions, longest first."""
    n = re.sub(r"\[[^\]]*\]", "", norm(text))
    parts = re.split(r"\u2026|\.\s*\.\s*\.", n)
    out = [p.strip(" .,;:\"'") for p in parts]
    return sorted([p for p in out if len(p.split()) >= 4], key=len, reverse=True)


# ---------------------------------------------------------------- readers ---

def read_docx(path, opts=None):
    """
    Word -> HTML, with house styles mapped to marker elements.

    Pictures are kept aside rather than written into the page: the reader's
    habit is to encode each one as text inside the HTML, which turns a
    one-megabyte photograph into a megabyte of article.
    """
    opts = opts or options()
    quoted = lambda name: name.replace("\\", "\\\\").replace("'", "\\'")
    rules = []
    for style in docx_style_names(path):
        role = role_of(style, opts)
        if role:
            rules.append(f"p[style-name='{quoted(style)}'] => div.cbm-{role}:fresh")
    # Word applies a linked style as its "Blurb Char" half when the text is
    # selected without the paragraph mark. It looks identical in Word, so mark
    # the runs and let apply_docx_run_roles decide what the paragraph is.
    for style in docx_style_names(path, "character"):
        base = re.sub(r"\s+(Char|Car)$", "", style)
        role = role_of(base, opts) if base != style else None
        if role:
            rules.append(f"r[style-name='{quoted(style)}'] => span.cbm-run-{role}")
    # After the rules above, so that one naming "Heading 2" is obeyed.
    rules += [f"p[style-name='Heading {i}'] => h{i}:fresh" for i in range(1, 7)]
    rules.append("p[style-name='Caption'] => div.cbm-caption:fresh")

    kept = []

    def keep(image):
        index = len(kept)
        extension = {
            "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif",
            "image/tiff": "tif", "image/bmp": "bmp", "image/x-emf": "emf",
            "image/webp": "webp",
        }.get(image.content_type, "img")
        with image.open() as handle:
            data = handle.read()
        name = f"image{index + 1}.{extension}"
        kept.append({"name": name, "data": data, "type": image.content_type,
                     "alt": (getattr(image, "alt_text", "") or "").strip()})
        return {"src": name, "data-cbm-picture": str(index)}

    with open(path, "rb") as fh:
        result = mammoth.convert_to_html(
            fh, style_map="\n".join(rules),
            convert_image=mammoth.images.img_element(keep))
    return result.value, [str(m) for m in result.messages], kept


def docx_style_names(path, kind="paragraph"):
    """Every style name of one kind (paragraph or character) in the document."""
    from html import unescape
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/styles.xml").decode("utf-8", "replace")
    except Exception:
        return []
    names = []
    for m in re.finditer(r"<w:style\b[^>]*w:type=\"%s\"[^>]*>(.*?)</w:style>" % kind, xml, re.S):
        nm = re.search(r'<w:name w:val="([^"]+)"', m.group(1))
        if nm:
            names.append(unescape(nm.group(1)))
    return names


def read_indesign(path):
    """InDesign export -> HTML, with its stylesheet read for character roles."""
    html = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")
    roles = {}
    link = re.search(r'<link[^>]*href="([^"]+\.css)"', html)
    css_found = False
    if link:
        css_path = pathlib.Path(path).parent.joinpath(*link.group(1).split("/"))
        if css_path.exists():
            css_found = True
            css = css_path.read_text(encoding="utf-8", errors="replace")
            for name, body in re.findall(r"\.([A-Za-z_][\w\-]*)\s*\{([^}]*)\}", css):
                b = body.lower()
                if re.search(r"font-style:\s*italic", b):          roles[name] = "em"
                elif re.search(r"font-weight:\s*(bold|700)", b):   roles[name] = "strong"
                elif re.search(r"vertical-align:\s*super", b):     roles[name] = "sup"
                elif re.search(r"white-space:\s*nowrap", b):       roles[name] = "nowrap"
    # InDesign tags No Break runs but often writes no rule for them.
    for cls in re.findall(r'class="([^"]+)"', html):
        for part in cls.split():
            if re.match(r"(?i)^no.?break$", part):
                roles[part] = "nowrap"
    return html, roles, css_found


# ------------------------------------------------------------ normalising ---

def apply_indesign_roles(soup, roles, opts=None):
    """Turn InDesign's meaningless class names into real markup."""
    # No Break first, keeping the span so other classes on it still apply.
    for span in soup.find_all("span"):
        classes = span.get("class") or []
        if any(roles.get(c) == "nowrap" for c in classes):
            for t in span.find_all(string=True):
                t.replace_with(str(t).replace(" ", "\u00a0"))
    # Character styles -> em / strong / sup
    for span in list(soup.find_all("span")):
        classes = span.get("class") or []
        role = next((roles.get(c) for c in classes if roles.get(c) in ("em", "strong", "sup")), None)
        if role:
            span.name = role
            del span["class"]
    # Paragraph styles -> headings and roles. InDesign's Heading-1 is the
    # article's top section level, which is h2 here: the page title is
    # supplied by Squarespace, not by the article.
    heading_for = {"heading-1": "h2", "heading-2": "h3", "heading-3": "h4",
                   "heading-4": "h5"}
    for p in soup.find_all("p"):
        name = " ".join(p.get("class") or []).lower()
        role = role_of(name, opts)
        hit = next((tag for key, tag in heading_for.items() if key in name), None)
        if hit and not role:
            p.name = hit
            del p["class"]
            continue
        if role:
            p["data-role"] = role
        if p.has_attr("class"):
            del p["class"]
    # Drop the frame wrappers and any leftover classes
    for div in list(soup.find_all("div")):
        div.unwrap()
    for el in soup.find_all(True):
        for attr in ("class", "lang"):
            if el.has_attr(attr) and attr == "class":
                del el[attr]


def apply_docx_roles(soup):
    """mammoth wrote marker divs; convert them to tagged paragraphs."""
    for div in list(soup.find_all("div")):
        classes = div.get("class") or []
        marker = next((c[4:] for c in classes if c.startswith("cbm-")), None)
        if not marker:
            div.unwrap()
            continue
        inner = div.find(["p", "blockquote"])
        text_holder = inner if inner else div
        new = soup.new_tag("p")
        new["data-role"] = marker
        for child in list(text_holder.contents):
            new.append(child.extract())
        div.replace_with(new)


def apply_docx_run_roles(soup):
    """
    A paragraph whose text is all in "Blurb Char" (or another linked half of
    a house style) is that paragraph style. Applied to only part of one, it
    stays body text and is reported, rather than vanishing without a word.
    Footnote callouts are ignored when deciding, since they sit outside.
    """
    promoted, partial = [], []
    for p in soup.find_all("p"):
        runs = [s for s in p.find_all("span")
                if any(c.startswith("cbm-run-") for c in s.get("class") or [])]
        if not runs:
            continue
        roles = {c[8:] for s in runs for c in s["class"] if c.startswith("cbm-run-")}
        outside = "".join(
            str(t) for t in p.find_all(string=True)
            if not any(isinstance(a, Tag) and (a in runs or a.name == "sup")
                       for a in t.parents))
        for s in runs:
            s.unwrap()
        role = roles.pop() if len(roles) == 1 else None
        if role and not p.has_attr("data-role") and not outside.strip():
            p["data-role"] = role
            promoted.append(role)
        elif not p.has_attr("data-role"):
            partial.append(plain(p)[:60])
    return promoted, partial


def apply_rules(soup, opts):
    """
    Each marked paragraph becomes what its rule says. Those with a part to
    play later keep a data-role naming it; the rest are finished here.
    Returns the ids of the rules that were used, and what to report.
    """
    rules = {rule["id"]: rule for rule in opts["style_rules"]}
    used, dropped, log = set(), {}, []
    for p in soup.find_all("p", attrs={"data-role": True}):
        rule = rules.get(p["data-role"])
        if rule is None:
            continue                       # a caption, or bound for the header
        used.add(rule["id"])
        action = rule["action"]
        if action in ("h2", "h3", "h4"):
            p.name = action
            del p["data-role"]
        elif action == "body":
            del p["data-role"]
        elif action in OWN_CLASS_ACTIONS:
            del p["data-role"]
            p["data-own"] = rule["id"]
        elif action == "drop":
            name = rule["names"][0] if rule["names"] else rule["id"]
            dropped[name] = dropped.get(name, 0) + 1
            if has_note(p):
                log.append(f"WARNING a {name} paragraph left out had a footnote, "
                           "which is still in the notes")
            p.decompose()
        else:
            p["data-role"] = action
    for name, count in dropped.items():
        log.append(f"left out {count} paragraph(s) in the {name} style, as set")
    return used, log


def has_note(p):
    return any(a.find_parent("sup") for a in p.find_all("a", href=re.compile("^#")))


def lift_header_text(soup, opts):
    """Take out the paragraphs meant for above the code. Returns id -> text."""
    found, log = {}, []
    for row in opts["header"]:
        for p in soup.find_all("p", attrs={"data-role": "head-" + row["id"]}):
            if has_note(p):
                log.append(f"WARNING the {row['heading']} paragraph had a footnote, "
                           "which is still in the notes")
            for sup in p.find_all("sup"):
                sup.decompose()
            found[row["id"]] = (found.get(row["id"], "") + " " + plain(p)).strip()
            p.decompose()
    return found, log


def lift_metadata(soup):
    """Take out the lines that describe the article. Returns field -> text."""
    found = {}
    for p in soup.find_all("p", attrs={"data-role": re.compile("^meta-")}):
        field = p["data-role"][5:]
        joined = "; ".join(x for x in (found.get(field), plain(p)) if x)
        found[field] = joined
        p.decompose()
    return found


def tidy(soup):
    """
    Clear out what the exporters leave behind: empty spans, and the anchor
    points InDesign drops in for its own cross-references, which nothing in
    a converted article links to.
    """
    for a in list(soup.find_all("a")):
        if not a.get("href") and not a.get_text(strip=True) and not a.find(True):
            a.decompose()
    for span in list(soup.find_all("span")):
        if not span.attrs:
            span.unwrap()
    for p in list(soup.find_all("p")):
        if not p.get_text(strip=True) and not p.find(["img", "br", "svg"]):
            p.decompose()


def label_front_matter(soup, opts):
    """Recognise 'Title:', 'Author:' and 'Blurb:' labels before the first
    heading, and the names of anything else wanted above the code."""
    labels = {"title": "title", "author": "author", "author bio": "author_bio",
              "blurb": "blurb"}
    for row in opts["header"]:
        if row["on"] and row["id"] not in COMPUTED_HEADER:
            for name in row["names"]:
                labels.setdefault(name.lower(), "head-" + row["id"])
    for name, field in META_FIELDS.items():
        labels.setdefault(name, "meta-" + field)
    pattern = re.compile(r"(?i)^(%s)\s*:\s*(.*)$" % "|".join(
        re.escape(n) for n in sorted(labels, key=len, reverse=True)))
    for p in soup.find_all("p"):
        if p.find_previous(["h1", "h2", "h3", "h4", "h5", "h6"]):
            break
        if p.has_attr("data-role") or p.has_attr("data-own"):
            continue
        text = plain(p)
        m = pattern.match(text)
        if not m:
            continue
        p["data-role"] = labels[m.group(1).lower()]
        p.clear()
        p.append(NavigableString(m.group(2)))


def fix_self_links(soup):
    """InDesign writes footnote links as file.html#id; make them plain anchors."""
    for a in soup.find_all("a", href=True):
        a["href"] = re.sub(r'^[^"/?#:]+\.html#', "#", a["href"])


# ---------------------------------------------------------------- features ---

def tidy_footnote_callouts(soup):
    """
    The raised number in the text.

    Two things to undo. The Word reader brackets every reference, giving
    "[1]" where house style wants a bare numeral. And a reference that an
    author also superscripted by hand arrives wrapped twice, which shrinks
    the number to almost nothing.
    """
    brackets = nested = 0
    for sup in list(soup.find_all("sup")):
        inner = sup.find("sup")
        while inner is not None:
            inner.unwrap()
            nested += 1
            inner = sup.find("sup")
    for link in soup.find_all("a", href=True):
        if not link.find_parent("sup"):
            continue
        text = link.get_text()
        stripped = re.sub(r"^\s*\[\s*(.+?)\s*\]\s*$", r"\1", text)
        if stripped != text:
            link.string = stripped
            brackets += 1
    return brackets, nested


def number_footnotes(soup):
    """Make each footnote's number the link back to its callout."""
    notes = [li for li in soup.find_all("li") if re.search(r"(fn\d|footnote)", li.get("id") or "")]
    linked = 0
    for li in notes:
        fid = li["id"]
        # the callout that points here
        ref = soup.find("a", href="#" + fid)
        if ref is not None and not ref.get("id"):
            ref["id"] = "ref-" + fid
        back_target = ref.get("id") if ref is not None else None
        # remove any existing back-link (Pandoc's arrow, InDesign's number)
        number = None
        for a in list(li.find_all("a", href=True)):
            href = a["href"]
            if href.startswith("#") and ("backlink" in href or "fnref" in href or "ref-" in href):
                txt = plain(a)
                if re.fullmatch(r"\d+", txt):
                    number = txt
                if not back_target:
                    back_target = href.lstrip("#")
                a.decompose()
        if number is None:
            number = str(notes.index(li) + 1)
        # strip a stray full stop left behind by InDesign's "1." construction
        first = li.find(string=True)
        if first and re.match(r"^\s*\.\s*", str(first)):
            first.replace_with(re.sub(r"^\s*\.\s*", " ", str(first)))
        if not back_target:
            continue
        target = li.find("p") or li
        link = soup.new_tag("a", href="#" + back_target)
        link["class"] = ["footnote-back"]
        link.string = f"{number}."
        target.insert(0, NavigableString("\u00a0"))
        target.insert(0, link)
        linked += 1
    # the list itself shows no automatic numbers
    for li in notes:
        ol = li.find_parent("ol")
        if ol is not None:
            ol["class"] = ["cbm-footnotes"]
    return linked


def outbound_links_new_tab(soup):
    n = 0
    for a in soup.find_all("a", href=True):
        if re.match(r"https?://", a["href"]) and not a.get("target"):
            a["target"] = "_blank"
            a["rel"] = "noopener"
            n += 1
    return n


def style_headings(soup):
    heads = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    if len([h for h in heads if h.name == "h1"]) > 1:
        for h in sorted(heads, key=lambda x: x.name, reverse=True):
            level = int(h.name[1])
            if level < 6:
                h.name = f"h{level + 1}"
    counts = {}
    for h in soup.find_all(["h2", "h3", "h4"]):
        counts[h.name] = counts.get(h.name, 0) + 1
    return counts


HEBREW_RUN = re.compile(
    r"[\u0590-\u05FF\uFB1D-\uFB4F]+"
    r"(?:[\s\u00a0\u05BE\u05C0\u05C3\u05C6-]+[\u0590-\u05FF\uFB1D-\uFB4F]+)*")

SKIP_INSIDE = {"style", "script", "svg", "code", "pre"}


def tag_inline_hebrew(soup):
    """
    Wrap Hebrew inside an otherwise English sentence in <span lang="he">.

    Whole Hebrew paragraphs are handled separately. This catches the single
    word or phrase, which is the common case in these articles and which a
    paragraph-level rule cannot reach.
    """
    wrapped = 0
    for text in list(soup.find_all(string=True)):
        parent = text.parent
        if parent is None or parent.name in SKIP_INSIDE:
            continue
        if parent.find_parent(attrs={"lang": "he"}) or parent.get("lang") == "he":
            continue
        value = str(text)
        if not HEB.search(value):
            continue
        pieces, last = [], 0
        for m in HEBREW_RUN.finditer(value):
            if m.start() > last:
                pieces.append(NavigableString(value[last:m.start()]))
            span = soup.new_tag("span")
            span["lang"] = "he"
            span.string = m.group(0)
            pieces.append(span)
            wrapped += 1
            last = m.end()
        if last < len(value):
            pieces.append(NavigableString(value[last:]))
        if pieces:
            text.replace_with(*pieces)
    return wrapped


def mark_languages(soup):
    """A mostly-Hebrew paragraph reads right to left; Greek is tagged only."""
    rtl = 0
    for p in soup.find_all("p"):
        if p.get("lang"):
            continue
        t = plain(p)
        heb, grk, lat = len(HEB.findall(t)), len(GRK.findall(t)), len(LAT.findall(t))
        if heb > lat and heb > 0:
            p["lang"], p["dir"] = "he", "rtl"
            rtl += 1
        elif grk > lat and grk > 0:
            p["lang"] = "el"
    return rtl


# ------------------------------------------------------------- pull quotes ---

def pdf_name_from(source):
    """A sensible PDF name suggested from the article's own file name."""
    stem = re.sub(r"^\d{8}_\d{4}_", "", pathlib.Path(source).stem)
    stem = re.sub(r"\s*\((?:house styles|with pictures)\)\s*", "", stem)
    stem = re.sub(r"[\[\]]", "", stem)
    stem = re.sub(r"[^A-Za-z0-9]+", "-", stem).strip("-")
    return (stem or "article") + ".pdf"


def build_pdf_link(soup, opts, filename):
    """
    A link to the article as a PDF.

    Squarespace serves an uploaded file from /s/, so the address follows
    from the file name. Whoever uploads it must use exactly that name, which
    is why it is also printed above the code.
    """
    if not filename:
        return None
    name = pathlib.Path(str(filename).strip()).name
    if not name:
        return None
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    base = (opts.get("pdf_base") or PDF_BASE)
    para = soup.new_tag("p")
    para["class"] = ["cbm-pdf"]
    link = soup.new_tag("a", href=base.rstrip("/") + "/" + name)
    link["class"] = ["cbm-pdf-link"]
    link.string = style_values(opts).get("pdf_label") or "PDF"
    para.append(link)
    return para, name


def build_byline(soup, opts):
    """
    "By Chris Burnett, Scott Callaham, Kyle Dunham and Josh Sherrill", each
    name linked to that author's profile page. The names and their order come
    from the Word Author style; the link is the name slugified, so the article
    and the page agree without anything being looked up.
    """
    source = soup.find("p", attrs={"data-role": "author"})
    if source is None:
        return None, []
    names = split_authors(plain(source))
    source.decompose()
    if not names:
        return None, []
    base = opts.get("profile_base") or PROFILE_BASE
    para = soup.new_tag("p")
    para["class"] = ["cbm-byline"]
    para.append(NavigableString("By "))
    for index, name in enumerate(names):
        if index:
            if index == len(names) - 1:
                para.append(NavigableString(" and " if len(names) == 2 else ", and "))
            else:
                para.append(NavigableString(", "))
        link = soup.new_tag("a", href=base.rstrip("/") + "/" + author_slug(name))
        link.string = name
        para.append(link)
    return para, names


def build_figures(soup, pictures):
    """
    Turn each picture into a figure that says what belongs there.

    Nothing is embedded. The article carries a marked block naming the file,
    which is replaced with the real picture once it has been uploaded and has
    an address. A caption beside the picture in Word comes with it.
    """
    made, missing_alt = [], []
    for image in list(soup.find_all("img")):
        index = image.get("data-cbm-picture")
        detail = {}
        if index is not None and index.isdigit() and int(index) < len(pictures):
            detail = pictures[int(index)]
        filename = detail.get("name") or pathlib.Path(
            str(image.get("src") or "image")).name
        alt = (image.get("alt") or detail.get("alt") or "").strip()

        figure = soup.new_tag("figure")
        classes = ["cbm-figure"]
        side = detail.get("side")
        if side:
            classes.append(f"cbm-figure-{side}")
        figure["class"] = classes
        percent = detail.get("percent")
        if percent and percent < 100:
            # Per-picture geometry, not house styling: it belongs to this one
            # photograph and cannot live in a shared stylesheet.
            figure["style"] = f"width:{percent}%"
        figure["data-cbm-file"] = filename
        if alt:
            figure["data-cbm-alt"] = alt
        else:
            missing_alt.append(filename)

        slot = soup.new_tag("div")
        slot["class"] = ["cbm-image-missing"]
        size = ""
        if detail.get("width_in"):
            size = f" \u2014 {detail['width_in']} \u00d7 {detail['height_in']} in"
        strong = soup.new_tag("strong")
        strong.string = "PICTURE GOES HERE"
        slot.append(strong)
        slot.append(NavigableString(filename + size))
        note = soup.new_tag("span")
        note.string = "Replace this block with the picture, or delete it."
        slot.append(note)
        figure.append(slot)

        # A wrapped picture is anchored to a paragraph of text in Word, but a
        # <figure> cannot sit inside a <p>: the browser would split it, leaving
        # the text bare. So it goes just before its paragraph, whose text then
        # flows round it. A Word caption either side comes with it.
        holder = image.find_parent("p")
        target = holder if holder is not None else image
        in_text = holder is not None and bool(holder.get_text(strip=True))
        caption = None
        for probe in (target.find_next_sibling(), target.find_previous_sibling()):
            if isinstance(probe, Tag) and probe.get("data-role") == "caption":
                caption = probe
                break
        if caption is not None:
            cap = soup.new_tag("figcaption")
            for child in list(caption.contents):
                cap.append(child.extract())
            figure.append(cap)
            caption.decompose()

        if in_text:
            image.decompose()
            target.insert_before(figure)
        else:
            target.replace_with(figure)
        made.append(figure)
    return made, missing_alt


def share_row(soup, classes=("cbm-share",)):
    """The three icons, in a paragraph. Used by pull quotes and by the
    article-wide row, so they cannot drift apart."""
    row = soup.new_tag("p")
    row["class"] = list(classes)
    for cls, icon, label in (("cbm-share-x", "x", "Share on X"),
                             ("cbm-share-fb", "fb", "Share on Facebook"),
                             ("cbm-share-email", "email", "Share by email")):
        a = soup.new_tag("a", href="#")
        a["class"] = [cls]
        a["title"] = label
        a["aria-label"] = label
        if cls != "cbm-share-email":
            a["target"], a["rel"] = "_blank", "noopener"
        a.append(BeautifulSoup(ICONS[icon], "html.parser"))
        row.append(a)
    return row


def build_pull_quotes(soup):
    """Turn tagged paragraphs into aside blocks with share links."""
    made = []
    for p in list(soup.find_all("p", attrs={"data-role": re.compile(r"^pull")})):
        role = p["data-role"]
        inner = p.find("blockquote") or p.find("p")
        content = inner if inner is not None else p
        aside = soup.new_tag("aside")
        aside["class"] = ["cbm-pullquote"]
        if role in ("pull_left", "pull_right"):
            aside["data-side"] = role.split("_")[1]
        text_p = soup.new_tag("p")
        text_p["class"] = ["cbm-pullquote-text"]
        for child in list(content.contents):
            text_p.append(child.extract())
        aside.append(text_p)
        aside.append(share_row(soup))
        p.replace_with(aside)
        made.append(aside)
    return made


def relocate_pull_quotes(soup, quotes):
    """
    InDesign pushes unanchored frames out of the article, so quotes arrive in a
    heap - before the first heading or after the last. Match each to the
    paragraph it quotes and move it there. Quotes an editor placed are left be.
    """
    if not quotes:
        return 0, []
    blocks = [el for el in soup.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6",
                                          "blockquote", "aside", "section", "ol"])
              if el.find_parent("aside") is None and el.find_parent("li") is None]
    heads = [i for i, el in enumerate(blocks) if re.fullmatch(r"h[1-6]", el.name)]
    idx = {id(el): i for i, el in enumerate(blocks)}
    positions = [idx[id(q)] for q in quotes if id(q) in idx]
    if not heads or not positions:
        return 0, []
    piled = all(p > heads[-1] for p in positions) or all(p < heads[0] for p in positions)
    # a quote already sitting after the paragraph it quotes is where it belongs
    if piled:
        all_home = True
        for q in quotes:
            prev = q.find_previous("p")
            body = norm(plain(prev)) if prev is not None else ""
            text = plain(q.find("p", class_="cbm-pullquote-text"))
            if not any(f in body for f in fragments(text)):
                all_home = False
        if all_home:
            piled = False
    if not piled:
        return 0, []
    paragraphs = [el for el in blocks if el.name == "p"
                  and el.find_parent("aside") is None
                  and not el.has_attr("data-role")]
    moved, orphans = 0, []
    for q in quotes:
        text = plain(q.find("p", class_="cbm-pullquote-text"))
        target = None
        for frag in fragments(text):
            for para in paragraphs:
                if frag in norm(plain(para)):
                    target = para
                    break
            if target is not None:
                break
        if target is None:
            orphans.append(q)
            continue
        # A quote beside the final paragraph has nothing to wrap it and
        # would hang below the article, so it goes above that paragraph
        # instead of after it.
        if target is paragraphs[-1]:
            target.insert_before(q.extract())
        else:
            target.insert_after(q.extract())
        moved += 1
    return moved, orphans


def alternate_sides(soup):
    n = 0
    for aside in soup.find_all("aside", class_="cbm-pullquote"):
        side = aside.get("data-side")
        if not side:
            n += 1
            side = "left" if n % 2 == 1 else "right"
        if aside.has_attr("data-side"):
            del aside["data-side"]
        aside["class"] = ["cbm-pullquote", f"cbm-pq-{side}"]


# ------------------------------------------------------------ assembly -----

def reading_minutes(soup, per_minute=200):
    clone = BeautifulSoup(str(soup), "html.parser")
    for el in clone.find_all(["aside", "section"]):
        el.decompose()
    for el in clone.find_all("p", attrs={"data-role": True}):
        el.decompose()
    for el in clone.find_all("ol"):
        if el.find("li", id=re.compile(r"(fn\d|footnote)")):
            el.decompose()
    words = [w for w in re.split(r"\s+", clone.get_text(" ")) if re.search(r"\w", w)]
    return len(words), max(1, math.ceil(len(words) / max(1, per_minute))) if words else 0


def footnote_start(soup):
    """The element the footnotes begin with, whichever track produced them."""
    li = soup.find("li", id=re.compile(r"(fn\d|footnote)"))
    if li is None:
        return None
    node = li.find_parent("ol") or li
    for _ in range(3):
        parent = node.parent
        if isinstance(parent, Tag) and parent.name in ("section", "aside", "div"):
            node = parent
        else:
            break
    prev = node.find_previous_sibling()
    if isinstance(prev, Tag) and prev.name == "hr":
        node = prev
    return node


def rule(soup):
    hr = soup.new_tag("hr")
    hr["class"] = ["cbm-rule"]
    return hr


def assemble(soup, opts, pdf_file=None):
    """
    Lift the title and author out, then rebuild the article in the order the
    settings ask for. The body is always present but may be moved; the
    footnotes always come last, because they are generated from the body.
    """
    meta = {"title": "", "author": "", "authors": [], "pdf": ""}
    author_el = soup.find("p", attrs={"data-role": "author"})
    if author_el is not None:
        meta["author"] = plain(author_el)
    byline, names = (None, [])
    if opts["include"].get("byline"):
        byline, names = build_byline(soup, opts)
    else:
        if author_el is not None:
            author_el.decompose()
    meta["authors"] = names or split_authors(meta["author"])
    title_el = soup.find("p", attrs={"data-role": "title"})
    if title_el is not None:
        meta["title"] = plain(title_el)
        title_el.decompose()

    for role, cls in (("blurb", "cbm-blurb"), ("note", "cbm-note"),
                      ("verse", "cbm-verse")):
        for el in soup.find_all("p", attrs={"data-role": role}):
            el["class"] = [cls]
            del el["data-role"]
    for el in soup.find_all("p", attrs={"data-role": "quote"}):
        el.name = "blockquote"
        del el["data-role"]

    own = {}
    for row in opts["style_rules"]:
        if row["action"] in OWN_CLASS_ACTIONS:
            els = soup.find_all("p", attrs={"data-own": row["id"]})
            for el in els:
                el["class"] = [row["css_class"]]
                del el["data-own"]
            if row["action"] == "block":
                own[own_block(row)] = els

    words, minutes = reading_minutes(soup, opts.get("words_per_minute", 200))

    # Collect the movable blocks out of the flow.
    blocks = {}
    blocks["byline"] = [byline] if byline is not None else []
    blocks["pdf"] = []
    if opts["include"].get("pdf") and pdf_file:
        made = build_pdf_link(soup, opts, pdf_file)
        if made is not None:
            blocks["pdf"] = [made[0]]
            meta["pdf"] = made[1]
    blocks["blurb"] = [el.extract() for el in soup.find_all("p", class_="cbm-blurb")]
    meta["blurb"] = " ".join(plain(el) for el in blocks["blurb"])
    for name, els in own.items():
        blocks[name] = [el.extract() for el in els]
    blocks["note"] = [el.extract() for el in soup.find_all("p", class_="cbm-note")]
    bios = soup.find_all("p", attrs={"data-role": "author_bio"})
    for el in bios:
        el["class"] = ["cbm-bio"]
        del el["data-role"]
    blocks["bio"] = [el.extract() for el in bios]

    read_p = soup.new_tag("p")
    read_p["class"] = ["cbm-read"]
    read_p.append(BeautifulSoup(CLOCK, "html.parser"))
    read_p.append(NavigableString(f"{minutes} min read"))
    blocks["read"] = [read_p]
    blocks["share"] = [share_row(soup, ("cbm-share", "cbm-share-article"))]

    # Whatever is left is the body, with the footnotes pulled off the end.
    footnotes = []
    start = footnote_start(soup)
    if start is not None:
        node = start
        while node is not None:
            nxt = node.next_sibling
            footnotes.append(node.extract())
            node = nxt
    body = [el for el in list(soup.contents)]
    for el in body:
        el.extract()
    blocks["body"] = body

    # Rebuild in order, with a rule wherever the body meets something else.
    order = [b for b in opts["order"] if opts["include"].get(b)]
    for index, name in enumerate(order):
        nodes = blocks.get(name) or []
        if not nodes:
            continue
        previous = order[index - 1] if index else None
        if previous and (previous == "body") != (name == "body"):
            soup.append(rule(soup))
        for node in nodes:
            soup.append(node)
    for node in footnotes:
        soup.append(node)

    meta["blocks"] = {name for name, nodes in blocks.items() if nodes}
    return meta, words, minutes


def missing_styles(opts, used, meta):
    """
    What the article should have had but did not. The usual cause is the
    style being lost in Word while its look stayed, which nothing on the
    page betrays, so it is said plainly.
    """
    found = {rule["action"] for rule in opts["style_rules"] if rule["id"] in used}
    block_for = {"blurb": "blurb", "note": "note", "author_bio": "bio"}
    out = []
    for rule in opts["style_rules"]:
        action = rule["action"]
        if not rule["expected"] or not rule["names"]:
            continue
        name = rule["names"][0]
        style = f"{name} style"
        if action in ("title", "author"):
            if meta[action]:
                continue
            style += f", or a line starting “{action.capitalize()}:”"
        else:
            block = own_block(rule) if action == "block" else block_for.get(action)
            if block and (not opts["include"].get(block) or block in meta["blocks"]):
                continue
            shared = action not in OWN_CLASS_ACTIONS + ("body", "drop")
            if rule["id"] in used or (shared and action in found):
                continue
        out.append((name, style))
    return out


# ------------------------------------------------------------- scripture ---
# name, chapters, then the abbreviations in common use (SBL, Chicago, Word's
# own habits), without full stops.

BIBLE = [
    ("Genesis", 50, "Gen Gn"), ("Exodus", 40, "Exod Exo Ex"), ("Leviticus", 27, "Lev Lv"),
    ("Numbers", 36, "Num Nm"), ("Deuteronomy", 34, "Deut Dt"), ("Joshua", 24, "Josh Jos"),
    ("Judges", 21, "Judg Jdg"), ("Ruth", 4, "Ru"), ("1 Samuel", 31, "Sam Sm"),
    ("2 Samuel", 24, "Sam Sm"), ("1 Kings", 22, "Kgs Kgs Ki"), ("2 Kings", 25, "Kgs Ki"),
    ("1 Chronicles", 29, "Chron Chr"), ("2 Chronicles", 36, "Chron Chr"), ("Ezra", 10, "Ezr"),
    ("Nehemiah", 13, "Neh"), ("Esther", 10, "Esth Est"), ("Job", 42, "Jb"),
    ("Psalms", 150, "Psalm Pss Psa Ps"), ("Proverbs", 31, "Prov Prv Pr"),
    ("Ecclesiastes", 12, "Eccles Eccl Ecc"),
    ("Song of Songs", 8, "Song_of_Solomon Canticles Song"), ("Isaiah", 66, "Isa Is"),
    ("Jeremiah", 52, "Jer"), ("Lamentations", 5, "Lam"), ("Ezekiel", 48, "Ezek Ezk"),
    ("Daniel", 12, "Dan Dn"), ("Hosea", 14, "Hos"), ("Joel", 3, "Jl"), ("Amos", 9, "Am"),
    ("Obadiah", 1, "Obad Ob"), ("Jonah", 4, "Jon"), ("Micah", 7, "Mic"), ("Nahum", 3, "Nah"),
    ("Habakkuk", 3, "Hab"), ("Zephaniah", 3, "Zeph"), ("Haggai", 2, "Hag"),
    ("Zechariah", 14, "Zech"), ("Malachi", 4, "Mal"), ("Matthew", 28, "Matt Mat Mt"),
    ("Mark", 16, "Mk"), ("Luke", 24, "Lk"), ("John", 21, "Jn"), ("Acts", 28, "Ac"),
    ("Romans", 16, "Rom"), ("1 Corinthians", 16, "Cor"), ("2 Corinthians", 13, "Cor"),
    ("Galatians", 6, "Gal"), ("Ephesians", 6, "Eph"), ("Philippians", 4, "Phil"),
    ("Colossians", 4, "Col"), ("1 Thessalonians", 5, "Thess Thes"),
    ("2 Thessalonians", 3, "Thess Thes"), ("1 Timothy", 6, "Tim Tm"),
    ("2 Timothy", 4, "Tim Tm"), ("Titus", 3, "Tit"), ("Philemon", 1, "Philem Phlm"),
    ("Hebrews", 13, "Heb"), ("James", 5, "Jas"), ("1 Peter", 5, "Pet Pt"),
    ("2 Peter", 3, "Pet Pt"), ("1 John", 5, "Jn"), ("2 John", 1, "Jn"), ("3 John", 1, "Jn"),
    ("Jude", 1, ""), ("Revelation", 22, "Rev Rv"),
]
BOOK_ORDER = {name: index for index, (name, _c, _a) in enumerate(BIBLE)}
BOOK_CHAPTERS = {name: chapters for name, chapters, _a in BIBLE}
_ORDINALS = {"1": "1|I|First", "2": "2|II|Second", "3": "3|III|Third"}


def _bible_patterns():
    """Pattern for any book name, and spelling -> (book, is it the full name)."""
    spellings, options_ = {}, []
    for name, _chapters, short in BIBLE:
        number, _, stem = name.partition(" ") if name[0].isdigit() else ("", "", name)
        for index, word in enumerate([stem] + short.split()):
            word = word.replace("_", " ")
            full = index == 0 or word in ("Psalm", "Song of Solomon")
            for prefix in (_ORDINALS[number].split("|") if number else [""]):
                spellings[(prefix + " " + word).strip()] = (name, full)
    for spelling in sorted(spellings, key=len, reverse=True):
        options_.append(re.escape(spelling).replace("\\ ", r"\s*" if spelling[0].isdigit()
                                                    else r"\s+"))
    return "|".join(options_), {re.sub(r"\s+", "", k): v for k, v in spellings.items()}


_BOOKS, _SPELLINGS = _bible_patterns()
_DASH = "[-\u2010-\u2014]"
# "2:38", "2:38-41", "1:1-2:3", "2:38, 41", or a chapter alone. A number that
# begins the next book ("1 John") is never taken for a verse.
_NOT_BOOK = r"(?!\d)(?!\s*(?:%s)\b)" % _BOOKS
_VERSES = (r"\d{1,3}(?:\s?%s\s?\d{1,3}(?::\d{1,3})?)?%s" % (_DASH, _NOT_BOOK)
           + r"(?:,\s?\d{1,3}(?!:)(?:\s?%s\s?\d{1,3}(?!:))?%s)*" % (_DASH, _NOT_BOOK))
_PLACE = r"\d{1,3}:%s" % _VERSES
REFERENCE = re.compile(
    r"(?<![\w])(?P<book>%s)\b\.?\s*(?P<first>%s|\d{1,3}(?:\s?%s\s?\d{1,3})?(?![\d:]))"
    r"(?P<more>(?:(?:;|,|,?\s+and|;?\s+cf\.)\s*%s)*)" % (_BOOKS, _PLACE, _DASH, _PLACE))


def scripture_in(text):
    """Every Bible reference in some text, as [(book, "2:38-41"), ...]."""
    out = []
    text = re.sub(r"\s+", " ", str(text).replace("\u00a0", " "))
    for m in REFERENCE.finditer(text):
        book, full = _SPELLINGS[re.sub(r"\s+", "", m.group("book"))]
        last = BOOK_CHAPTERS[book]
        first = re.sub(r"\s?%s\s?" % _DASH, "-", m.group("first"))
        if ":" not in first:
            # "Romans 8" is a chapter, but "Is 5" is probably not Isaiah. In a
            # book of one chapter the number is a verse.
            if last == 1:
                out.append((book, first))
            elif full and all(1 <= int(n) <= last for n in first.split("-")):
                out.append((book, first))
            continue
        for place in [first] + re.findall(_PLACE, m.group("more")):
            place = re.sub(r"\s?%s\s?" % _DASH, "-", place)
            chapter, verses = place.split(":", 1)
            if 1 <= int(chapter) <= last:
                out += [(book, f"{chapter}:{v.strip()}") for v in verses.split(",")]
    return out


def article_scripture(soup):
    """
    The references in the body and the notes, as (place, count) by book in
    Bible order. Pull quotes only repeat the body, and the raised footnote
    numbers would run into the verse before them, so both are left out.
    """
    clone = BeautifulSoup(str(soup), "html.parser")
    for el in clone.find_all(["sup", "aside", "script", "style"]):
        el.decompose()
    for a in clone.find_all("a", class_="footnote-back"):
        a.decompose()
    for br in clone.find_all("br"):
        br.replace_with(" ")
    blocks = ["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "blockquote",
              "figcaption"]
    counts = {}
    for el in clone.find_all(blocks):
        if not el.find(blocks):
            for ref in scripture_in(el.get_text()):
                counts[ref] = counts.get(ref, 0) + 1
    return sorted_scripture(counts)


def sorted_scripture(counts):
    def key(ref):
        return (BOOK_ORDER[ref[0]], [int(n) for n in re.findall(r"\d+", ref[1])])
    return [(ref, counts[ref]) for ref in sorted(counts, key=key)]


# ------------------------------------------------------------------ tags ---
# Squarespace matches tags letter for letter, so "Short-term Ministries" and
# "Short-Term Ministries" are strangers. The list holds the one wording to
# use, and any others that should become it.

def tag_key(name):
    """What a tag comes down to without capitals, spaces or punctuation."""
    return _style_key(name)


def settle_tag(text, known):
    """
    The agreed wording of a tag. Returns (wording, what it resembles):
    a known tag in other capitals or punctuation, or listed as another way of
    writing one, becomes that tag. Something merely similar is left alone and
    named in the second part, since only an editor can say which was meant.
    """
    import difflib
    text = re.sub(r"\s+", " ", str(text)).strip()
    key = _style_key(text)
    if not key:
        return text, None
    for row in known:                       # exact wording beats everything
        if row["name"] == text:
            return text, None
    for row in known:
        if key in [_style_key(n) for n in [row["name"], *row.get("also", [])]]:
            return row["name"], None
    near, best = None, 0.8
    for row in known:
        for name in [row["name"], *row.get("also", [])]:
            other = _style_key(name)
            # "Part 1" and "Part 2" are not misspellings of each other.
            if min(len(key), len(other)) < 5 or \
                    re.findall(r"\d+", key) != re.findall(r"\d+", other):
                continue
            score = difflib.SequenceMatcher(None, key, other).ratio()
            if score > best:
                near, best = row["name"], score
    return text, near


def tag_choices(known, kind):
    """The tags to offer for a series or for a topic. One not yet known to be
    either is offered for both."""
    return [row["name"] for row in known
            if row.get("kind", "") in ("", "both", kind)]


def mark_tags(rows, names, kind):
    """Note, in place, that these are used as a series or as topics."""
    keys = {_style_key(n) for n in names}
    for row in rows:
        if keys & {_style_key(n) for n in [row["name"], *row.get("also", [])]}:
            now = row.get("kind", "")
            if not now:
                row["kind"] = kind
            elif now not in (kind, "both", "none"):
                row["kind"] = "both"


def suggest_series(title, known):
    """Series and part, as far as a title like "... John G. Paton (pt. 6)"
    gives them away. The series is only ever one already on the list."""
    m = PART_IN_TITLE.match(title or "")
    if not m:
        return "", ""
    words = f" {_plain_lower(m['series'])} "
    found = [row for row in known if row["name"] in tag_choices(known, "series")
             and re.search(r"(?<!\w)%s(?!\w)" % re.escape(_plain_lower(row["name"])), words)]
    # One known to be a series beats one that merely might be.
    found.sort(key=lambda r: (r.get("kind", "") in ("series", "both"), len(r["name"])))
    return (found[-1]["name"] if found else ""), m["part"]


def add_tags(known, names):
    """The list with any new names added; those already on it are not."""
    rows = copy.deepcopy(known)
    for name in names:
        name = re.sub(r"\s+", " ", str(name)).strip()
        taken = {_style_key(n) for row in rows for n in [row["name"], *row.get("also", [])]}
        if name and _style_key(name) not in taken:
            rows.append({"name": name, "also": [], "kind": ""})
    return sorted(rows, key=lambda row: row["name"].lower())


def remember_tags(names, series=(), topics=()):
    """Add to the saved list, and note which are series and which topics.
    Returns the names that were new."""
    data = load_settings()
    before = data.get("tags") or []
    after = add_tags(before, names)
    mark_tags(after, series, "series")
    mark_tags(after, topics, "topic")
    if after != before:
        data["tags"] = after
        save_settings(data)
    had = {row["name"] for row in before}
    return [row["name"] for row in after if row["name"] not in had]


def site_tags(url, timeout=20):
    """The blog's tags and its categories, as two lists."""
    base = (url if "://" in url else "https://" + url).rstrip("/")
    about = _site_json(base + "?format=json", timeout).get("collection") or {}
    return list(about.get("tags") or []), list(about.get("categories") or [])


def describe_article(found, scripture, meta, known=()):
    """
    Everything the site's other pages could want to know about this one.
    Returns (metadata, tags, lines for the report).
    """
    log = []
    split = lambda text: [x.strip() for x in re.split(r"[;,]", text or "") if x.strip()]
    kind = (found.get("type") or "article").strip().lower()
    if kind not in ("article", "video"):
        log.append(f"WARNING Type is \u201c{kind}\u201d; expected article or video")
    main = [f"{b} {p}" for b, p in scripture_in(found.get("scripture"))]
    if found.get("scripture") and not main:
        log.append("WARNING nothing on the Scripture line could be read as a reference")
    data = {"title": meta["title"], "authors": meta["authors"], "type": kind,
            "topics": split(found.get("topics")), "series": found.get("series") or "",
            "part": found.get("part") or "", "main_scripture": main,
            "scripture": [f"{b} {p}" for (b, p), _n in scripture]}
    new = []
    def settle(name):
        wording, near = settle_tag(name, known)
        if wording != name:
            log.append(f"tag \u201c{name}\u201d written as \u201c{wording}\u201d, "
                       "as in your list")
        elif near:
            log.append(f"WARNING tag \u201c{name}\u201d is close to \u201c{near}\u201d, "
                       "which is in your list. If they are the same, use that wording; "
                       "if not, add it in Preferences \u203a Tags")
        elif wording not in [row["name"] for row in known]:
            new.append(wording)
        return wording
    if data["series"]:
        data["series"] = settle(data["series"])
    data["topics"] = list(dict.fromkeys(settle(t) for t in data["topics"]))
    meta.update(new_tags=new, topics=data["topics"],
                series=[data["series"]] if data["series"] else [])
    if not data["topics"]:
        log.append("no topic given; other articles cannot be matched to it by topic")
    # Books only: a tag per verse would swamp the site. Those the editor
    # named, or else the few the article leans on most.
    if main:
        books = [b for b, _p in scripture_in(found.get("scripture"))]
    else:
        weight = {}
        for (book, _place), count in scripture:
            weight[book] = weight.get(book, 0) + count
        books = [b for b in sorted(weight, key=weight.get, reverse=True)
                 if weight[b] >= 3][:3]
    # Everything in the blog is an article, so only the exception is tagged.
    tags = (["Video"] if kind == "video" else []) + ([data["series"]] if data["series"] else []) \
        + data["topics"] + books
    tags = list(dict.fromkeys(tags))
    if scripture:
        log.append(f"{len(scripture)} Scripture reference(s) found and stored")
    return data, tags, log


def metadata_block(data):
    """The metadata as a script the browser neither runs nor shows."""
    import json
    text = json.dumps({k: v for k, v in data.items() if v}, ensure_ascii=False, indent=1)
    text = text.replace("<", "\\u003c")       # so nothing in it can end the script
    return f'<script type="application/json" class="cbm-meta">\n{text}\n</script>'


RULE_LINE = "----- paste everything below this line into the Code Block -----"


def build_header(opts, meta, lifted, words, minutes):
    """What is printed above the code. Returns (text, lines for the report)."""
    out, log = "", []
    values = {"title": meta["title"], "author": meta["author"],
              "blurb": meta["blurb"], "minutes": str(minutes),
              "words": str(words), "slug": author_slug(meta["title"])}
    known = {author_slug(n) for n in (opts.get("known_authors") or [])}
    base = (opts.get("profile_base") or PROFILE_BASE).rstrip("/")
    for row in opts["header"]:
        if not row["on"]:
            continue
        kind, heading = row["id"], row["heading"]
        if kind in ("title", "author"):
            if meta[kind]:
                out += f"{heading}\n{meta[kind]}\n\n"
        elif kind == "tags":
            if meta["tags"]:
                out += f"{heading}\n{', '.join(meta['tags'])}\n\n"
        elif kind == "scripture":
            if meta["scripture"]:
                by_book = {}
                for (book, place), _count in meta["scripture"]:
                    by_book.setdefault(book, []).append(place)
                out += (f"{heading}\n  For checking only; already stored in the code.\n"
                        + "".join(f"  {book} {'; '.join(places)}\n"
                                  for book, places in by_book.items()) + "\n")
        elif kind == "pdf":
            if meta["pdf"]:
                out += (f"{heading}\n"
                        f"  {meta['pdf']}\n"
                        "  Upload through Settings \u203a Files under exactly this\n"
                        "  name, or the link in the article will be dead.\n\n")
        elif kind == "profiles":
            unknown = [n for n in meta["authors"] if author_slug(n) not in known]
            if unknown:
                out += (f"{heading}\n"
                        "The byline links to these. Make each page at exactly this\n"
                        "address, or the link will be dead.\n")
                for name in unknown:
                    out += f"  {name}\n    {base}/{author_slug(name)}\n"
                out += "\n"
        else:
            text = lifted.get(kind, "")
            if not text:
                text = re.sub(r"\{(%s)\}" % "|".join(HEADER_TOKENS),
                              lambda m: values[m.group(1)], row["text"]).strip()
                if row["names"]:
                    log.append(
                        f"{heading}: nothing in the {row['names'][0]} style, so its "
                        "stand-in text was used" if text else
                        f"WARNING no {heading}: nothing uses the {row['names'][0]} "
                        "style, and there is no stand-in text")
            if not text:
                continue
            limit = int(row["limit"] or 0)
            size = f" ({len(text)} characters)" if limit else ""
            if limit and len(text) > limit:
                size = f" ({len(text)} characters, over the {limit} set)"
                log.append(f"WARNING {heading} is {len(text)} characters; "
                           f"the limit set is {limit}")
            out += f"{heading}{size}\n{text}\n\n"
    return (out + RULE_LINE + "\n\n" if out else ""), log


# ------------------------------------------------------------- entry point ---

BLOCK_TAGS_OUT = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote",
                  "aside", "section", "ol", "ul", "li", "hr", "div")


SVG_CAMEL = ("viewBox", "preserveAspectRatio", "baseProfile",
             "stopColor", "stopOpacity", "gradientUnits")


def restore_svg_case(html):
    """
    HTML parsers lower-case attribute names, but SVG is case-sensitive: a
    browser ignores viewbox and the icon then will not scale. Put the
    capitals back on the way out.
    """
    for name in SVG_CAMEL:
        html = re.sub(r"\b%s=" % name.lower(), name + "=", html)
    return html


def tidy_lines(html):
    """
    Put each block element on its own line. The markup is the same; it is
    simply readable, so anyone maintaining the page can find a paragraph
    without scrolling sideways through one enormous line.
    """
    opening = "|".join(BLOCK_TAGS_OUT)
    html = re.sub(r"(?<!\n)(<(?:%s)[\s>])" % opening, r"\n\1", html)
    html = re.sub(r"(</(?:%s)>)" % opening, r"\1\n", html)
    html = re.sub(r"(<hr[^>]*/?>)", r"\1\n", html)
    html = re.sub(r"[ \t]+\n", "\n", html)
    html = re.sub(r"\n{3,}", "\n\n", html)
    return html.strip()


def convert(path, decide_orphans=None, opts=None, pdf_file=None,
            decide_details=None):
    """
    Convert one file. decide_orphans(list_of_texts) is called when a pull quote
    matches nothing; return True to proceed without them, False to abandon.
    decide_details(title, found) is given the series, part, topics and so on
    that the article itself states; it returns them corrected, or None to
    leave them.
    Returns (html, meta, log) or (None, meta, log) if abandoned.
    """
    path = pathlib.Path(path)
    opts = opts or options()
    log = []
    if path.suffix.lower() == ".docx":
        html, messages, pictures = read_docx(path, opts)
        # The reader gives the picture's bytes; the document itself says how
        # big it is shown and whether text wraps round it. Same order, so
        # they line up.
        for picture, placement in zip(pictures, docx_pictures(path)):
            picture.update({k: v for k, v in placement.items()
                            if k != "alt" or not picture.get("alt")})
        soup = BeautifulSoup(html, "html.parser")
        apply_docx_roles(soup)
        promoted, partial = apply_docx_run_roles(soup)
        names = {rule["id"]: rule["names"][0].lower()
                 for rule in opts["style_rules"] if rule["names"]}
        names.update({"head-" + row["id"]: row["heading"] for row in opts["header"]})
        for role in promoted:
            name = names.get(role, role)
            log.append(f"{name} was applied to the text rather than the paragraph; "
                       f"treated as {name}")
        for text in partial:
            log.append("WARNING a house character style covers only part of this "
                       f"paragraph, so it stays body text: “{text}”")
        unknown = [m for m in messages if "Unrecognised paragraph style" in m]
        if unknown:
            log.append(f"{len(unknown)} unrecognised Word style(s); those became body text")
    else:
        pictures = []
        html, roles, css_found = read_indesign(path)
        soup = BeautifulSoup(html, "html.parser")
        if soup.body is not None:
            soup = BeautifulSoup(soup.body.decode_contents(), "html.parser")
        log.append("read the InDesign stylesheet" if css_found
                   else "WARNING no stylesheet found; italics may be lost")
        apply_indesign_roles(soup, roles, opts)

    for tag in soup(["script", "style", "link", "meta"]):
        tag.decompose()
    tidy(soup)

    used, notes = apply_rules(soup, opts)
    log += notes
    label_front_matter(soup, opts)
    described = lift_metadata(soup)
    lifted, notes = lift_header_text(soup, opts)
    log += notes
    fix_self_links(soup)

    figures, missing_alt = build_figures(soup, pictures)
    quotes = build_pull_quotes(soup)
    moved, orphans = relocate_pull_quotes(soup, quotes)
    if orphans:
        texts = [plain(o.find("p", class_="cbm-pullquote-text")) for o in orphans]
        proceed = decide_orphans(texts) if decide_orphans else True
        if not proceed:
            return None, {}, log + ["abandoned at the operator's request"]
        for o in orphans:
            o.decompose()
        log.append(f"removed {len(orphans)} pull quote(s) that matched no paragraph")
    alternate_sides(soup)

    brackets, nested = tidy_footnote_callouts(soup)
    linked = number_footnotes(soup)
    tabs = outbound_links_new_tab(soup)
    heads = style_headings(soup)
    meta, words, minutes = assemble(soup, opts, pdf_file)
    meta["pictures"] = pictures
    meta["scripture"] = article_scripture(soup)
    if decide_details:
        described.update(decide_details(meta["title"], dict(described)) or {})
    metadata, meta["tags"], meta_log = describe_article(
        described, meta["scripture"], meta, opts.get("tags") or [])
    rtl = mark_languages(soup)
    inline_he = tag_inline_hebrew(soup)

    body = restore_svg_case(tidy_lines(soup.decode()))
    body = '<div class="cbm-article">\n' + body.strip() + "\n</div>\n" + metadata_block(metadata)
    if soup.find(class_="cbm-share"):
        body = body.rstrip() + "\n" + SHARE_SCRIPT.strip() + "\n"

    changed = non_default(opts)
    settings_note = ("  - settings: " + "; ".join(changed)) if changed else ""
    stamp = (f"<!-- CBM Article Converter {VERSION} - converted "
             f"{datetime.datetime.now():%Y-%m-%d %H:%M} - from: {path.name}"
             f"{settings_note} -->")
    header, notes = build_header(opts, meta, lifted, words, minutes)
    for name, style in missing_styles(opts, used, meta):
        log.append(f"WARNING no {name.lower()} found: nothing uses the {style}")
    log += notes + meta_log
    log.append(f"{len(quotes)} pull quote(s); {moved} moved into place" if quotes
               else "no pull quotes")
    if figures:
        log.append(f"{len(figures)} picture(s) set aside with a marker in the text")
    if missing_alt:
        log.append("no alt text on: " + ", ".join(missing_alt))
        log.append("   alt text describes a picture to readers using a screen "
                   "reader, and to search engines. Add it in Word: right-click "
                   "the picture, then Alt Text.")
    log.append(f"{linked} footnote number(s) linked back")
    if brackets:
        log.append(f"removed brackets from {brackets} footnote callout(s)")
    if nested:
        log.append(f"unwrapped {nested} doubled superscript(s) in the text")
    log.append(f"headings: " + ", ".join(f"{k} {v}" for k, v in sorted(heads.items())) if heads
               else "no headings found")
    log.append(f"{words} words in the body - {minutes} min read")
    if rtl:
        log.append(f"{rtl} Hebrew paragraph(s) set right to left")
    if inline_he:
        log.append(f"{inline_he} Hebrew word(s) or phrase(s) tagged within English text")
    if tabs:
        log.append(f"{tabs} outbound link(s) open in a new tab")
    return header + stamp + "\n" + body.strip() + "\n", meta, log


def for_checking(html, opts=None, images_dir=None):
    """
    The same article with the stylesheet attached, and the pictures shown
    from the folder beside it, so the .html renders properly when it is
    opened to check. The .txt keeps its markers: on the site the pictures
    are uploaded and the styling comes from Custom CSS.
    """
    opts = opts or options()
    marker = '<div class="cbm-article">'
    if marker not in html:
        return html
    html = html.replace(marker, marker + "\n" + article_css(opts), 1)
    if not images_dir:
        return html
    soup = BeautifulSoup(html, "html.parser")
    for figure in soup.find_all("figure", class_="cbm-figure"):
        slot = figure.find("div", class_="cbm-image-missing")
        name = figure.get("data-cbm-file")
        if slot is None or not name:
            continue
        picture = soup.new_tag("img")
        picture["src"] = f"{images_dir}/{name}"
        picture["alt"] = figure.get("data-cbm-alt", "")
        picture["style"] = "width:100%;height:auto;display:block"
        slot.replace_with(picture)
    return soup.decode()


def images_dir(stem):
    """The folder the pictures go in, beside the article."""
    return f"{stem}-pictures"


def write_outputs(source, html, opts=None, pictures=()):
    """Write .html and .txt, stamped with the time. Beside the original by
    default, or into a folder chosen in the settings."""
    opts = opts or options()
    source = pathlib.Path(source)
    folder = source.parent
    if opts.get("output") == "folder" and opts.get("output_folder"):
        candidate = pathlib.Path(opts["output_folder"])
        if candidate.is_dir():
            folder = candidate
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    base = re.sub(r"^\d{8}_\d{4}_", "", source.stem)
    out_html = folder / f"{stamp}_{base}.html"
    out_txt = folder / f"{stamp}_{base}.txt"
    # Always Windows line endings, whichever machine converted the file.
    # Otherwise an article converted on a Mac arrives as one long line in
    # Notepad, and the two tracks produce visibly different files.
    def windows_lines(text):
        return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")
    out_html.write_bytes(windows_lines(for_checking(html, opts, images_dir=images_dir(base))))
    out_txt.write_bytes(windows_lines(html))

    written = []
    if pictures:
        folder = out_html.parent / images_dir(base)
        folder.mkdir(exist_ok=True)
        for picture in pictures:
            target = folder / picture["name"]
            target.write_bytes(picture["data"])
            written.append(target)
    return out_html, out_txt, written


# ------------------------------------------------- adding styles to a file ---

# Styles worth copying even though the converter has no role for them: they
# carry the house look rather than a meaning. Kept as a plain list so a
# preferences pane can replace it later without touching anything else.
PREFERRED_STYLES = ["Body Text", "Block Text"]

# Kept for anything still referring to them.
HOUSE_STYLE_WANTED = PREFERRED_STYLES
HOUSE_STYLE_OPTIONAL = ["Left Side Bar", "Right Side Bar"]


def preferred_styles(settings=None):
    """The house list, from the settings if one has been saved there."""
    saved = (settings or load_settings()).get("preferred_styles")
    if isinstance(saved, list) and saved:
        return [str(x) for x in saved]
    return list(PREFERRED_STYLES)


def _styles_xml(path):
    with zipfile.ZipFile(path) as z:
        return z.read("word/styles.xml").decode("utf-8")


def _style_blocks(xml):
    """styleId -> (name, xml) for every style defined in a styles.xml."""
    out = {}
    for m in re.finditer(r"<w:style\b[^>]*>.*?</w:style>", xml, re.S):
        block = m.group(0)
        sid = re.search(r'w:styleId="([^"]+)"', block)
        nm = re.search(r'<w:name w:val="([^"]+)"', block)
        if sid:
            out[sid.group(1)] = (nm.group(1) if nm else sid.group(1), block)
    return out


def _needed_with_parents(wanted_ids, source):
    """Include whatever a wanted style is based on, and its linked character style."""
    needed, queue = [], list(wanted_ids)
    while queue:
        sid = queue.pop(0)
        if sid in needed or sid not in source:
            continue
        needed.append(sid)
        block = source[sid][1]
        for pat in (r'<w:basedOn w:val="([^"]+)"', r'<w:link w:val="([^"]+)"',
                    r'<w:next w:val="([^"]+)"'):
            for ref in re.findall(pat, block):
                if ref in source and ref not in needed:
                    queue.append(ref)
    return needed


def template_styles(template, settings=None):
    """
    Every paragraph style the template defines, grouped so the useful ones
    come first.

      recognised  the converter knows what to do with this name
      preferred   no role, but part of the house look
      custom      someone made it; probably not ours
      builtin     Word's own

    Character styles are left out: they travel automatically as dependencies
    of the paragraph styles that link to them.
    """
    try:
        blocks = _style_blocks(_styles_xml(template))
    except Exception:
        return []
    from html import unescape
    wanted = {w.lower() for w in preferred_styles(settings)}
    opts = options(settings)
    becomes = {rule["id"]: dict(ACTIONS)[rule["action"]] for rule in opts["style_rules"]}
    becomes.update({"head-" + row["id"]: "above the code, as " + row["heading"]
                    for row in opts["header"]})
    rows = []
    for sid, (name, block) in blocks.items():
        kind = re.search(r'w:type="(\w+)"', block)
        kind = kind.group(1) if kind else ""
        if kind in ("numbering", "table"):
            continue
        name = unescape(name)
        # "Blurb Char" and the like are generated alongside their paragraph
        # style and come with it, so they are noise in a chooser.
        if re.search(r"\s(Char|Car)$", name):
            continue
        role = role_of(name, opts)
        if kind == "character":
            group = "character"
        elif role:
            group = "recognised"
        elif name.lower() in wanted:
            group = "preferred"
        elif 'w:customStyle="1"' in block:
            group = "custom"
        else:
            group = "builtin"
        rows.append({"id": sid, "name": name, "group": group, "role": becomes.get(role),
                     "kind": kind or "paragraph"})
    order = {"recognised": 0, "preferred": 1, "custom": 2,
             "character": 3, "builtin": 4}
    rows.sort(key=lambda r: (order[r["group"]], r["name"].lower()))
    return rows


def template_fingerprint(template):
    """Enough to notice that a template has been swapped or edited."""
    import hashlib
    path = pathlib.Path(template)
    try:
        stamp = f"{path.name}:{path.stat().st_size}:{int(path.stat().st_mtime)}"
    except OSError:
        stamp = str(path)
    return hashlib.sha1(stamp.encode("utf-8")).hexdigest()[:12]


def remembered_style_choice(template):
    """What was ticked last time, if this is the same template."""
    data = load_settings().get("style_choices") or {}
    entry = data.get(str(pathlib.Path(template)))
    if not entry:
        return None
    if entry.get("fingerprint") != template_fingerprint(template):
        return None               # it has been edited; ask again
    return entry.get("styles")


def remember_style_choice(template, names):
    data = load_settings()
    choices = data.get("style_choices") or {}
    choices[str(pathlib.Path(template))] = {
        "fingerprint": template_fingerprint(template),
        "styles": list(names),
    }
    data["style_choices"] = choices
    save_settings(data)


def add_house_styles(manuscript, template, out_path=None, names=None):
    """
    Copy the house styles from the template into a copy of the manuscript.
    Nothing in the document is rewritten: only style definitions are added,
    so comments, tables and tracked changes are untouched.
    Returns (output path, added names, already present names).
    """
    manuscript, template = pathlib.Path(manuscript), pathlib.Path(template)
    src = _style_blocks(_styles_xml(template))
    dst_xml = _styles_xml(manuscript)
    dst = _style_blocks(dst_xml)

    if names is None:
        names = [row["name"] for row in template_styles(template)
                 if row["group"] in ("recognised", "preferred")]
    chosen = {n.lower() for n in names}
    wanted_ids, skipped = [], []
    for sid, (name, _block) in src.items():
        if name.lower() in chosen:
            if any(d_name.lower() == name.lower() for d_name, _ in dst.values()):
                skipped.append(name)
            else:
                wanted_ids.append(sid)

    needed = [sid for sid in _needed_with_parents(wanted_ids, src) if sid not in dst]
    added = []
    additions = []
    for sid in needed:
        name, block = src[sid]
        # make sure it shows in Word's style gallery rather than hiding
        block = re.sub(r"\s*<w:semiHidden\s*/>", "", block)
        block = re.sub(r"\s*<w:unhideWhenUsed\s*/>", "", block)
        if "<w:qFormat" not in block:
            block = block.replace("</w:style>", "<w:qFormat/></w:style>")
        additions.append(block)
        added.append(name)

    if not additions:
        return None, [], skipped

    new_xml = dst_xml.replace("</w:styles>", "".join(additions) + "</w:styles>")
    if out_path is None:
        out_path = manuscript.with_name(manuscript.stem + " (house styles).docx")
    out_path = pathlib.Path(out_path)

    with zipfile.ZipFile(manuscript) as zin, \
         zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/styles.xml":
                data = new_xml.encode("utf-8")
            zout.writestr(item, data)
    return out_path, added, skipped


# -------------------------------------------------------------- settings ----

SETTINGS_FILE = pathlib.Path.home() / ".cbm-article-converter.json"


def load_settings():
    import json
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(data):
    import json
    try:
        SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


def remembered_template():
    """The template used last time, if it is still where it was."""
    path = load_settings().get("template")
    if path and pathlib.Path(path).exists():
        return pathlib.Path(path)
    return None


def remember_template(path):
    data = load_settings()
    data["template"] = str(pathlib.Path(path))
    save_settings(data)


def running_from_temp():
    """
    True when loose source files were launched from inside a zip, which cannot
    work because the other files are not really there.

    A built application is exempt. PyInstaller unpacks a one-file executable
    into a temporary folder and runs from there, so the test would otherwise
    fire every single time.
    """
    import sys, tempfile
    if getattr(sys, "frozen", False):
        return False
    try:
        here = pathlib.Path(__file__).resolve().parent
    except NameError:
        return False
    temp = pathlib.Path(tempfile.gettempdir()).resolve()
    try:
        here.relative_to(temp)
        return True
    except ValueError:
        pass
    return bool(re.match(r"(?i)^Temp\d*_", here.name))


# ---------------------------------------------------------- updates ---------

GITHUB_OWNER = "RexBHavgreau"
GITHUB_REPO = "cbm-squarespace-tool"
RELEASES_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"


VERSION_EXACT = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$")
VERSION_ANYWHERE = re.compile(r"\bv?(\d+)\.(\d+)(?:\.(\d+))?\b")


def version_tuple(text, anywhere=False):
    """
    'v1.2.10' -> (1, 2, 10). Compared as numbers, so 1.10 beats 1.9.

    A dotted number is required, so an old tag such as "build49" returns
    nothing and cannot masquerade as a release far ahead of this one.
    With anywhere=True the number may sit inside a longer string, which is
    how a release TITLE such as "Version 1.0.1" is read.
    """
    text = str(text or "").strip()
    m = VERSION_EXACT.match(text)
    if not m and anywhere:
        m = VERSION_ANYWHERE.search(text)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def platform_asset(assets):
    """
    Pick the download meant for this machine, or nothing.

    Nothing is the right answer when a release carries no file for this
    platform. Falling back to whatever was attached first would hand a Mac
    user a Windows executable, which is worse than saying there is none.
    """
    import sys
    if sys.platform.startswith("win"):
        wanted, avoid = (".exe", "windows", "win"), ("mac", "darwin", ".dmg")
    elif sys.platform == "darwin":
        wanted, avoid = ("mac", "darwin", ".dmg", ".app"), (".exe", "windows")
    else:
        wanted, avoid = ("linux", ".tar"), (".exe", ".dmg", "mac", "windows")
    for asset in assets:
        name = str(asset.get("name", "")).lower()
        if any(a in name for a in avoid):
            continue
        if any(w in name for w in wanted):
            return asset
    return None


def check_for_update(timeout=10):
    """
    Ask GitHub for the newest release.

    Returns a dict when something newer exists, None when up to date, and
    raises nothing the caller has to handle beyond UpdateError.
    """
    import json
    import urllib.request
    request = urllib.request.Request(
        RELEASES_API,
        headers={"User-Agent": f"CBM-Article-Converter/{VERSION}",
                 "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:                                   # noqa: BLE001
        raise UpdateError(describe_network_error(exc)) from exc

    # The version may be on the tag or in the release title. The tag is the
    # better home for it, but a title like "Version 1.0.1" is read too, so a
    # release named one way and tagged another still works.
    tag = data.get("tag_name") or ""
    title = data.get("name") or ""
    there = version_tuple(tag)
    latest = tag
    if there is None:
        there = version_tuple(title, anywhere=True)
        latest = title
    here = version_tuple(VERSION)
    if there is None:
        raise UpdateError(
            f"The newest release is tagged \u201c{tag}\u201d and titled "
            f"\u201c{title}\u201d, and neither contains a version number like "
            "1.0.1, so there is no way to tell whether it is newer.")
    if here is None or there <= here:
        return None
    asset = platform_asset(data.get("assets") or [])
    return {
        # Built from the numbers themselves. Trimming letters off the front of
        # the tag or title is not safe: "Version 1.1.0" would lose its V.
        "version": "%d.%d.%d" % there,
        "notes": (data.get("body") or "").strip(),
        "page": data.get("html_url") or RELEASES_PAGE,
        "asset_name": asset.get("name") if asset else None,
        "asset_url": asset.get("browser_download_url") if asset else None,
        "asset_size": asset.get("size") if asset else 0,
    }


def download_update(url, folder, name, timeout=60):
    """Save a release file into a folder of the user's choosing."""
    import urllib.request
    folder = pathlib.Path(folder)
    target = folder / name
    request = urllib.request.Request(
        url, headers={"User-Agent": f"CBM-Article-Converter/{VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read()
    except Exception as exc:                                   # noqa: BLE001
        raise UpdateError(describe_network_error(exc)) from exc
    target.write_bytes(data)
    return target


class UpdateError(Exception):
    pass


def describe_network_error(exc):
    """Say what went wrong in terms the person running this can act on."""
    text = str(exc)
    if "CERTIFICATE_VERIFY_FAILED" in text or "SSL" in text.upper():
        return ("The secure connection could not be verified. This sometimes "
                "happens on a managed network. Download the new version from "
                f"{RELEASES_PAGE} instead.")
    if "403" in text and "rate" in text.lower():
        return ("GitHub is briefly refusing requests from this network because "
                "too many have been made in the last hour. Try again later, or "
                f"go to {RELEASES_PAGE}.")
    if "404" in text:
        return ("No releases have been published yet, or the address has "
                "changed.")
    if "timed out" in text.lower() or "urlopen error" in text.lower():
        return ("Could not reach GitHub. Check the internet connection, or go "
                f"to {RELEASES_PAGE}.")
    return f"Could not check for updates: {text}"


# ------------------------------------------------------------ documents ----

DOCUMENTS = [
    ("User guide", "USER-GUIDE.txt"),
    ("What the HTML looks like", "HTML-REFERENCE.txt"),
    ("Building the app", "BUILD-NOTES.txt"),
]


def resource_dir():
    """
    Where the bundled files live. PyInstaller unpacks them to a temporary
    folder and points sys._MEIPASS at it; running from source they sit
    beside this file.
    """
    import sys
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return pathlib.Path(bundled)
    return pathlib.Path(__file__).resolve().parent


def document_path(filename):
    """The bundled copy of a document, or None if it is not there."""
    candidate = resource_dir() / filename
    return candidate if candidate.exists() else None


def open_document(filename):
    """
    Open a bundled document in whatever the system uses for text files.
    Copied out to a stable place first: inside a packaged app the bundled
    copy lives in a temporary folder that disappears when the app closes,
    which would shut the reader's window with it.
    """
    import os
    import subprocess
    import sys
    source = document_path(filename)
    if source is None:
        raise FileNotFoundError(filename)
    home = pathlib.Path.home() / ".cbm-article-converter-docs"
    home.mkdir(exist_ok=True)
    target = home / filename
    target.write_bytes(source.read_bytes())
    if sys.platform.startswith("win"):
        os.startfile(str(target))                        # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])
    return target


# ------------------------------------------------------------- shortcuts ---
# Windows calls them shortcuts and stores them as .lnk files; macOS calls the
# same idea an alias. Both are made through the system rather than by writing
# a file, so each needs its own small incantation.

SHORTCUT_STEM = "CBM Article Converter"


def desktop_path():
    for candidate in (pathlib.Path.home() / "Desktop",
                      pathlib.Path.home() / "OneDrive" / "Desktop"):
        if candidate.is_dir():
            return candidate
    return None


def existing_shortcuts():
    """Shortcuts to any version of this app sitting on the Desktop."""
    import sys
    desktop = desktop_path()
    if desktop is None:
        return []
    found = []
    for item in desktop.iterdir():
        name = item.name
        if not name.startswith(SHORTCUT_STEM):
            continue
        if sys.platform.startswith("win"):
            if item.suffix.lower() == ".lnk":
                found.append(item)
        elif item.is_symlink() or item.suffix == "":
            found.append(item)
    return sorted(found)


def shortcut_name(target):
    """A shortcut named for the version it points at."""
    import sys
    stem = pathlib.Path(target).stem
    return stem + (".lnk" if sys.platform.startswith("win") else "")


def make_shortcut(target, replace=()):
    """
    Put a shortcut to this version on the Desktop, optionally clearing older
    ones away first. Returns the shortcut's path.
    """
    import subprocess
    import sys
    import sys as _sys
    target = pathlib.Path(target).resolve()
    # Check the target before the Desktop, so the more useful complaint wins.
    if _sys.platform == "darwin" and target.suffix != ".app":
        raise ShortcutError(
            "An alias can only point at the app itself. Expand the downloaded "
            "zip first, then use Preferences \u203a Desktop shortcut.")
    if not target.exists():
        raise ShortcutError(f"{target.name} is not where it was expected.")
    desktop = desktop_path()
    if desktop is None:
        raise ShortcutError("Could not find the Desktop folder.")

    link = desktop / shortcut_name(target)
    if sys.platform.startswith("win"):
        script = (
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
            f"'{link}'); $s.TargetPath = '{target}'; "
            f"$s.WorkingDirectory = '{target.parent}'; "
            "$s.Description = 'CBM Article Converter'; $s.Save()")
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True)
        if done.returncode != 0:
            raise ShortcutError((done.stderr or "").strip()[:200]
                                or "Windows refused to make the shortcut.")
    elif sys.platform == "darwin":
        script = (f'tell application "Finder" to make alias file to '
                  f'POSIX file "{target}" at POSIX file "{desktop}"')
        done = subprocess.run(["osascript", "-e", script],
                              capture_output=True, text=True)
        if done.returncode != 0:
            raise ShortcutError((done.stderr or "").strip()[:200]
                                or "Finder refused to make the alias.")
    else:
        raise ShortcutError("Shortcuts are only made on Windows and macOS.")

    for old in replace:
        old = pathlib.Path(old)
        if old.exists() and old.resolve() != link.resolve():
            try:
                old.unlink()
            except OSError:
                pass
    return link


class ShortcutError(Exception):
    pass


def app_folder():
    """
    Where this copy of the app lives, which is where a new version should
    land beside it. For a packaged app that is the folder holding the
    executable, not the temporary place PyInstaller unpacks into.
    """
    import sys
    if getattr(sys, "frozen", False):
        here = pathlib.Path(sys.executable).resolve().parent
    else:
        here = pathlib.Path(__file__).resolve().parent
    # A protected location would only fail at the moment of writing.
    probe = here / ".cbm-write-test"
    try:
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return here
    except OSError:
        return pathlib.Path.home() / "Downloads" if (
            pathlib.Path.home() / "Downloads").is_dir() else pathlib.Path.home()


# ----------------------------------------------------- article link cards ---

# The card rules now live in the exported stylesheet, so a card carries no
# styling of its own. Only the first card on a page needs the wrapper, which
# holds the list margin and the specificity those rules depend on.
CARD_KINDS = [("site", "Article on this site"), ("external", "Article elsewhere"),
              ("book", "Book")]

# Amazon's product code follows /dp/ or /gp/product/. For a printed book it is
# the ISBN-10, which the book services can look up; a Kindle edition has a
# code beginning B0 that they cannot.
AMAZON_CODE = re.compile(r"/(?:dp|gp/product|exec/obidos/ASIN)/([0-9]{9}[0-9Xx]|B0[0-9A-Z]{8})")
CARD_AGENT = f"Mozilla/5.0 (compatible; CBM-Article-Converter/{VERSION})"

# YouTube and Vimeo each answer a link with its title and thumbnail through
# oEmbed, the service they provide for exactly this; their pages are not read.
VIDEO_SERVICES = [
    ("YouTube", re.compile(r"(^|\.)(youtube\.com|youtu\.be)$"),
     "https://www.youtube.com/oembed?format=json&url="),
    ("Vimeo", re.compile(r"(^|\.)vimeo\.com$"),
     "https://vimeo.com/api/oembed.json?url="),
]


def describe_lookup_error(exc):
    """What went wrong looking up a card, in terms of the card."""
    text = str(exc)
    if "CERTIFICATE_VERIFY_FAILED" in text or "SSL" in text.upper():
        return ("The secure connection could not be verified. This sometimes "
                "happens on a managed network. Fill the card in by hand.")
    if "403" in text or "401" in text:
        return ("That site refused the request, as some do when they are not "
                "asked by a browser. Fill the card in by hand.")
    if "404" in text:
        return "Nothing was found at that address. Check it, or fill the card in by hand."
    if "429" in text:
        return ("That service is turning requests away for now because too many "
                "have been made. Try again later, or fill the card in by hand.")
    if "timed out" in text.lower() or "urlopen error" in text.lower():
        return "Could not reach that site. Check the internet connection, or fill the card in by hand."
    return f"Could not look that up ({text}). Fill the card in by hand."


def _fetch(url, timeout, accept="application/json"):
    import urllib.request
    request = urllib.request.Request(url, headers={"User-Agent": CARD_AGENT, "Accept": accept})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read(3_000_000).decode(charset, "replace")


def _nice_date(value):
    """'2024-03-12T09:00:00Z', '2024-03-12' or '2024' -> '12 March 2024' or '2024'."""
    value = str(value or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
    if m:
        try:
            return datetime.date(*map(int, m.groups())).strftime("%d %B %Y").lstrip("0")
        except ValueError:
            pass
    m = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", value)
    return m.group(1) if m else ""


def _shorten(text, limit=280):
    """Plain text, cut at a sentence end before the limit where there is one."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text or ""))).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return cut[:end + 1] if end > limit // 2 else cut.rsplit(" ", 1)[0] + "…"


def card_kind(url):
    """Which kind of card an address most likely makes. A guess the builder
    shows, and the operator can change."""
    import urllib.parse
    host = urllib.parse.urlsplit(url if "://" in url else "https://" + url).netloc.lower()
    if re.search(r"(^|\.)amazon\.[a-z.]+$", host) and AMAZON_CODE.search(url):
        return "book"
    return "site"


def fetch_card(url, timeout=15):
    """
    Fill in a card from its address. A book by its ISBN, an article on this
    site from Squarespace's own list, and anything else from the preview tags
    a page carries for social media. Returns what it found, with "kind" set;
    anything missing comes back empty for the operator to fill in.
    """
    url = url.strip()
    if not url:
        raise UpdateError("No address given.")
    if card_kind(url) == "book":
        return fetch_book(url, timeout)
    if video_service(url):
        return fetch_video(url, timeout)
    try:
        found = fetch_article(url, timeout)
        found["kind"] = "site"
        return found
    except UpdateError:
        pass
    return fetch_page(url, timeout)


def video_service(url):
    """("YouTube", oEmbed address) for a YouTube or Vimeo link, else None."""
    import urllib.parse
    host = urllib.parse.urlsplit(url if "://" in url else "https://" + url).netloc.lower()
    for name, hosts, endpoint in VIDEO_SERVICES:
        if hosts.search(host.split(":")[0]):
            return name, endpoint
    return None


def fetch_video(url, timeout=15):
    """A YouTube or Vimeo video, from the service's own oEmbed answer."""
    import json
    import urllib.parse
    url = url if "://" in url else "https://" + url
    name, endpoint = video_service(url)
    try:
        data = json.loads(_fetch(endpoint + urllib.parse.quote(url, safe=""), timeout))
    except Exception as exc:                                   # noqa: BLE001
        raise UpdateError(describe_lookup_error(exc)) from exc
    if not data.get("title"):
        raise UpdateError(f"{name} gave nothing for that link. Fill the card in by hand.")
    return {
        "kind": "external", "video": True, "url": url, "where": name,
        "title": data["title"].strip(),
        "date": _nice_date(data.get("upload_date")),
        "excerpt": _shorten(data.get("description")),
        "image": data.get("thumbnail_url") or "",
    }


def fetch_book(url, timeout=15):
    """
    A book from its Amazon link. The ISBN in the address is looked up with
    Google Books, then Open Library; Amazon itself is never asked, since it
    refuses automated requests.
    """
    import json
    import urllib.parse
    parts = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
    code = AMAZON_CODE.search(url).group(1).upper()
    clean = f"https://{parts.netloc}/dp/{code}"
    if code.startswith("B0"):
        raise UpdateError(
            "That is a Kindle edition, whose Amazon code is not an ISBN, so it "
            "cannot be looked up. Use the paperback or hardback link, or fill "
            "the card in by hand.")
    card = {"kind": "book", "url": clean, "title": "", "date": "", "excerpt": "",
            "image": "", "where": "Book"}
    failure = None
    try:
        data = json.loads(_fetch(
            f"https://www.googleapis.com/books/v1/volumes?q=isbn:{code}", timeout))
        info = ((data.get("items") or [{}])[0]).get("volumeInfo") or {}
        title = info.get("title") or ""
        if info.get("subtitle"):
            title += ": " + info["subtitle"]
        card["title"] = title
        card["date"] = _nice_date(info.get("publishedDate"))
        card["excerpt"] = _shorten(info.get("description"))
        thumb = (info.get("imageLinks") or {}).get("thumbnail") or ""
        card["image"] = thumb.replace("http://", "https://").replace("&edge=curl", "")
    except Exception as exc:                                   # noqa: BLE001
        failure = exc
    # Open Library's large covers are far sharper than Google's thumbnails,
    # so it is asked for the cover even when Google has supplied the rest.
    if not card["title"] or not card["image"] or "books.google" in card["image"]:
        try:
            data = json.loads(_fetch(
                "https://openlibrary.org/api/books?format=json&jscmd=data"
                f"&bibkeys=ISBN:{code}", timeout))
            book = data.get(f"ISBN:{code}") or {}
            if book:
                card["title"] = card["title"] or book.get("title", "")
                card["date"] = card["date"] or _nice_date(book.get("publish_date"))
                cover = book.get("cover") or {}
                card["image"] = cover.get("large") or cover.get("medium") or card["image"]
        except Exception as exc:                               # noqa: BLE001
            failure = failure or exc
    if not card["title"]:
        if failure is not None:
            raise UpdateError(describe_lookup_error(failure))
        raise UpdateError(
            f"No book with ISBN {code} was found. Check the link, or fill the "
            "card in by hand.")
    return card


def fetch_page(url, timeout=15):
    """
    An article anywhere, from the tags a page carries so that a shared link
    shows a title, summary and picture. Most publishers include them.
    """
    import urllib.parse
    url = url if "://" in url else "https://" + url
    try:
        html = _fetch(url, timeout, accept="text/html,application/xhtml+xml")
    except Exception as exc:                                   # noqa: BLE001
        raise UpdateError(describe_lookup_error(exc)) from exc
    soup = BeautifulSoup(html, "html.parser")

    def meta(*names):
        for name in names:
            tag = (soup.find("meta", attrs={"property": name})
                   or soup.find("meta", attrs={"name": name})
                   or soup.find("meta", attrs={"itemprop": name}))
            if tag is not None and tag.get("content", "").strip():
                return tag["content"].strip()
        return ""

    title = meta("og:title", "twitter:title") or (
        soup.title.get_text(strip=True) if soup.title else "")
    when = meta("article:published_time", "datePublished", "date",
                "dc.date", "citation_publication_date")
    if not when:
        stamp = soup.find("time", attrs={"datetime": True})
        when = stamp["datetime"] if stamp is not None else ""
    image = meta("og:image", "og:image:url", "twitter:image")
    host = urllib.parse.urlsplit(url).netloc
    if not title:
        raise UpdateError(
            "That page gave nothing to build a card from. Fill the card in by hand.")
    return {
        "kind": "external",
        "video": meta("og:type").lower().startswith("video") or bool(meta("og:video", "og:video:url")),
        "url": meta("og:url") or url,
        "title": title,
        "date": _nice_date(when),
        "excerpt": _shorten(meta("og:description", "twitter:description", "description")),
        "image": urllib.parse.urljoin(url, image) if image else "",
        "where": meta("og:site_name") or re.sub(r"^www\.", "", host),
    }


def fetch_article(url, timeout=15):
    """
    Read one article's details straight from the site, so nobody has to
    transcribe a thumbnail address. Returns what it found; anything missing
    comes back empty for the operator to fill in.
    """
    import json
    import urllib.parse
    url = url.strip()
    if not url:
        raise UpdateError("No address given.")
    parts = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
    collection = parts.path.rsplit("/", 1)[0] or "/articles"
    slug = parts.path.rstrip("/").rsplit("/", 1)[-1]
    feed = urllib.parse.urlunsplit(
        (parts.scheme or "https", parts.netloc, collection, "format=json", ""))
    try:
        data = json.loads(_fetch(feed, timeout))
    except Exception as exc:                                   # noqa: BLE001
        raise UpdateError(describe_lookup_error(exc)) from exc
    for item in data.get("items") or []:
        if item.get("urlId") == slug or slug in str(item.get("fullUrl", "")):
            published = item.get("publishOn")
            when = ""
            if published:
                when = _site_date(published, data.get("website")).strftime("%d %B %Y").lstrip("0")
            excerpt = re.sub(r"<[^>]+>", "", item.get("excerpt") or "").strip()
            return {
                "video": is_site_video(item, collection),
                "title": (item.get("title") or "").strip(),
                "url": item.get("fullUrl") or parts.path,
                "date": when,
                "excerpt": re.sub(r"\s+", " ", excerpt),
                "image": item.get("assetUrl") or "",
            }
    raise UpdateError(
        "That article was not in the first page of the collection. Paste the "
        "details by hand, or try an article published more recently.")


def is_site_video(item, collection=""):
    """
    Whether an item in the site's own list is a video. Squarespace does not
    say so in one agreed place, so any of these counts: the collection's
    address naming videos, a field named for video holding something, or
    the item's structured content describing one. The builder's Video tick
    settles anything this misses.
    """
    import json
    if re.search(r"(?i)video", collection or ""):
        return True
    if any("video" in str(key).lower() and value for key, value in item.items()):
        return True
    return "video" in json.dumps(item.get("structuredContent") or {}).lower()


def article_card(entry, first_on_page=True):
    """
    One card, ready to paste.

    The first card on a page comes inside the .cbm-cards wrapper; any card
    after that is pasted inside that same wrapper, so it is returned bare.
    A card for an article elsewhere or a book opens in a new tab, like every
    other link off the site, and says where it is from. A video carries a
    play button over its picture.
    """
    from html import escape
    import urllib.parse
    kind = entry.get("kind") or "site"
    title = escape(entry.get("title") or "")
    url = escape(entry.get("url") or "")
    excerpt = escape(entry.get("excerpt") or "")
    image = entry.get("image") or ""
    # Squarespace resizes on request; anyone else's server would ignore it.
    if image and "?" not in image and \
            "squarespace" in urllib.parse.urlsplit(image).netloc:
        image += "?format=600w"
    video = bool(entry.get("video")) and kind != "book"
    line = [entry.get("date") or ""]
    if kind != "site":
        line.insert(0, entry.get("where") or ("Book" if kind == "book" else ""))
    elif video:
        line.insert(0, "Video")
    line = escape(" · ".join(part for part in line if part.strip()))
    away = ' target="_blank" rel="noopener"' if kind != "site" else ""
    picture = (f'  <a href="{url}"{away}><img src="{escape(image)}" alt="" loading="lazy" /></a>\n'
               if image else "")
    classes = "cbm-card" + (" cbm-card-book" if kind == "book" else "") + \
        (" cbm-card-video" if video else "")
    card = (f'<div class="{classes}">\n{picture}'
            f'  <div>\n'
            + (f'    <p class="cbm-card-date">{line}</p>\n' if line else "")
            + f'    <h3><a href="{url}"{away}>{title}</a></h3>\n'
            + (f'    <p class="cbm-card-excerpt">{excerpt}</p>\n' if excerpt else "")
            + '  </div>\n</div>')
    if not first_on_page:
        return card
    return '<div class="cbm-cards">\n' + card + "\n</div>"


# ------------------------------------------- articles already on the site ---

PART_IN_TITLE = re.compile(
    r"^(?P<series>.+?)[\s,:(\u2013\u2014-]*\b(?:pt|part)\.?\s*(?P<part>\d+)\b", re.I)


def _site_json(url, timeout):
    import json
    try:
        return json.loads(_fetch(url, timeout))
    except json.JSONDecodeError as exc:
        raise UpdateError("That page did not answer the way a Squarespace page "
                          "does. Check the link.") from exc
    except Exception as exc:                                   # noqa: BLE001
        text = re.sub(r",? or fill the card in by hand| Fill the card in by hand\.",
                      "", describe_lookup_error(exc))
        raise UpdateError(text) from exc


def site_articles(url, timeout=20):
    """
    What the site's published articles already say about themselves, and what
    can be worked out: byline, series and part from the title, the Scripture
    in the text. Given the link to one article, the rest of its blog is read
    too, since that is how its series is known.
    Returns (entries, the position of the linked article or None).
    """
    import urllib.parse
    url = url.strip()
    if not url:
        raise UpdateError("Paste the article's link first.")
    parts = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
    site = f"{parts.scheme}://{parts.netloc}"
    page = _site_json(f"{site}{parts.path.rstrip('/')}?format=json", timeout)
    linked = page.get("item")
    items, data = {}, page
    if linked:
        base = site + str((page.get("collection") or {}).get("fullUrl") or "")
        try:
            data = _site_json(base + "?format=json", timeout)
        except UpdateError:
            data = {}                      # the one asked for is still good
    else:
        base = site + parts.path.rstrip("/")
        if not page.get("items"):
            raise UpdateError("That link is not an article, or a page that "
                              "lists articles.")
    for _page in range(50):                # twenty at a time
        for item in data.get("items") or []:
            items[item.get("id") or item.get("fullUrl")] = item
        offset = (data.get("pagination") or {}).get("nextPageOffset")
        if not offset:
            break
        data = _site_json(f"{base}?format=json&offset={offset}", timeout)
    position = None
    if linked:
        key = linked.get("id") or linked.get("fullUrl")
        items = items if key in items else {key: linked, **items}
        items[key] = linked
        position = list(items).index(key)
    kind = (page.get("collection") or {}).get("typeName")
    out = [_site_article(item, site, kind == "lessons", page.get("website"))
           for item in items.values()]
    # Every part must carry the same series name, letter for letter. If the
    # parts already share a tag no other article has, such as "John G. Paton",
    # that is the name; otherwise it is the title, up to any subtitle.
    groups = {}
    for entry in out:
        if entry["stem"]:
            # Parts may each have a subtitle of their own.
            stem = entry["stem"].split(":")[0].strip()
            groups.setdefault(_style_key(stem), []).append(entry)
    for key, group in groups.items():
        elsewhere = {tag for e in out if e not in group for tag in e["tags"]}
        shared = {}
        for tag in (tag for e in group for tag in e["tags"]):
            if _style_key(tag) in key and tag not in elsewhere:
                shared[tag] = shared.get(tag, 0) + 1
        stored = [e["series"] for e in group if e["series"]]
        name = (stored[0] if stored else max(shared, key=shared.get) if shared
                else group[0]["stem"].split(":")[0].strip())
        for entry in group:
            entry["series"] = entry["series"] or name
    return out, position


def _site_date(stamp, website):
    """A post's date where the site is, not in Greenwich: an evening post
    would otherwise be given tomorrow's date."""
    if not stamp:
        return None
    moment = datetime.datetime.fromtimestamp(stamp / 1000, datetime.timezone.utc)
    try:
        import zoneinfo
        return moment.astimezone(zoneinfo.ZoneInfo(website["timeZone"]))
    except Exception:                                          # noqa: BLE001
        # Windows may have no time zone list; the site's offset is near enough.
        return moment + datetime.timedelta(
            milliseconds=(website or {}).get("timeZoneOffset") or 0)


def _site_article(item, site, video=False, website=None):
    import json
    soup = BeautifulSoup(item.get("body") or "", "html.parser")
    known = {}
    block = soup.find("script", class_="cbm-meta")
    if block is not None:
        try:
            known = json.loads(block.string or "")
        except ValueError:
            pass
    title = re.sub(r"\s+", " ", item.get("title") or "").strip()
    # The site's own author is whoever posted it, so the byline comes first.
    byline = soup.find(class_="cbm-byline")
    authors = known.get("authors") or (
        split_authors(plain(byline)) if byline is not None else [])
    if not authors and (item.get("author") or {}).get("displayName"):
        authors = [item["author"]["displayName"].strip()]
    authors = [a.title() if a.isupper() else a for a in authors]
    when = _site_date(item.get("publishOn"), website)
    published = when.strftime("%Y-%m-%d") if when else ""
    m = PART_IN_TITLE.match(title)
    return {
        "title": title, "url": site + (item.get("fullUrl") or ""),
        "published": published,
        "takes_tags": item.get("tags") is not None,
        "authors": authors, "tags": list(item.get("tags") or []),
        "topics": known.get("topics") or list(item.get("categories") or []),
        "type": known.get("type") or ("video" if video else "article"),
        "series": known.get("series") or "",
        "part": known.get("part") or (m.group("part") if m else ""),
        "stem": m.group("series").strip() if m else "",
        "main": known.get("main_scripture") or [],
        "scripture": article_scripture(soup), "stored": bool(known),
    }


def describe_older(entry, fields, known=()):
    """
    For an article already on the site: its full list of tags, keeping those
    it has, and the hidden block to paste at the end of its code.
    """
    about = {**entry, "authors": split_authors(fields["author"])
             if "author" in fields else entry["authors"]}
    data, tags, log = describe_article(fields, entry["scripture"], about, known)
    data["published"] = entry["published"]
    # Those it has are kept, in the wording now agreed.
    kept = list(dict.fromkeys(settle_tag(t, known)[0] for t in entry["tags"]))
    have = {t.lower() for t in kept}
    tags = kept + [t for t in tags if t.lower() not in have]
    about["notes"] = [line for line in log if "tag \u201c" in line]
    return tags, metadata_block(data), about


SAMPLE_BODY = """<p class="cbm-byline">By <a href="/profile/chris-burnett">Chris Burnett</a> and <a href="/profile/scott-callaham">Scott Callaham</a></p>
<p class="cbm-blurb">Russian evangelicalism developed under the influence of Orthodoxy rather than the Reformation.</p>
<p class="cbm-note">This is the second in a series.</p>
<p class="cbm-read">__CLOCK__27 min read</p>
<p class="cbm-pdf"><a class="cbm-pdf-link" href="#">PDF</a></p>
<hr class="cbm-rule" />
<h2>Baptism and the Gospel</h2>
<aside class="cbm-pullquote cbm-pq-left"><p class="cbm-pullquote-text">Baptism is not the final step of salvation.</p><p class="cbm-share">__SHARE__</p></aside>
<p>Second, baptism is not the final step of salvation. If it were, the thief on the cross could have had no hope, and Paul would not have thanked God that he baptised so few at Corinth. The Reformers returned to this point repeatedly, because the alternative makes the sacrament the thing that saves.<sup><a href="#s-fn1" id="s-ref1">1</a></sup></p>
<figure class="cbm-figure cbm-figure-right" style="width:40%"><div class="cbm-image-missing"><strong>PICTURE GOES HERE</strong>image1.jpg</div><figcaption>A wrapped picture, with its caption.</figcaption></figure>
<p>The quotes alternate down the article: the first sits left, the next right. That is worked out in reading order. A picture wrapped in Word floats the same way, on the side it was given there, and the text runs round it while there is room. On a narrow screen it takes the full width instead, so the text is never squeezed into a sliver beside it.</p>
<h4>A lesser heading</h4>
<p class="cbm-verse">The LORD is my shepherd;<br/>I shall not want.</p>
<blockquote><p>We do not become members of Christ\u2019s body by the act of baptism.</p></blockquote>
<p class="cbm-share cbm-share-article">__SHARE__</p>
<hr class="cbm-rule" />
<p class="cbm-bio">Alex is the dean and New Testament Chair at Samara Center for Biblical Training.</p>
<section class="footnotes"><ol class="cbm-footnotes"><li id="s-fn1"><p><a href="#s-ref1" class="footnote-back">1.</a>&#160;See Jonathan H. Rainbow, <em>Confessor Baptism</em>, 189\u201392.</p></li></ol></section>"""


def sample_article(opts=None):
    """A complete little article, for seeing the styles at work."""
    share = "".join(
        f'<a href="#" class="cbm-share-{k}" title="Share">{ICONS[k]}</a>'
        for k in ("x", "fb", "email"))
    opts = opts if opts is not None else options()
    from html import escape
    own = "".join(
        f'<p class="{r["css_class"]}">A paragraph in your '
        f'{escape((r["names"] or ["own"])[0])} style.</p>\n'
        for r in opts["style_rules"] if r["action"] in OWN_CLASS_ACTIONS)
    body = SAMPLE_BODY.replace("<h4>A lesser", own + "<h4>A lesser")
    body = body.replace("__CLOCK__", CLOCK).replace("__SHARE__", share)
    body = restore_svg_case(body)
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>Style preview</title><style>"
            "body{margin:0;background:#fbfbf9;color:#1b1b1a;"
            "font-family:Georgia,serif;line-height:1.65;}"
            ".page{max-width:44em;margin:3em auto;padding:0 1.5em;}"
            "@media(prefers-color-scheme:dark){body{background:#17171a;color:#eceae4}}"
            "</style></head><body><div class=\"page\">"
            + article_css(opts) + '<div class="cbm-article">' + body
            + "</div></div></body></html>")


# --------------------------------------------------------------- pictures ---
# Word records how big a picture is shown and whether text wraps around it.
# Reading that means the editor sizes and places a photograph in Word, the
# way they always have, and the article follows.

EMU_PER_INCH = 914400


def _text_column_inches(xml):
    """The width of the text column, for turning a picture's width into a share
    of it. Falls back to a typical 6.5in if the section is not described."""
    page = re.search(r'<w:pgSz\b[^>]*w:w="(\d+)"', xml)
    margins = re.search(r'<w:pgMar\b[^>]*>', xml)
    if not page:
        return 6.5
    width = int(page.group(1)) / 1440.0          # twentieths of a point
    left = right = 1.0
    if margins:
        ml = re.search(r'w:left="(\d+)"', margins.group(0))
        mr = re.search(r'w:right="(\d+)"', margins.group(0))
        if ml:
            left = int(ml.group(1)) / 1440.0
        if mr:
            right = int(mr.group(1)) / 1440.0
    return max(1.0, width - left - right)


def docx_pictures(path):
    """
    Every picture in the document, in order, with how Word shows it.

    side is "left", "right" or None; None means it sits in the text flow at
    full width rather than having text wrapped around it.
    """
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        return []
    column = _text_column_inches(xml)
    found = []
    for m in re.finditer(r"<w:drawing>.*?</w:drawing>", xml, re.S):
        frag = m.group(0)
        extent = re.search(r'<wp:extent\b[^>]*cx="(\d+)"[^>]*cy="(\d+)"', frag)
        width_in = int(extent.group(1)) / EMU_PER_INCH if extent else column
        height_in = int(extent.group(2)) / EMU_PER_INCH if extent else 0
        alt = ""
        doc_pr = re.search(r"<wp:docPr\b[^>]*>", frag)
        if doc_pr:
            descr = re.search(r'descr="([^"]*)"', doc_pr.group(0))
            if descr:
                alt = descr.group(1).strip()
        side = None
        if "<wp:anchor" in frag and not re.search(r"<wp:wrapNone\b", frag):
            if re.search(r"<wp:wrap(Square|Tight|Through)\b", frag):
                align = re.search(r"<wp:align>(left|right)</wp:align>", frag)
                side = align.group(1) if align else "left"
        share = max(10, min(100, round(100.0 * width_in / column)))
        found.append({
            "width_in": round(width_in, 2),
            "height_in": round(height_in, 2),
            "percent": share,
            "side": side,
            "alt": alt,
        })
    return found


def pictures_awaiting(html):
    """Every picture marker in an article, in order."""
    soup = BeautifulSoup(html, "html.parser")
    waiting = []
    for figure in soup.find_all("figure", class_="cbm-figure"):
        if figure.find("div", class_="cbm-image-missing") is None:
            continue
        waiting.append({
            "file": figure.get("data-cbm-file", ""),
            "alt": figure.get("data-cbm-alt", ""),
        })
    return waiting


def place_pictures(html, addresses, widths=(600, 1000, 1600)):
    """
    Replace each marker with the real picture, once it has been uploaded and
    has an address. addresses maps a file name to its address.

    Squarespace resizes on request, so a set of widths is offered and the
    browser takes whichever suits the reader's screen.
    """
    soup = BeautifulSoup(html, "html.parser")
    placed, left = 0, 0
    for figure in soup.find_all("figure", class_="cbm-figure"):
        slot = figure.find("div", class_="cbm-image-missing")
        if slot is None:
            continue
        name = figure.get("data-cbm-file", "")
        address = (addresses.get(name) or "").strip()
        if not address:
            left += 1
            continue
        picture = soup.new_tag("img")
        picture["src"] = address
        picture["alt"] = figure.get("data-cbm-alt", "")
        picture["loading"] = "lazy"
        if "squarespace" in address and "?" not in address:
            picture["srcset"] = ", ".join(
                f"{address}?format={w}w {w}w" for w in widths)
            picture["sizes"] = "(min-width: 700px) 50vw, 100vw"
        slot.replace_with(picture)
        placed += 1
    return restore_svg_case(tidy_lines(soup.decode())), placed, left
