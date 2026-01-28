import argparse
import asyncio
import csv
import json
import logging
import os
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse, parse_qs

from playwright.async_api import async_playwright


BASE_URL = "https://scraping-trial-test.vercel.app"


def setup_logger(log_path: str) -> logging.Logger:
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    logger = logging.getLogger("scraper")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(fmt)

    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)

    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger


@dataclass
class ScrapeConfig:
    query: str
    headless: bool
    delay: float
    max_pages: int
    timeout_ms: int
    manual_checkpoint: bool
    user_data_dir: Optional[str]
    debug_screenshot: bool


def parse_search_params(url: str) -> Dict[str, str]:
    u = urlparse(url)
    qs = parse_qs(u.query)
    return {k: v[0] for k, v in qs.items() if v}


def normalize_record(item: Dict[str, Any]) -> Dict[str, Any]:
    agent = item.get("agent") or {}
    return {
        "businessName": item.get("businessName"),
        "registrationId": item.get("registrationId"),
        "status": item.get("status"),
        "filingDate": item.get("filingDate"),
        "agentName": agent.get("name"),
        "agentAddress": agent.get("address"),
        "agentEmail": agent.get("email"),
        "id": item.get("id"),
        "jurisdiction": item.get("jurisdiction"),
        "city": item.get("city"),
        "address": item.get("address"),
    }


def signature_from_results(results: List[Dict[str, Any]]) -> str:
    ids = [str(r.get("id", "")) for r in results if r.get("id")]
    ids.sort()
    return "|".join(ids)


async def detect_recaptcha(page) -> bool:
    candidates = [
        'iframe[src*="recaptcha"]',
        'iframe[src*="google.com/recaptcha"]',
        'iframe[src*="recaptcha.net"]',
        'iframe[title*="reCAPTCHA"]',
    ]
    for sel in candidates:
        try:
            if await page.locator(sel).count() > 0:
                return True
        except Exception:
            continue
    return False


async def wait_for_recaptcha_or_settle(page, wait_ms: int = 8000) -> bool:
    end = asyncio.get_running_loop().time() + (wait_ms / 1000)
    while asyncio.get_running_loop().time() < end:
        if await detect_recaptcha(page):
            return True
        await page.wait_for_timeout(250)
    return False


def start_api_waiter(page, query: str, page_num: int) -> Tuple[asyncio.Future, Any]:
    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()

    async def try_set(resp) -> None:
        try:
            data = await resp.json()
        except Exception:
            return
        if not fut.done():
            fut.set_result(data)

    def on_response(resp) -> None:
        try:
            url = resp.url
            if "/api/search" not in url:
                return
            params = parse_search_params(url)

            q_param = (params.get("q") or "").strip()
            p_param = params.get("page")

            want_norm = " ".join(query.split()).lower()
            got_norm = " ".join(q_param.split()).lower()

            if got_norm == want_norm and str(p_param) == str(page_num):
                asyncio.create_task(try_set(resp))
        except Exception:
            return

    page.on("response", on_response)
    return fut, on_response


async def fill_query(page, query: str) -> None:
    try:
        await page.get_by_placeholder("e.g., Silver Tech").fill(query)
        return
    except Exception:
        pass
    await page.locator("input[type='text'], input").first.fill(query)


async def click_next(page) -> bool:
    try:
        btn = page.get_by_role("button", name="Next")
        if await btn.count() > 0 and await btn.is_enabled():
            await btn.click()
            return True
    except Exception:
        pass

    try:
        btn2 = page.locator("text=Next").first
        if await btn2.count() > 0 and await btn2.is_enabled():
            await btn2.click()
            return True
    except Exception:
        pass

    return False


async def maybe_debug_screenshot(page, logger: logging.Logger, enabled: bool, name: str) -> None:
    if not enabled:
        return
    try:
        os.makedirs("debug", exist_ok=True)
        path = os.path.join("debug", name)
        await page.screenshot(path=path, full_page=True)
        logger.info(f"Saved debug screenshot: {os.path.abspath(path)}")
    except Exception as e:
        logger.warning(f"Could not take debug screenshot: {e}")


async def safe_prompt(text: str) -> None:
    await asyncio.to_thread(input, text)


async def scrape_query(cfg: ScrapeConfig, logger: logging.Logger) -> List[Dict[str, Any]]:
    if len(cfg.query.strip()) < 3:
        raise ValueError("Search term must be at least 3 characters.")

    search_url = f"{BASE_URL}/search"
    records: List[Dict[str, Any]] = []
    seen_unique: Set[str] = set()
    seen_sigs: Set[str] = set()

    async with async_playwright() as p:
        chromium = p.chromium

        ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        )

        # ✅ Force a large window (more reliable than --start-maximized on Windows)
        launch_args = [
            "--window-size=1400,1000",
            "--disable-dev-shm-usage",
        ]

        if cfg.user_data_dir:
            os.makedirs(cfg.user_data_dir, exist_ok=True)
            context = await chromium.launch_persistent_context(
                user_data_dir=cfg.user_data_dir,
                headless=cfg.headless,
                args=launch_args,
                viewport=None,   # IMPORTANT: don't force smaller viewport
                locale="en-US",
                user_agent=ua,
            )
            page = context.pages[0] if context.pages else await context.new_page()
            close_all = context.close
        else:
            browser = await chromium.launch(headless=cfg.headless, args=launch_args)
            context = await browser.new_context(
                viewport=None,
                locale="en-US",
                user_agent=ua,
            )
            page = await context.new_page()
            close_all = browser.close

        logger.info(f"Opening {search_url}")
        await page.goto(search_url, wait_until="domcontentloaded", timeout=cfg.timeout_ms)

        captcha_present = await wait_for_recaptcha_or_settle(page, wait_ms=8000)
        if captcha_present:
            logger.warning(
                "reCAPTCHA detected.\n"
                "If the Verify button is still cut off, use Ctrl + - (zoom out) 2-3 times.\n"
                "Then complete the challenge until you see a GREEN check."
            )
        else:
            logger.warning(
                "reCAPTCHA NOT detected after waiting.\n"
                "Could be already verified in profile OR captcha failed to load.\n"
                "Try clicking Search manually and watch for any error banner."
            )

        await fill_query(page, cfg.query)

        # Attach listener BEFORE you click Search manually
        fut1, handler1 = start_api_waiter(page, cfg.query, 1)

        logger.warning("Now CLICK the Search button manually in the browser window...")

        if cfg.manual_checkpoint and not cfg.headless:
            await safe_prompt(
                "If you see 'Please complete the reCAPTCHA', solve it then click Search again.\n"
                "Press ENTER here any time (script still waiting for /api/search)..."
            )

        try:
            payload = await asyncio.wait_for(fut1, timeout=cfg.timeout_ms / 1000)
        except asyncio.TimeoutError:
            logger.error("Timed out waiting for /api/search page=1.")
            await maybe_debug_screenshot(page, logger, cfg.debug_screenshot, "timeout_page1.png")
            return []
        finally:
            try:
                page.remove_listener("response", handler1)
            except Exception:
                pass

        total_pages = int(payload.get("totalPages") or 1)
        results = payload.get("results") or []

        sig = signature_from_results(results)
        if sig:
            seen_sigs.add(sig)

        added = 0
        for item in results:
            rec = normalize_record(item)
            key = rec.get("id") or rec.get("registrationId") or json.dumps(rec, sort_keys=True)
            if key in seen_unique:
                continue
            seen_unique.add(key)
            records.append(rec)
            added += 1

        logger.info(f"Page 1/{total_pages}: got {len(results)} results, added {added}, total {len(records)}")

        page_num = 2
        while page_num <= total_pages:
            if cfg.max_pages and page_num > cfg.max_pages:
                logger.info(f"Reached --max-pages cap ({cfg.max_pages}). Stopping.")
                break

            if cfg.delay and cfg.delay > 0:
                await asyncio.sleep(cfg.delay)

            futN, handlerN = start_api_waiter(page, cfg.query, page_num)

            clicked = await click_next(page)
            if not clicked:
                try:
                    page.remove_listener("response", handlerN)
                except Exception:
                    pass
                logger.warning("Next button not found/enabled. Stopping pagination.")
                break

            try:
                payload_n = await asyncio.wait_for(futN, timeout=cfg.timeout_ms / 1000)
            except asyncio.TimeoutError:
                logger.error(f"Timed out waiting for /api/search page={page_num}.")
                await maybe_debug_screenshot(page, logger, cfg.debug_screenshot, f"timeout_page{page_num}.png")
                break
            finally:
                try:
                    page.remove_listener("response", handlerN)
                except Exception:
                    pass

            results_n = payload_n.get("results") or []
            sig_n = signature_from_results(results_n)
            if sig_n and sig_n in seen_sigs:
                logger.warning(f"Loop detected (same IDs repeated) at page={page_num}. Stopping.")
                break
            if sig_n:
                seen_sigs.add(sig_n)

            added_n = 0
            for item in results_n:
                rec = normalize_record(item)
                key = rec.get("id") or rec.get("registrationId") or json.dumps(rec, sort_keys=True)
                if key in seen_unique:
                    continue
                seen_unique.add(key)
                records.append(rec)
                added_n += 1

            logger.info(f"Page {page_num}/{total_pages}: got {len(results_n)} results, added {added_n}, total {len(records)}")
            page_num += 1

        await context.close()
        await close_all()

    return records


def write_json(path: str, rows: List[Dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)


def write_csv(path: str, rows: List[Dict[str, Any]]) -> None:
    fieldnames = [
        "businessName",
        "registrationId",
        "status",
        "filingDate",
        "agentName",
        "agentAddress",
        "agentEmail",
        "id",
        "jurisdiction",
        "city",
        "address",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in fieldnames})


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Scrape scraping-trial-test.vercel.app (manual reCAPTCHA)")
    p.add_argument("--q", default="Silver Tech", help="Search query (3+ characters)")
    p.add_argument("--out", default="output.json", help="Output path")
    p.add_argument("--format", choices=["json", "csv"], default="json", help="Output format")
    p.add_argument("--headless", action="store_true", help="Run headless (NOT recommended)")
    p.add_argument("--delay", type=float, default=0.5, help="Delay between pages (seconds)")
    p.add_argument("--max-pages", type=int, default=0, help="Max pages to scrape (0 = no limit)")
    p.add_argument("--timeout-ms", type=int, default=300000, help="Timeout ms (default 5 minutes)")
    p.add_argument("--manual-checkpoint", action="store_true", help="Show prompt while you solve captcha")
    p.add_argument("--user-data-dir", default=None, help="Persistent Chrome profile folder")
    p.add_argument("--debug-screenshot", action="store_true", help="Save screenshots on timeouts to ./debug/")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    q = (args.q or "").strip()
    if len(q) < 3:
        print("ERROR: Search term must be at least 3 characters.")
        sys.exit(2)

    logger = setup_logger(os.path.join("logs", "scrape.log"))

    cfg = ScrapeConfig(
        query=q,
        headless=bool(args.headless),
        delay=float(args.delay),
        max_pages=int(args.max_pages),
        timeout_ms=int(args.timeout_ms),
        manual_checkpoint=bool(args.manual_checkpoint),
        user_data_dir=args.user_data_dir,
        debug_screenshot=bool(args.debug_screenshot),
    )

    try:
        rows = asyncio.run(scrape_query(cfg, logger))
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)

    if args.format == "json":
        write_json(args.out, rows)
    else:
        write_csv(args.out, rows)

    logger.info(f"Wrote {len(rows)} records to {os.path.abspath(args.out)}")
    logger.info(f"Done. Total unique records: {len(rows)}")


if __name__ == "__main__":
    main()
