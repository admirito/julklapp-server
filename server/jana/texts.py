"""Every text a person reads, in German and English. German uses "du".

The words for things are the same everywhere, also on the Kindle: its menu entries by name, offline
cards = Karten, Wi-Fi = WLAN, power button = Einschaltknopf.
"""

import datetime

from jana import models

#: key: (German, English)
TEXTS: dict[str, tuple[str, str]] = {
    # --- departure board ---------------------------------------------------------------------
    "transit": ("Abfahrten", "Departures"),
    "now": ("jetzt", "now"),
    "in_minutes": ("in {n} Min.", "in {n} min"),
    "at_time": ("um {time}", "at {time}"),
    "and": (" und ", " and "),
    "then": ("danach {times}", "then {times}"),
    "then_every": ("dann etwa alle {n} Min.", "then about every {n} min"),
    "walk": ("{n} Min. zu Fuß", "{n} min walk"),
    "late": ("{n} Min. später", "{n} min late"),
    "early": ("{n} Min. früher", "{n} min early"),
    "on_time": ("pünktlich", "on time"),
    "timetable": ("laut Fahrplan", "by timetable"),
    "cancelled": ("{time} fällt aus", "{time} is cancelled"),
    "all_cancelled": ("Fällt aus: {times}", "Cancelled: {times}"),
    "no_departures": (
        "In den nächsten Stunden fährt hier nichts.",
        "Nothing leaves here in the next hours.",
    ),
    "none_of_yours": (
        "Von deinen Linien fährt hier gerade keine.",
        "None of your lines leaves here right now.",
    ),
    "no_data": (
        "Für diese Haltestelle kommen gerade keine Daten.",
        "There is no data for this stop right now.",
    ),
    "only_timetable": (
        "Zeiten laut Fahrplan. Verspätungen sind nicht bekannt.",
        "Times by the timetable. Delays are not known here.",
    ),
    "no_stops_near": (
        "In deiner Nähe fährt nichts ab. Darum siehst du hier das Wetter.",
        "Nothing leaves near you. That is why you see the weather here.",
    ),
    "no_transit": (
        "Die Abfahrten kommen gerade nicht an. Ich versuche es weiter.",
        "The departures do not arrive right now. I keep trying.",
    ),
    "old_delays": ("Verspätungen: Stand {time} Uhr", "Delays as of {time}"),
    "tram": ("Tram", "Tram"),
    "bus": ("Bus", "Bus"),
    "subway": ("U-Bahn", "Subway"),
    "suburban": ("S-Bahn", "S-Bahn"),
    "train": ("Zug", "Train"),
    "ferry": ("Fähre", "Ferry"),
    "lift": ("Bahn", "Lift"),
    "other": ("", ""),
    # --- weather -----------------------------------------------------------------------------
    "weather": ("Wetter", "Weather"),
    "as_of": ("Stand {time} Uhr", "as of {time}"),
    "source_code": ("Quellcode", "Source code"),
    "data_from": ("Daten: {source}", "Data: {source}"),
    "sky_clear": ("Klar", "Clear"),
    "sky_sunny": ("Sonnig", "Sunny"),
    "sky_partly": ("Etwas bewölkt", "Partly cloudy"),
    "sky_cloudy": ("Bewölkt", "Cloudy"),
    "sky_fog": ("Nebel", "Fog"),
    "sky_drizzle": ("Nieselregen", "Drizzle"),
    "sky_rain": ("Regen", "Rain"),
    "sky_heavy_rain": ("Starker Regen", "Heavy rain"),
    "sky_ice": ("Glatteisregen", "Freezing rain"),
    "sky_snow": ("Schnee", "Snow"),
    "sky_thunder": ("Gewitter", "Thunderstorm"),
    "feels_like": ("fühlt sich an wie {t}", "feels like {t}"),
    "today_from_to": ("heute {low} bis {high}", "today {low} to {high}"),
    "from_to": ("{low} bis {high}", "{low} to {high}"),
    "hour": ("{h} Uhr", "{h}:00"),
    "tomorrow": ("Morgen", "Tomorrow"),
    "sun": ("Sonne {rise} bis {set} Uhr", "Sun {rise} to {set}"),
    "dry": ("Es bleibt trocken.", "It stays dry."),
    "rain_all_day": ("Es bleibt nass.", "It stays wet."),
    "around": ("gegen {h} Uhr", "about {h}:00"),
    "around_tomorrow": ("morgen gegen {h} Uhr", "about {h}:00 tomorrow"),
    "midnight": ("Mitternacht", "midnight"),
    "rain_until": ("Regen bis {time}, dann trocken.", "Rain until {time}, then dry."),
    "rain_until_again": (
        "Regen bis {time}, später noch einmal.",
        "Rain until {time}, and again later.",
    ),
    "rain_from": ("Trocken bis {time}, dann Regen.", "Dry until {time}, then rain."),
    "snow_all_day": ("Es schneit immer weiter.", "It keeps snowing."),
    "snow_until": ("Schnee bis {time}.", "Snow until {time}."),
    "snow_until_again": (
        "Schnee bis {time}, später noch einmal.",
        "Snow until {time}, and again later.",
    ),
    "snow_from": ("Trocken bis {time}, dann Schnee.", "Dry until {time}, then snow."),
    "day_dry": ("trocken", "dry"),
    "day_some_rain": ("etwas Regen", "some rain"),
    "day_much_rain": ("viel Regen", "a lot of rain"),
    "day_snow": ("Schnee", "snow"),
    "day_ice": ("Glatteis möglich", "ice possible"),
    "day_thunder": ("Gewitter", "thunderstorm"),
    "day_stormy": ("Sturm", "storm"),
    "stormy": (
        "Stürmisch: Böen bis {n} km/h, am stärksten {time}.",
        "Stormy: gusts up to {n} km/h, strongest at {time}.",
    ),
    # --- Jana's cards and messages -----------------------------------------------------------
    # Jana is the voice of the gift. The Kindle writes her birthday messages in the same voice
    # (kindle/jana.koplugin/jana/birthday_texts.lua).
    "site": ("Janas Julklapp", "Jana's Julklapp"),
    "from_jana": ("Deine Jana", "Love, Jana"),
    "gift_story": (
        "Hallo! Ich bin Jana. Dieser kleine Kindle ist mein Julklapp-Geschenk für dich!",
        "Hi! I'm Jana. This little Kindle is my Julklapp present for you!",
    ),
    "gift_press": (
        "Drück den kleinen Knopf am Rand!",
        "Press the small button on the edge!",
    ),
    "starter_christmas": ("Frohe Weihnachten!", "Merry Christmas!"),
    "starter_welcome": ("Willkommen!", "Welcome!"),
    "starter_steps": (
        "1. Öffne die Kamera an deinem Handy.\n2. Halte sie auf den Code.\n3. Tippe auf den Link.",
        "1. Open the camera on your phone.\n2. Point it at the code.\n3. Tap the link.",
    ),
    "starter_why": (
        "Dann zeige ich dir Abfahrten und Wetter bei dir.",
        "Then I show you departures and the weather near you.",
    ),
    "starter_or": ("Ohne Kamera: Öffne auf dem Handy", "Without a camera, open on your phone"),
    "starter_code": ("und tippe {code}", "and type {code}"),
    "farewell_title": ("Danke!", "Thank you!"),
    "farewell": (
        "Ein schönes Jahr ist um. Abfahrten und Nachrichten von Familie und Freunden hören auf. "
        "Ich schreibe dir weiter, und die Seite „Heute“, deine Bücher, Geschichten, Rätsel und "
        "Bilder bleiben.",
        "A lovely year has passed. Departures and messages from family and friends stop. I will "
        "keep writing to you, and the Today page, your books, stories, puzzles and pictures stay.",
    ),
    "charge_title": ("Bitte lade mich auf.", "Please charge me."),
    "charge": (
        "Mein Akku ist fast leer. Steck das Ladekabel ein, dann geht es gleich weiter.",
        "My battery is almost empty. Plug in the charger and I will carry on.",
    ),
    "jana_welcome": (
        "Hallo, ich bin Jana. Tippe irgendwo auf den Bildschirm, "
        "dann zeigt dir der Kindle, was er schon kann. Hier kommen auch Nachrichten von Familie "
        "und Freunden an.",
        "Hi, I'm Jana. Tap anywhere on the screen and the "
        "Kindle shows you what it can already do. Messages from family and friends arrive here "
        "too.",
    ),
    "jana_end": (
        "Bald heißt es Tschüss sagen. Am {date} hören Abfahrten und Nachrichten von Familie und "
        "Freunden auf. Ich schreibe dir weiter, und alles andere bleibt. Fragen? {contact}",
        "Soon it is time to say goodbye. On {date}, departures and messages from family and "
        "friends stop. I will keep writing to you, and everything else stays. Questions? "
        "{contact}",
    ),
    # --- offline cards -----------------------------------------------------------------------
    "chess": ("Schach", "Chess"),
    "white": ("Weiß", "White"),
    "black": ("Schwarz", "Black"),
    "chess_mate": (
        "{side} zieht und setzt in {n} Zügen matt.",
        "{side} moves and mates in {n}.",
    ),
    "answer": ("Lösung", "Answer"),
    "answer_next": ("Die Lösung kommt beim Weiterblättern.", "Turn the page for the answer."),
    "no_answer": (
        "Hier gibt es keine Lösung: Erzählt es euch!",
        "There is no right answer: tell each other!",
    ),
    # --- phone pages: code and address -------------------------------------------------------
    "go_on": ("Weiter", "Continue"),
    "save": ("Speichern", "Save"),
    "back": ("Zurück", "Back"),
    "help": ("Hilfe", "Help"),
    "again": ("Noch einmal versuchen", "Try again"),
    "code_title": ("Richte deinen Kindle ein", "Set up your Kindle"),
    "code_body": (
        "Tippe auf dem Kindle irgendwo auf den Bildschirm, dann auf „Adresse & Abfahrten“. Dort "
        "steht ein Code. Scanne ihn mit der Kamera, oder tippe ihn hier ein.",
        'On the Kindle, tap anywhere on the screen, then "Address & departures". It shows a code. '
        "Scan it with the camera, or type it here.",
    ),
    "code_label": ("Code", "Code"),
    "code_message_hint": (
        "Du willst eine Nachricht schreiben? Dafür gibt es einen eigenen Link. Frag die Person, "
        "der der Kindle gehört.",
        "Do you want to write a message? That needs its own link. Ask the person who owns the "
        "Kindle.",
    ),
    "error_code": (
        "Dieser Code gilt nicht (mehr). Auf dem Kindle steht immer der aktuelle.",
        "This code is not valid (any more). The Kindle always shows the current one.",
    ),
    "jana_hello": (
        "Hallo! Ich bin Jana, und das ist mein Julklapp-Geschenk. Ich habe nur eine "
        "Frage, dann zeigt dein Kindle Abfahrten und Wetter bei dir.",
        "Hi! I'm Jana, and this is my Julklapp present. I have just one question, "
        "then your Kindle shows departures and the weather near you.",
    ),
    "address_title": ("Wo steht dein Kindle?", "Where does your Kindle live?"),
    "address_label": ("Straße, Hausnummer und Ort", "Street, number and town"),
    "address_example": ("z. B. Rathausplatz 2, Freiburg", "e.g. Rathausplatz 2, Freiburg"),
    "address_pick": ("Welche Adresse ist es?", "Which address is it?"),
    "address_not_there": ("Nicht dabei?", "Not in the list?"),
    "address_busy": ("Ich suche Haltestellen ...", "Looking for stops ..."),
    "address_privacy": (
        "Wer den Server betreibt, kann deine Adresse sehen, und der "
        "Fahrplandienst Transitous bekommt sie für die Abfahrten, in der Schweiz auch der "
        "Schweizer Fahrplandienst opentransportdata.swiss. Wenn sie in der Schweiz liegen kann, "
        "sucht auch das Schweizer Bundesamt swisstopo danach. Wenn du das nicht möchtest, nimm "
        "eine Haltestelle oder Straße in der Nähe.",
        "Whoever runs the server can see your address, and the timetable service "
        "Transitous gets it for the departures, in Switzerland also the Swiss timetable service "
        "opentransportdata.swiss. If it can be in Switzerland, the Swiss federal office swisstopo "
        "looks for it too. If you would rather not, take a stop or a street nearby.",
    ),
    "address_near": (
        "Genau diese Adresse habe ich nicht gefunden. Nimm, was am nächsten liegt, zum Beispiel "
        "deinen Ort. Oder versuch es noch einmal anders.",
        "I could not find exactly this address. Take what is nearest, such as your town. Or try "
        "again in other words.",
    ),
    "search": ("Suchen", "Search"),
    "searching": ("Ich suche ...", "Searching ..."),
    "error_search": (
        "Die Suche antwortet gerade nicht. Versuch es gleich noch einmal.",
        "The search does not answer right now. Please try again in a moment.",
    ),
    "error_search_part": (
        "Ein Teil der Adresssuche antwortet gerade nicht. Versuch es in einer Minute noch einmal. "
        "Oder nimm erst einmal deinen Ort und trag die genaue Adresse später ein.",
        "Part of the address search does not answer right now. Try again in a minute. Or take your "
        "town for now and enter the exact address later.",
    ),
    "error_nothing_found": (
        "Das habe ich nicht gefunden. Versuch es mit Straße, Hausnummer und Ort, oder nur mit dem "
        "Ort.",
        "I could not find that. Try street, number and town, or only the town.",
    ),
    "home": ("Zuhause", "Home"),
    "mail_write": ("E-Mail schreiben", "Write an e-mail"),
    "mail_picture": (
        "Die E-Mail-Adresse als Bild. Sie steht auch auf dem Kindle im Menü unter „Hilfe“.",
        'The e-mail address as a picture. It is also on the Kindle, under "Help" in the menu.',
    ),
    # --- phone pages: overview ---------------------------------------------------------------
    "overview_title": ("Dein Kindle", "Your Kindle"),
    "status_never": (
        "Dein Kindle hat sich noch nicht gemeldet.",
        "Your Kindle has not called yet.",
    ),
    "status_never_detail": ("Ist er an und im WLAN?", "Is it on, and on the Wi-Fi?"),
    "status_silent": (
        "Dein Kindle meldet sich gerade nicht.",
        "Your Kindle is not answering right now.",
    ),
    "status_silent_detail": (
        "Zuletzt {time}. Wenn er schläft, drück kurz den Einschaltknopf. Ist er im WLAN? Wenn ein "
        "Buch offen ist, kommt alles Neue, sobald du es schließt.",
        "Last contact {time}. If it is asleep, press the power button briefly. Is it on the Wi-Fi? "
        "If a book is open, everything new arrives as soon as you close it.",
    ),
    "status_done": ("Dein Kindle ist auf dem neuesten Stand.", "Your Kindle is up to date."),
    "status_done_detail": ("Zuletzt gemeldet {time}.", "Last contact {time}."),
    "status_done_battery": (
        "Dein Kindle ist auf dem neuesten Stand.",
        "Your Kindle is up to date.",
    ),
    "status_done_battery_detail": (
        "Zuletzt gemeldet {time}. Er läuft auf Akku und schläft zwischendurch.",
        "Last contact {time}. It runs on battery and sleeps in between.",
    ),
    "status_soon": (
        "Gespeichert. Dein Kindle holt es in etwa {n} Sekunden.",
        "Saved. Your Kindle fetches it in about {n} seconds.",
    ),
    "status_soon_detail": (
        "Lass diese Seite offen, dann siehst du, wann es da ist.",
        "Keep this page open and you will see when it is there.",
    ),
    "status_sleeping": (
        "Gespeichert. Drück jetzt kurz den Einschaltknopf am Kindle.",
        "Saved. Now press the power button on the Kindle briefly.",
    ),
    "status_sleeping_detail": (
        "Er läuft auf Akku und schläft. Wenn nichts passiert, drück noch einmal.",
        "It runs on battery and sleeps. If nothing happens, press once more.",
    ),
    "status_sleeping_until": (
        "Gespeichert. Drück jetzt kurz den Einschaltknopf am Kindle.",
        "Saved. Now press the power button on the Kindle briefly.",
    ),
    "status_sleeping_until_detail": (
        "Er läuft auf Akku und schläft. Wenn nichts passiert, drück noch einmal. Von selbst "
        "holt er es gegen {time} Uhr.",
        "It runs on battery and sleeps. If nothing happens, press once more. By itself it "
        "fetches this at about {time}.",
    ),
    "today_at": ("um {time} Uhr", "at {time}"),
    "yesterday_at": ("gestern um {time} Uhr", "yesterday at {time}"),
    "on_day": ("am {day}", "on {day}"),
    "settings": ("Einstellungen", "Settings"),
    "set_address": ("Adresse", "Address"),
    "set_stops": ("Haltestellen und Linien", "Stops and lines"),
    "settings_hint": (
        "Sprache, Hauptseite, Akku und Licht stellst du auf dem Kindle ein: Tippe auf den "
        "Bildschirm, dann auf „Einstellungen“.",
        "Language, main page, battery and light are set on the Kindle: tap the screen, then "
        '"Settings".',
    ),
    "set_name": ("Name auf dem Kindle", "Name on the Kindle"),
    "no_stops": ("keine ausgewählt", "none chosen"),
    "stops_searching": (
        "Ich suche noch Haltestellen. Bis dahin zeigt dein Kindle das Wetter.",
        "I am still looking for stops. Until then your Kindle shows the weather.",
    ),
    "stops_none_near": (
        "In deiner Nähe fährt nichts ab. Darum zeigt dein Kindle das Wetter statt der Abfahrten.",
        "Nothing leaves near you. So your Kindle shows the weather in place of the departures.",
    ),
    "stops_none_why": (
        "Ich habe 3 km rund um die Adresse gesucht und für die nächsten Tage keinen Bus und keine "
        "Bahn gefunden. Stimmt die Adresse? Dann kannst du stattdessen die Haltestelle eintragen, "
        "von der du meistens fährst.",
        "I looked 3 km around the address and found no bus or train for the next days. Is the "
        "address right? Then you can enter the stop that you usually leave from instead.",
    ),
    "stops_none_change": (
        "Andere Adresse oder Haltestelle eintragen",
        "Enter another address or a stop",
    ),
    "stops_too_many": (
        "Bei dir fährt mehr ab, als auf den Kindle passt. Er zeigt, was als Nächstes kommt. "
        "Wähle unter „Haltestellen und Linien“ aus, was dir wichtig ist.",
        "More leaves near you than fits on the Kindle. It shows what comes next. Choose what "
        'matters to you under "Stops and lines".',
    ),
    "until": (
        "Abfahrten und Nachrichten von Familie und Freunden laufen bis {date}. Alles andere "
        "bleibt: die Seite „Heute“, Bücher, Geschichten, Rätsel, und Jana schreibt weiter.",
        "Departures and messages from family and friends run until {date}. Everything else "
        "stays: the Today page, books, stories, puzzles, and Jana keeps writing.",
    ),
    "paused": (
        "Abfahrten und Wetter machen gerade eine Pause. Deine Einstellungen bleiben.",
        "Departures and weather are taking a break. Your settings stay.",
    ),
    "ended_title": ("Das Online-Jahr ist zu Ende.", "The online year is over."),
    "ended": (
        "Die Seite „Heute“, Bücher, Geschichten, Rätsel und Bilder bleiben auf deinem Kindle.",
        "The Today page, books, stories, puzzles and pictures stay on your Kindle.",
    ),
    # --- phone pages: one question each ------------------------------------------------------
    "stops_title": ("Welche Haltestellen?", "Which stops?"),
    "stops_body": (
        "Wähle, was dein Kindle zeigen soll. Tippe Linien an, die du nie nimmst, dann "
        "verschwinden sie. So bleibt mehr Platz für die anderen.",
        "Choose what your Kindle should show. Tap the lines you never take and they disappear. "
        "That leaves more room for the others.",
    ),
    "stops_automatic": (
        "Bis jetzt wählt dein Kindle selbst, was am nächsten ist.",
        "So far your Kindle picks what is nearest by itself.",
    ),
    "stops_quiet": ("hier fährt gerade nichts", "nothing leaves right now"),
    "stops_farther": ("Haltestellen weiter weg zeigen", "Show stops farther away"),
    "stops_reset": ("Wieder den Kindle wählen lassen", "Let the Kindle pick again"),
    "stops_later": (
        "Der Fahrplandienst antwortet gerade nicht. Versuch es in ein paar Minuten noch einmal.",
        "The timetable service does not answer right now. Please try again in a few minutes.",
    ),
    "stops_none": (
        "In der Nähe habe ich keine Haltestelle gefunden. Dein Kindle zeigt dir das Wetter. "
        "Wenn du eine Haltestelle kennst, gib sie als Adresse ein.",
        "I found no stop nearby. Your Kindle shows you the weather. If you know a stop, enter "
        "it as the address.",
    ),
    "name_title": ("Wie heißt dieser Ort?", "What do you call this place?"),
    "name_label": ("Steht groß oben auf dem Kindle", "Shown large at the top of the Kindle"),
    # --- phone pages: messages ---------------------------------------------------------------
    "messages_title": ("Nachrichten", "Messages"),
    "link_teaser": (
        "Familie und Freunde können dir kurze Nachrichten auf den Kindle schreiben. Dafür gibt "
        "es einen Link.",
        "Family and friends can write short messages to your Kindle. There is a link for that.",
    ),
    "link_open": ("Link zeigen und teilen", "Show and share the link"),
    "link_body": (
        "Wer diesen Link hat, kann dir eine Nachricht auf den Kindle schreiben. Teile ihn mit "
        "Familie und Freunden.",
        "Anybody with this link can write a message to your Kindle. Share it with family and "
        "friends.",
    ),
    "link_share": ("Link teilen", "Share the link"),
    "link_share_text": (
        "Schreib mir eine Nachricht auf meinen Kindle:",
        "Write a message to my Kindle:",
    ),
    "copied": ("Kopiert", "Copied"),
    "link_qr": ("Als Code zum Scannen zeigen", "Show as a code to scan"),
    "link_warning": (
        "Stell ihn nicht öffentlich ins Internet. Einen neuen Link bekommst du über die Hilfe.",
        "Do not post it in public. If you need a new link, see Help.",
    ),
    "message_title": ("Schreib eine Nachricht auf den Kindle", "Write a message to the Kindle"),
    "message_body": (
        "Ein paar liebe Worte, und sie erscheinen auf dem Kindle-Bildschirm.",
        "A few kind words, and they appear on the Kindle's screen.",
    ),
    "message_name": ("Dein Name", "Your name"),
    "message_text": ("Deine Nachricht", "Your message"),
    "message_max": ("Höchstens {n} Zeichen.", "At most {n} characters."),
    "message_left": ("Noch {{n}} Zeichen.", "{{n}} characters left."),
    "message_day": ("Wann soll sie erscheinen?", "When should it appear?"),
    "message_day_hint": (
        "Heute heißt: sobald der Kindle das nächste Mal nachschaut. Für einen Geburtstag kannst "
        "du auch einen späteren Tag wählen.",
        "Today means: as soon as the Kindle checks again. For a birthday you can also choose a "
        "later day.",
    ),
    "message_privacy": (
        "Deine Nachricht lesen alle, die den Kindle benutzen, und wer die Seite betreibt.",
        "Everybody who uses the Kindle can read your message, and so can whoever runs this page.",
    ),
    "send": ("Abschicken", "Send"),
    "sending": ("Wird geschickt ...", "Sending ..."),
    "error_name": ("Schreib bitte deinen Namen dazu.", "Please add your name."),
    "error_text": ("Schreib bitte eine Nachricht.", "Please write a message."),
    "error_day": (
        "Wähle bitte einen Tag von heute bis {date}.",
        "Please choose a day from today to {date}.",
    ),
    "error_limit": (
        "Heute sind schon sehr viele Nachrichten gekommen. Versuch es morgen noch einmal.",
        "A lot of messages came in today already. Please try again tomorrow.",
    ),
    "sent_title": ("Danke, {name}!", "Thank you, {name}!"),
    "sent_today": (
        "Deine Nachricht erscheint, sobald der Kindle das nächste Mal nachschaut.",
        "Your message appears as soon as the Kindle checks again.",
    ),
    "sent_later": ("Deine Nachricht erscheint am {day}.", "Your message appears on {day}."),
    "another": ("Noch eine schreiben", "Write another one"),
    "no_more_messages": (
        "Auf diesen Kindle kann man keine Nachrichten mehr schicken.",
        "This Kindle takes no more messages.",
    ),
    # --- phone pages: when something is wrong ------------------------------------------------
    "gone_title": ("Hier ist nichts", "Nothing here"),
    "gone": (
        "Diesen Link gibt es nicht, oder nicht mehr. Frag die Person, von der du ihn hast, nach "
        "einem neuen.",
        "This link does not exist, or not any more. Ask the person who gave it to you for a new "
        "one.",
    ),
    "broken_title": ("Das hat nicht geklappt", "That did not work"),
    "broken": (
        "Der Fehler liegt bei mir, nicht bei dir. Versuch es in einer Minute noch einmal.",
        "The fault is mine, not yours. Please try again in a minute.",
    ),
}

#: The stamp on the gift card of the Zweitschrift, the second gift Kindle, from top to bottom: what
#: it is in German and English, what stands on a certified copy in Iran ("copy equal to the
#: original"), and who certifies it.
STAMP = ("ZWEITSCHRIFT", "Duplicate original", "کپی برابر اصل", "Beglaubigt: Jana")


def t(key: str, lang: models.Lang, **values: object) -> str:
    """The text for `key`, with its {placeholders} filled in."""
    return TEXTS[key][0 if lang == "de" else 1].format(**values)


def degrees(value: float) -> str:
    """A temperature. The dash is easier to see than a hyphen, and our font has no minus sign."""
    return f"{round(value)}°".replace("-", "–")


# --- dates -----------------------------------------------------------------------------------

DAYS = {
    "de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
MONTHS = {
    "de": (
        "Januar", "Februar", "März", "April", "Mai", "Juni",
        "Juli", "August", "September", "Oktober", "November", "Dezember",
    ),
    "en": (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ),
}  # fmt: skip


def weekday(day: datetime.date, lang: models.Lang) -> str:
    """Such as "Dienstag", "Tuesday"."""
    return DAYS[lang][day.weekday()]


def weekday_short(day: datetime.date, lang: models.Lang) -> str:
    """Such as "Di", "Tue"."""
    return DAYS[lang][day.weekday()][: 2 if lang == "de" else 3]


def day_month(day: datetime.date, lang: models.Lang) -> str:
    """Such as "15. Dezember", "December 15"."""
    month = MONTHS[lang][day.month - 1]
    return f"{day.day}. {month}" if lang == "de" else f"{month} {day.day}"


def full_date(day: datetime.date, lang: models.Lang) -> str:
    """Such as "15. Dezember 2027", "December 15, 2027"."""
    return f"{day_month(day, lang)}{'' if lang == 'de' else ','} {day.year}"


def moment(when: datetime.datetime, now: datetime.datetime, lang: models.Lang) -> str:
    """Such as "at 14:32", "yesterday at 14:32", "on December 12"."""
    days = (now.date() - when.date()).days
    if days == 0:
        return t("today_at", lang, time=f"{when:%H:%M}")
    if days == 1:
        return t("yesterday_at", lang, time=f"{when:%H:%M}")
    return t("on_day", lang, day=day_month(when.date(), lang))
