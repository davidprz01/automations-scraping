# Google Maps Business Scraper

Extracts business listings from Google Maps using **Playwright** for browser automation.
Results are saved to both **CSV** and **Excel** files.

---

## Extracted fields

| Field    | Description                        |
|----------|------------------------------------|
| name     | Business name                      |
| address  | Street address                     |
| phone    | Phone number                       |
| website  | Website URL                        |
| rating   | Star rating (e.g. `4.5`)           |
| reviews  | Number of reviews                  |
| category | The search category you provided   |

---

## Setup

### 1. Create and activate a virtual environment (recommended)

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Install Playwright browsers (one-time)

```bash
playwright install chromium
```

---

## Usage

```bash
python scraper.py "<category>" "<city>" [options]
```

### Examples

```bash
# Scrape up to 60 dentists in Miami (headless by default)
python scraper.py "dentist" "Miami"

# Scrape up to 120 coffee shops in Seattle, visible browser
python scraper.py "coffee shop" "Seattle" --max 120 --headed

# Scrape gyms in Chicago and save to a custom folder
python scraper.py "gym" "Chicago" --out results/chicago
```

### All options

| Flag       | Default    | Description                                    |
|------------|------------|------------------------------------------------|
| `category` | *(required)* | Business type to search for                  |
| `city`     | *(required)* | City to search in                            |
| `--max N`  | `60`       | Maximum number of listings to collect          |
| `--headed` | off        | Show the browser window (useful for debugging) |
| `--out DIR`| `output/`  | Directory where CSV and Excel files are saved  |

---

## Output

Files are saved inside the `--out` directory (default: `output/`) with the naming convention:

```
output/
  coffee_shop_seattle.csv
  coffee_shop_seattle.xlsx
```

---

## Notes & tips

- **Rate limiting** – random delays (1–3 s) are built in between requests.
  If Google starts showing CAPTCHAs, increase delays or use `--headed` to solve them manually.
- **Result limits** – Google Maps typically shows ~120 results per search query.
  For broader coverage, split searches by neighbourhood or zip code.
- **Selector drift** – Google occasionally changes its HTML structure.
  If the scraper stops extracting data, update the `SEL_*` constants at the top of `scraper.py`.
- **Headless detection** – The browser disguises itself as a normal Chrome instance,
  but no stealth technique is 100 % foolproof.

---

## Project structure

```
gscraper/
├── scraper.py        # Main scraper (all logic in one file)
├── requirements.txt  # Python dependencies
└── README.md         # This file
```
