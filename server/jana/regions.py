"""The codes of German states and Swiss cantons (ISO 3166-2). The Kindle needs them, because
holidays differ between them."""

#: Code to the names that our sources use, in each language of the country.
NAMES = {
    "DE-BW": ("Baden-Württemberg",),
    "DE-BY": ("Bayern",),
    "DE-BE": ("Berlin",),
    "DE-BB": ("Brandenburg",),
    "DE-HB": ("Bremen",),
    "DE-HH": ("Hamburg",),
    "DE-HE": ("Hessen",),
    "DE-MV": ("Mecklenburg-Vorpommern",),
    "DE-NI": ("Niedersachsen",),
    "DE-NW": ("Nordrhein-Westfalen",),
    "DE-RP": ("Rheinland-Pfalz",),
    "DE-SL": ("Saarland",),
    "DE-SN": ("Sachsen",),
    "DE-ST": ("Sachsen-Anhalt",),
    "DE-SH": ("Schleswig-Holstein",),
    "DE-TH": ("Thüringen",),
    "CH-AG": ("Aargau",),
    "CH-AI": ("Appenzell Innerrhoden",),
    "CH-AR": ("Appenzell Ausserrhoden",),
    "CH-BE": ("Bern", "Berne"),
    "CH-BL": ("Basel-Landschaft",),
    "CH-BS": ("Basel-Stadt",),
    "CH-FR": ("Freiburg", "Fribourg"),
    "CH-GE": ("Genf", "Genève"),
    "CH-GL": ("Glarus",),
    "CH-GR": ("Graubünden", "Grischun", "Grigioni"),
    "CH-JU": ("Jura",),
    "CH-LU": ("Luzern",),
    "CH-NE": ("Neuenburg", "Neuchâtel"),
    "CH-NW": ("Nidwalden",),
    "CH-OW": ("Obwalden",),
    "CH-SG": ("St. Gallen",),
    "CH-SH": ("Schaffhausen",),
    "CH-SO": ("Solothurn",),
    "CH-SZ": ("Schwyz",),
    "CH-TG": ("Thurgau",),
    "CH-TI": ("Tessin", "Ticino"),
    "CH-UR": ("Uri",),
    "CH-VD": ("Waadt", "Vaud"),
    "CH-VS": ("Wallis", "Valais"),
    "CH-ZG": ("Zug",),
    "CH-ZH": ("Zürich",),
}
#: What a source may put in front of the name: "Kanton Bern", "Freie Hansestadt Bremen".
TITLES = ("Kanton ", "Land ", "Freie Hansestadt ", "Freie und Hansestadt ")

_codes = {(code[:2], name): code for code, names in NAMES.items() for name in names}


def code(country: str, name: str) -> str | None:
    """The code of a state or canton, or None for any other region."""
    for title in TITLES:
        name = name.removeprefix(title)
    return _codes.get((country, name.split("/")[0]))
