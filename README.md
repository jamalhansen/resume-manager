# Resume Manager

One pool of everything you've done, and a tailored, branded resume PDF for each role you apply for.

- **A pool, not a resume.** Jobs, accomplishments, talks, writing, projects and awards live in a local SQLite database. Each entry can carry topics, a strength score and where the claim came from.
- **Tailored to a posting.** Claude picks, orders and lightly rewords your material for the role, and tells you what the posting asks for that your record doesn't show.
- **It can't make things up.** Wording that adds a number, name or bigger claim is rejected and your own words are used. A review sheet shows every change next to the original.
- **Seven looks, three layouts.** Change fonts, colors and style with one flag or one small file. The PDF text is checked to be readable by hiring software.

## Setup

```bash
uv sync
uv run playwright install chromium
uv run resume-manager init
uv run resume-manager demo --brand all      # see every look with an invented person
```

## The web page

```bash
uv run resume-manager serve          # http://localhost:8431, this computer only
uv run resume-manager serve --lan    # other devices on your network too, with a passcode
```

Paste a posting, pick a look from pictures, then edit the lines, swap in others and download the PDF. **My career** is where you add, correct or switch off anything in the pool, or paste rough notes and approve what it finds.

With `--lan` every page needs the passcode in `web-access.json`, beside the database (`~/.local/share/resume-manager/`). It is made on first use; change it there and restart. Traffic is plain HTTP, so use it on a network you trust and never forward the port to the internet.

It is the same on a Raspberry Pi or any small Linux machine: install it there, copy `resume.db` over, and run `serve --lan`. The PDF browser needs system libraries there: `python -m playwright install --with-deps chromium`. Keep one copy of the database as the real one. Two will drift apart.

macOS stops background services from opening `~/Documents` until someone clicks Allow, so keep `$RESUME_MANAGER_OUTPUT` out of there if you run the page as one.

## Fill the pool

```bash
uv run resume-manager import --ecv ~/resumes           # one Enhancv PDF, or a folder of them
uv run resume-manager import --linkedin export.zip     # LinkedIn data export
uv run resume-manager add "Cut close time by 3 days" --job "tech corp" --tag finance
uv run resume-manager add "Boring Kafka" --kind talk --venue "Data Day" --year 2024
uv run resume-manager collect notes.txt                # loose notes or a voice transcript
```

Importing several resumes merges repeats. From LinkedIn, unfinished degrees, expired certificates and the bare skills list come in hidden, so nothing untrue lands on a resume by itself. `collect` writes `additions.yaml` for you to review, quoting the words each entry came from. Nothing enters the pool until you run `import --yaml additions.yaml`.

```bash
uv run resume-manager pool                 # browse everything
uv run resume-manager pool python --sources
uv run resume-manager gaps                 # missing years, empty jobs, numbers that can't be right
uv run resume-manager export career.yaml   # edit it all in one file, then import --yaml career.yaml
```

Set `hidden: 1` on an entry to keep it but never use it.

## Make a resume

```bash
uv run resume-manager generate posting.txt
uv run resume-manager generate posting.txt --brand ledger --template executive
uv run resume-manager generate posting.txt --template all --target-questions "Biggest win?"
uv run resume-manager generate             # a general resume, no AI
```

Each run makes a folder in `~/.local/share/resume-manager/resumes/` (or `$RESUME_MANAGER_OUTPUT`) with the PDF, `review.md`, the posting and `plan.json`. **Read `review.md` before you send anything.** To change wording or the look, edit `plan.json` and run `resume-manager render plan.json --brand signal`.

## Looks

| `--brand` | Style |
|---|---|
| `emerald` | Default. Friendly sans, green bar, gold side rules |
| `ledger` | Traditional banking. Bookish serif, navy, ruled header |
| `chambers` | Formal and quiet. Old-style book serif, dark plum |
| `broadsheet` | Editorial. Newspaper serif, deep red |
| `graphite` | No color. Swiss sans in black and gray |
| `signal` | Modern tech. Geometric sans, blue header block |
| `terra` | Warm. Round sans, clay header block |

| `--template` | Layout |
|---|---|
| `brand` | Two columns |
| `executive` | One column, strengths first |
| `compact` | Plain and dense, for strict application systems |

For your own look, write only what differs:

```yaml
# my-brand.yaml
base: ledger
colors: {accent: "#7a1f3d", accent_text: "#7a1f3d"}
style: {header: band, headings: caps, marker: dash}
```

Then `--brand my-brand.yaml`, or set `RESUME_MANAGER_BRAND`. `resume_manager/brand/presets/emerald.yaml` shows every setting. The fonts are bundled under the SIL Open Font License.

## Privacy

The database lives at `~/.local/share/resume-manager/resume.db`, outside this repository. `generate` with a posting and `collect` send work history (and the notes) to the model provider. They leave out the name, email, phone, address and links in your profile. Notes are sent as written, so take out anything private first. Everything else runs on your computer.

The model needs `ANTHROPIC_API_KEY`; `--provider` and `--model` choose another.

## Development

```bash
uv run pytest
uvx ruff check . && uvx ruff format .
uv run python scripts/make_look_pictures.py   # after changing a look or layout
```

## License

MIT. Fonts: SIL Open Font License, in `resume_manager/brand/fonts/`.
