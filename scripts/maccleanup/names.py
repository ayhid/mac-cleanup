"""File naming for offloaded media: lowercase, ASCII where possible, no spaces."""

import os
import re
import unicodedata

_TOME = re.compile(r"^(.*?)[\s._-]*\b(?:tome|vol(?:ume)?|t|v)[\s._-]*0*(\d{1,4})\b", re.I)


def slugify(text, limit=120):
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
    # \w keeps non-Latin letters, so such titles do not collapse to nothing.
    slug = re.sub(r"[\W_]+", "-", stripped).strip("-")
    return slug[:limit].rstrip("-") or "untitled"


def media_filename(name, kind):
    stem, ext = os.path.splitext(name)
    if kind == "mangas":
        match = _TOME.match(stem)
        if match and match.group(1).strip(" ._-"):
            return "%s-t%03d%s" % (slugify(match.group(1)), int(match.group(2)), ext.lower())
    return slugify(stem) + ext.lower()
