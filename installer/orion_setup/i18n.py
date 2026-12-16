"""Czech (default) and English texts of the installer."""
LANG = {"value": "cs"}


def set_lang(lang):
    LANG["value"] = "en" if str(lang).lower().startswith("en") else "cs"


def lang():
    return LANG["value"]


def t(cs, en):
    """The text in the installer's language."""
    return en if LANG["value"] == "en" else cs
