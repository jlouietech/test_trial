# Scraping Trial Test — Business Registry Scraper

A Playwright-based scraper for extracting business registry records from [scraping-trial-test.vercel.app](https://scraping-trial-test.vercel.app).

## Overview

The site is protected by **Google reCAPTCHA**, which means direct API calls (e.g., `GET /api/search`) return:

```json
{"error": "Missing reCAPTCHA token"}
```

This solution uses **Playwright (real browser)** and captures JSON responses from the site's own API calls after you manually complete the reCAPTCHA.

---

## Features

- Scrapes business search results including pagination
- Extracts all required fields (see [Output Fields](#output-fields))
- Saves results to **CSV** or **JSON** format
- Logs important events and errors to `logs/scrape.log`
- **Loop protection** to prevent infinite pagination loops
- Persistent Chrome profile support to reduce repeated captcha prompts
- Configurable timeouts, delays, and page limits

---

## Output Fields

| Field | Description |
|-------|-------------|
| `businessName` | Company/business name |
| `registrationId` | Registration ID / Entity Number |
| `status` | Current status (Active, Inactive, etc.) |
| `filingDate` | Date of filing |
| `agentName` | Registered agent name |
| `agentAddress` | Registered agent address |
| `agentEmail` | Registered agent email |
| `id` | Internal record ID |
| `jurisdiction` | State/jurisdiction |
| `city` | City |
| `address` | Business address |

---

## Requirements

- **Python 3.9+** (3.10–3.12 recommended)
- Internet connection
- Playwright browsers installed

> **Note:** Headless mode is NOT recommended with reCAPTCHA.

---

## Installation

### 1. Create a Virtual Environment

**Windows (PowerShell):**
```powershell
py -m venv venv
.\venv\Scripts\activate
```

**macOS/Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 2. Install Python Dependencies

```bash
pip install -r requirements.txt
```

### 3. Install Playwright Browser Binaries

```bash
python -m playwright install
```

---

## Usage

### Recommended Run (with persistent profile)

Using `--user-data-dir` saves a Chrome profile so cookies/session persist, reducing repeated captcha prompts.

**JSON output:**
```powershell
py scrape_playwright_api.py --q "Silver Tech" --out output.json --format json --manual-checkpoint --user-data-dir .\chrome_profile --timeout-ms 300000
```

**CSV output:**
```powershell
py scrape_playwright_api.py --q "Silver Tech" --out output.csv --format csv --manual-checkpoint --user-data-dir .\chrome_profile --timeout-ms 300000
```

### What to Do in the Browser Window

1. Solve the reCAPTCHA until you see the ✅ green check
2. Click **Search**
3. Wait for the script to finish scraping all pages
4. Output is written to your `--out` file

---

## CLI Options

| Option | Default | Description |
|--------|---------|-------------|
| `--q` | `Silver Tech` | Search query (must be 3+ characters) |
| `--out` | `output.json` | Output filename |
| `--format` | `json` | Output format: `json` or `csv` |
| `--headless` | `false` | Run headless (NOT recommended) |
| `--delay` | `0.5` | Delay between page loads (seconds) |
| `--max-pages` | `0` | Max pages to scrape (0 = unlimited) |
| `--timeout-ms` | `300000` | Timeout waiting for API response (5 min) |
| `--manual-checkpoint` | `false` | Shows terminal prompt while solving captcha |
| `--user-data-dir` | `None` | Persistent Chrome profile folder |
| `--debug-screenshot` | `false` | Save screenshots to `./debug/` on timeouts |

---

## How It Works

1. Script opens: `https://scraping-trial-test.vercel.app/search`
2. Script types your query into the search input
3. You manually complete **reCAPTCHA** and click **Search**
4. Script listens for the network response: `/api/search?q=<query>&page=1`
5. Script parses JSON results and collects records
6. If multiple pages exist, it clicks **Next** and captures subsequent pages
7. Results are deduplicated and written to the output file

### Loop Guard Protection

The scraper includes protection against infinite pagination loops:
- Creates a signature from returned record IDs per page
- If a page repeats the same IDs as a previous page, scraping stops
- Prevents the "loop hole" mentioned in the trial requirements

---

## Output Examples

### JSON (`output.json`)

```json
[
  {
    "businessName": "Silver Tech CORP",
    "registrationId": "SD0000001",
    "status": "Active",
    "filingDate": "1999-12-04",
    "agentName": "Sara Smith",
    "agentAddress": "1545 Maple Ave",
    "agentEmail": "sara.smith@example.com",
    "id": "93bf1e7d-...",
    "jurisdiction": "South Dakota",
    "city": "Rapid City",
    "address": "9684 Market St"
  }
]
```

### CSV (`output.csv`)

Contains a header row with all fields listed in [Output Fields](#output-fields).

---

## Logging

Logs are written to: `logs/scrape.log`

Logs are also printed to the console in real-time.

---

## reCAPTCHA Notes

> **Important:** This script does NOT bypass reCAPTCHA. You must complete it manually.

### If the "Verify" Button is Cut Off

In the Playwright Chrome window:
- Press `Ctrl + -` (zoom out) 2–3 times, **OR**
- Reduce Windows Display Scaling, **OR**
- Use keyboard navigation:
  - Press `Tab` repeatedly until "Verify" is focused
  - Press `Enter`

---

## Troubleshooting

### `No module named 'playwright'`

Dependencies not installed in your active venv:

```powershell
.\venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install
```

### `Timed out waiting for /api/search`

Common reasons:
- Search button was not clicked
- reCAPTCHA not completed successfully
- reCAPTCHA resources blocked by network/adblocker

**Solutions:**
- Run again with the same `--user-data-dir`
- Solve captcha fully, then click Search again
- Enable debug screenshots:
  ```powershell
  py scrape_playwright_api.py --q "Silver Tech" --out output.json --manual-checkpoint --user-data-dir .\chrome_profile --debug-screenshot
  ```
- Screenshots will be saved in `./debug/`

---

## Project Structure

```
.
├── scrape_playwright_api.py   # Main scraper script
├── README.md                  # This file
├── requirements.txt           # Python dependencies
├── .gitignore                 # Git ignore rules
├── logs/                      # Log files (created on run)
│   └── scrape.log
├── debug/                     # Debug screenshots (optional)
└── chrome_profile/            # Persistent browser profile (optional)
```

---

## Limitations

- reCAPTCHA must be solved manually (no bypass)
- Headless mode is not recommended and may trigger challenges
- Output depends on the website's search response for the given query

---

## License

This project is for trial/educational purposes.
