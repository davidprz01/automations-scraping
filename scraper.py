"""
Google Maps Business Scraper
Uses Playwright to extract business data from Google Maps search results.
"""

import asyncio
import csv
import re
import time
import random
from dataclasses import dataclass, fields, asdict
from typing import Optional
from pathlib import Path

from playwright.async_api import async_playwright, Page, TimeoutError as PlaywrightTimeout
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class Business:
    name: str = ""
    address: str = ""
    phone: str = ""
    website: str = ""
    rating: str = ""
    reviews: str = ""
    category: str = ""


# ---------------------------------------------------------------------------
# Selectors  (update here if Google changes its DOM)
# ---------------------------------------------------------------------------

SEL_RESULT_ITEMS   = 'a[href*="/maps/place/"]'
SEL_PANEL          = 'div[role="main"]'
SEL_NAME           = 'h1.DUwDvf'
SEL_RATING         = 'div.F7nice span[aria-hidden="true"]'
SEL_REVIEWS        = 'div.F7nice > span:last-child span[role="img"]'
SEL_ADDRESS        = 'button[data-item-id="address"] .Io6YTe'
SEL_PHONE          = 'button[data-item-id^="phone"] .Io6YTe'
SEL_WEBSITE        = 'a[data-item-id="authority"] .Io6YTe'


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def random_delay(lo: float = 1.2, hi: float = 3.0) -> None:
    time.sleep(random.uniform(lo, hi))


def sanitize_filename(text: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "_", text)


# ---------------------------------------------------------------------------
# Core scraper
# ---------------------------------------------------------------------------

class GoogleMapsScraper:
    def __init__(self, headless: bool = True, max_results: int = 120):
        self.headless = headless
        self.max_results = max_results

    # ------------------------------------------------------------------
    # Browser helpers
    # ------------------------------------------------------------------

    async def _new_browser(self, playwright):
        browser = await playwright.chromium.launch(
            headless=self.headless,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/121.0.0.0 Safari/537.36"
            ),
            locale="en-US",
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        # Hide webdriver flag
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        page = await context.new_page()
        return browser, context, page

    # ------------------------------------------------------------------
    # Navigate to search
    # ------------------------------------------------------------------

    async def _search(self, page: Page, category: str, city: str) -> None:
        query = f"{category} in {city}"
        url = f"https://www.google.com/maps/search/{query.replace(' ', '+')}"
        print(f"[*] Navigating to: {url}")
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        await page.wait_for_timeout(3000)

        # Dismiss cookie / consent dialogs if present
        for selector in [
            'button[aria-label*="Accept"]',
            'button[aria-label*="Agree"]',
            'button[id="L2AGLb"]',           # Google "Accept all"
        ]:
            try:
                btn = page.locator(selector).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    await page.wait_for_timeout(1500)
                    break
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Scroll the results sidebar to load more listings
    # ------------------------------------------------------------------

    async def _scroll_results(self, page: Page, target: int) -> list[str]:
        """
        Scroll the left-hand results panel until we have `target` unique
        place URLs or we hit the end-of-results sentinel.
        Returns a deduplicated list of place URLs.
        """
        urls: list[str] = []
        seen: set[str] = set()

        # Locate the scrollable results container
        panel_selector = 'div[role="feed"]'
        try:
            await page.wait_for_selector(panel_selector, timeout=10_000)
        except PlaywrightTimeout:
            print("[!] Results feed not found – taking what's on screen.")
            return await self._collect_hrefs(page, seen)

        no_new_count = 0

        while len(urls) < target:
            new_hrefs = await self._collect_hrefs(page, seen)
            if new_hrefs:
                urls.extend(new_hrefs)
                seen.update(new_hrefs)
                no_new_count = 0
                print(f"    Found {len(urls)} listings so far…")
            else:
                no_new_count += 1

            # Stop if Google says "You've reached the end of the list"
            end_text = page.locator('p.fontBodyMedium span', has_text="end of the list")
            if await end_text.count() > 0:
                print("[*] Reached end of results.")
                break

            if no_new_count >= 4:
                print("[*] No new results after multiple scrolls – stopping.")
                break

            # Scroll the feed panel
            await page.evaluate(
                """
                const feed = document.querySelector('div[role="feed"]');
                if (feed) feed.scrollBy(0, 800);
                """
            )
            await page.wait_for_timeout(random.randint(1500, 2500))

        return urls[:target]

    async def _collect_hrefs(self, page: Page, seen: set) -> list[str]:
        elements = await page.query_selector_all(SEL_RESULT_ITEMS)
        new = []
        for el in elements:
            href = await el.get_attribute("href")
            if href and "/maps/place/" in href and href not in seen:
                new.append(href)
        return new

    # ------------------------------------------------------------------
    # Extract detail from an individual business page
    # ------------------------------------------------------------------

    async def _extract_detail(self, page: Page, url: str, category: str) -> Optional[Business]:
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=25_000)
            await page.wait_for_timeout(random.randint(1200, 2200))
        except PlaywrightTimeout:
            print(f"    [!] Timeout loading: {url}")
            return None

        biz = Business(category=category)

        async def _text(selector: str) -> str:
            try:
                el = page.locator(selector).first
                if await el.count() > 0:
                    return (await el.inner_text()).strip()
            except Exception:
                pass
            return ""

        biz.name    = await _text(SEL_NAME)
        biz.rating  = await _text(SEL_RATING)
        biz.address = await _text(SEL_ADDRESS)
        biz.phone   = await _text(SEL_PHONE)
        biz.website = await _text(SEL_WEBSITE)

        # Review count — parse text "(1,234)" which is locale-independent;
        # fall back to aria-label if text has no digits.
        try:
            rev_el = page.locator(SEL_REVIEWS).first
            if await rev_el.count() > 0:
                text = (await rev_el.inner_text()).strip()
                nums = re.findall(r"[\d,]+", text)
                if nums:
                    biz.reviews = nums[0].replace(",", "")
                else:
                    label = await rev_el.get_attribute("aria-label") or ""
                    nums = re.findall(r"[\d,]+", label)
                    biz.reviews = nums[0].replace(",", "") if nums else ""
        except Exception:
            pass

        if not biz.name:
            return None

        return biz

    # ------------------------------------------------------------------
    # Public entry-point
    # ------------------------------------------------------------------

    async def run(self, category: str, city: str) -> list[Business]:
        results: list[Business] = []

        async with async_playwright() as pw:
            browser, context, page = await self._new_browser(pw)
            try:
                await self._search(page, category, city)
                urls = await self._scroll_results(page, self.max_results)

                print(f"[*] Collected {len(urls)} listing URLs. Extracting details…\n")

                for i, url in enumerate(urls, 1):
                    print(f"  [{i}/{len(urls)}] Scraping…")
                    biz = await self._extract_detail(page, url, category)
                    if biz:
                        results.append(biz)
                        print(f"         → {biz.name}")
                    random_delay(1.0, 2.5)

            finally:
                await context.close()
                await browser.close()

        return results


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

FIELD_NAMES = [f.name for f in fields(Business)]


def save_csv(businesses: list[Business], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELD_NAMES)
        writer.writeheader()
        for biz in businesses:
            writer.writerow(asdict(biz))
    print(f"[+] CSV  saved → {path}")


def save_excel(businesses: list[Business], path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Results"

    # Header style
    header_fill = PatternFill("solid", fgColor="1A73E8")
    header_font = Font(bold=True, color="FFFFFF")

    headers = [f.replace("_", " ").title() for f in FIELD_NAMES]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    # Data rows
    for row_idx, biz in enumerate(businesses, 2):
        for col_idx, field in enumerate(FIELD_NAMES, 1):
            ws.cell(row=row_idx, column=col_idx, value=getattr(biz, field))

    # Auto-fit column widths (approximate)
    col_widths = {f: len(f) + 4 for f in FIELD_NAMES}
    for biz in businesses:
        for f in FIELD_NAMES:
            col_widths[f] = max(col_widths[f], len(str(getattr(biz, f))) + 2)

    for col_idx, field in enumerate(FIELD_NAMES, 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = min(
            col_widths[field], 60
        )

    wb.save(path)
    print(f"[+] Excel saved → {path}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

async def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Scrape business listings from Google Maps."
    )
    parser.add_argument("category", help='Business type, e.g. "coffee shop"')
    parser.add_argument("city",     help='City name, e.g. "New York"')
    parser.add_argument(
        "--max",
        type=int,
        default=60,
        help="Maximum number of results to collect (default: 60)",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Run the browser in headed (visible) mode",
    )
    parser.add_argument(
        "--out",
        default="output",
        help="Output directory (default: ./output)",
    )
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    slug = sanitize_filename(f"{args.category}_{args.city}".lower().replace(" ", "_"))

    scraper = GoogleMapsScraper(headless=not args.headed, max_results=args.max)

    print(f"\n{'='*55}")
    print(f"  Category : {args.category}")
    print(f"  City     : {args.city}")
    print(f"  Max      : {args.max} results")
    print(f"  Mode     : {'headed' if args.headed else 'headless'}")
    print(f"{'='*55}\n")

    businesses = await scraper.run(args.category, args.city)

    if not businesses:
        print("\n[!] No results found.")
        return

    print(f"\n[*] Scraped {len(businesses)} businesses. Saving…")
    save_csv(businesses,   out_dir / f"{slug}.csv")
    save_excel(businesses, out_dir / f"{slug}.xlsx")
    print("\nDone!")


if __name__ == "__main__":
    asyncio.run(main())
