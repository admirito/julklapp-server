# The offline cards

Everything here is data. `tools/build.sh` draws it into the card pack; no code changes when cards or whole
dashboards are added. A mistake stops the build and names the card.

- `pack.json`: the version of the pack, its dashboards in menu order, and the feasts that move.
  **Raise `version` with every change,** or Kindles that have the pack do not fetch the new one.
- One folder per dashboard, named by its `id`. Every `*.json` file in it is a list of cards. Their pictures
  are in its folder `images/`.
- A dashboard with `"mix": true` has no folder. It holds the cards of all the others that say `"mix": true`.

## A card

| Field | Meaning |
|---|---|
| `id` | never used again for another card |
| `kind` | a word for what it is about, such as `riddle` or `place` |
| `lang` | `de` or `en`; `any` for a `picture` and for `chess`, which are drawn in both |
| `pair` | the same in a card and its translation; missing when there is none |
| `strength` | 3 is loved, 2 is good, 1 is a calm filler |
| `mix` | whether it also belongs to the mix |
| `date` | optional: its day, such as `"12-31"`, or the name of a feast in `moving_days`. The Kindle shows it on that day |
| `source` | the small line at its bottom. CC BY and CC BY-SA want the author and the license there. Never name Project Gutenberg: a text that carries that name falls under their license |
| `license` | `own`, `public domain`, `CC0`, `CC BY 4.0` or `CC BY-SA 4.0` |

| `type` | Its own fields |
|---|---|
| `short` | `label` (the small line on top), `text`: up to 260 characters, set as large as they fit |
| `talk` | `label`, `text`: a question without an answer, for people to talk about. It stands in a speech bubble, with a line that says so |
| `story` | `label`, `title`, `text`: up to 1000 characters are one page. A line break starts a paragraph |
| `verse` | `label`, `original` (Persian: verse with one line for each half of it, or prose in one line, where a non-breaking space keeps words together), `title` if it has one, `text` (the translation) |
| `qa` | `label`, `question`, `answer`, and if useful `file` (a picture) and `answer_file` (another one for the answer). The answer is a page of its own. When `label` asks and `question` is only a claim, as in "True or false?", the label becomes the largest thing on the card |
| `picture` | `file`, `title`, `by` (artist and year, if known), `caption`. Title and caption have a text for `de` and one for `en` |
| `chess` | `fen`, `moves` (the opponent's first move, then the solution) and `mate_in`, at least 2, as in the Lichess database |

**A question without an answer is `talk`, one with an answer is `qa`,** so that nobody waits for an answer that never
comes. And no other card begins like an answer, as "Not true at all" does: whoever meets it looks for the question.

Pictures are gray and no larger than a card can show them, at most 1204 x 1400 pixels. Look at a new one on its card:
very dark ones need more light, and some old photographs need less of their edge.

## The order

Nobody has to sort anything. Each dashboard is shuffled when the pack is built, so that loved cards come at equal
distances, and pictures, stories and puzzles take turns. The order hangs on the ids: new cards slip in between, and
the others stay nearly where they were.

## Feasts that move

`moving_days` in `pack.json` lists the days up to 2046; the Iranian ones were worked out from the moment of the
spring equinox, and the arithmetic calendar gives the same days.

- `nowruz`: the day on which the new year begins by German time, always March 20 in these years. When the moment is
  after noon in Tehran, the first day of the Iranian year is the next one, and then that day is listed too.
- `yalda`: the evening of 30 Azar, the last day of autumn, on December 20 or 21.

## What changes all pictures

The Kindle loads only pictures that it does not have, and it knows them by their content. A change in how cards are
drawn, or another version of Pillow in `uv.lock`, makes every picture new, and then each Kindle loads the whole pack
again, more than 100 MB. `tools/release.sh cards` says how many pictures are new.
