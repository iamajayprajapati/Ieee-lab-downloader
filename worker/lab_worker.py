"""
IEEE Lab-to-Drive Paper Downloader — Lab PC Worker
worker/lab_worker.py

Runs continuously on the Institute Lab PC (campus IP).
Polls the Google Apps Script queue, downloads IEEE PDFs via
Playwright (non-headless fingerprint), saves locally, and
uploads the PDF bytes (base64) back to Apps Script → Google Drive.
"""

import os
import re
import sys
import time
import base64
import datetime
import requests
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

# ── Configuration ──────────────────────────────────────────────────────────────
APPS_SCRIPT_URL      = "YOUR_APPS_SCRIPT_WEB_APP_URL"
SECRET_PIN           = "YOUR_SECRET_PIN"
LOCAL_LAB_FOLDER     = os.path.expanduser("~/Downloads/IEEE_Lab_Papers")
POLL_INTERVAL_SEC    = 5
DOWNLOAD_COOLDOWN_SEC = 20

# ── Helpers ────────────────────────────────────────────────────────────────────

def log(msg: str) -> None:
    """Timestamped console log."""
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def sanitize_filename(title: str) -> str:
    """Remove characters not safe for filenames; collapse whitespace."""
    safe = re.sub(r'[\\/*?:"<>|]', "", title)
    safe = re.sub(r"\s+", " ", safe).strip()
    return safe[:180]  # cap length


def unique_filename(folder: str, base: str, arnumber: str) -> str:
    """Return a path that does not collide with existing files."""
    candidate = os.path.join(folder, base + ".pdf")
    if not os.path.exists(candidate):
        return candidate
    # Append arnumber to disambiguate
    candidate = os.path.join(folder, f"{base}_{arnumber}.pdf")
    return candidate


def extract_arnumber_from_url(url: str) -> str | None:
    """
    Extract IEEE arnumber from:
      - https://ieeexplore.ieee.org/document/<id>
      - https://ieeexplore.ieee.org/abstract/document/<id>
      - https://ieeexplore.ieee.org/...?arnumber=<id>
    Returns None if no match found.
    """
    # /document/<id>  or  /abstract/document/<id>
    m = re.search(r"/(?:abstract/)?document/(\d+)", url)
    if m:
        return m.group(1)
    # arnumber= query param
    m = re.search(r"[?&]arnumber=(\d+)", url)
    if m:
        return m.group(1)
    return None


def resolve_doi_to_arnumber(doi: str) -> str | None:
    """
    Resolve a 10.1109/... DOI (with or without https://doi.org/ prefix)
    to an IEEE arnumber by following HTTP redirects.
    """
    doi = doi.strip()
    # Strip URL prefix if already a full URL
    doi_bare = re.sub(r"^https?://doi\.org/", "", doi)
    if not doi_bare.startswith("10.1109/"):
        return None

    resolve_url = "https://doi.org/" + doi_bare
    try:
        resp = requests.head(resolve_url, allow_redirects=True, timeout=20)
        final_url = resp.url
        log(f"DOI resolved → {final_url}")
        return extract_arnumber_from_url(final_url)
    except Exception as exc:
        log(f"DOI resolution failed: {exc}")
        return None


def parse_input_to_arnumber(raw: str) -> str | None:
    """
    Accept any of:
      - Full IEEE Xplore URL
      - Bare/full DOI (10.1109/...)
    Returns the arnumber string or None.
    """
    raw = raw.strip()

    # Try as a URL first
    arnumber = extract_arnumber_from_url(raw)
    if arnumber:
        return arnumber

    # Try as DOI
    doi_pattern = r"(?:https?://doi\.org/)?10\.1109/\S+"
    if re.match(doi_pattern, raw, re.IGNORECASE):
        return resolve_doi_to_arnumber(raw)

    return None


# ── Apps Script API ────────────────────────────────────────────────────────────

def api_get(action: str) -> dict:
    params = {"pin": SECRET_PIN, "action": action}
    resp = requests.get(APPS_SCRIPT_URL, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


def api_post(payload: dict) -> dict:
    payload["pin"] = SECRET_PIN
    resp = requests.post(
        APPS_SCRIPT_URL,
        data=__import__("json").dumps(payload),
        headers={"Content-Type": "text/plain;charset=utf-8"},
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_next_job() -> dict | None:
    result = api_get("next")
    if result.get("ok") and result.get("item"):
        return result["item"]
    return None


def report_upload(job_id: str, filename: str, title: str, pdf_bytes: bytes) -> None:
    b64 = base64.b64encode(pdf_bytes).decode("ascii")
    api_post({
        "action": "upload",
        "data": {
            "jobId":    job_id,
            "filename": filename,
            "title":    title,
            "base64":   b64,
        },
    })


def report_fail(job_id: str, error: str) -> None:
    api_post({
        "action": "fail",
        "data": {
            "jobId": job_id,
            "error": error,
        },
    })


# ── Playwright PDF Download ────────────────────────────────────────────────────

def download_pdf_via_playwright(arnumber: str) -> tuple[bytes, str]:
    """
    Open Chromium (non-headless, minimised) to avoid IEEE bot detection.
    Returns (pdf_bytes, paper_title).
    Raises RuntimeError if download fails.
    """
    captured_pdf: list[bytes] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            args=["--start-minimized"],
        )
        context = browser.new_context()
        page    = context.new_page()

        # ── 1. Load document page to grab title ───────────────────────────────
        doc_url = f"https://ieeexplore.ieee.org/document/{arnumber}"
        log(f"  → Navigating to {doc_url}")
        try:
            page.goto(doc_url, wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(3_000)   # let JS settle
        except PWTimeout:
            log("  ⚠ Timeout on document page — continuing anyway")

        # Extract title
        title = ""
        try:
            meta_el = page.query_selector('meta[name="citation_title"]')
            if meta_el:
                title = (meta_el.get_attribute("content") or "").strip()
        except Exception:
            pass
        if not title:
            title = page.title().strip()
        if not title:
            title = f"IEEE_{arnumber}"
        log(f"  → Title: {title}")

        # ── 2. Intercept PDF from stamp page ──────────────────────────────────
        stamp_url = f"https://ieeexplore.ieee.org/stamp/stamp.jsp?tp=&arnumber={arnumber}"
        log(f"  → Navigating to stamp page: {stamp_url}")

        def on_response(response):
            ct = response.headers.get("content-type", "")
            if "application/pdf" in ct and response.status == 200:
                try:
                    body = response.body()
                    captured_pdf.append(body)
                    log(f"  ✓ Intercepted PDF response ({len(body)} bytes)")
                except Exception as exc:
                    log(f"  ⚠ Could not read response body: {exc}")

        page.on("response", on_response)

        try:
            page.goto(stamp_url, wait_until="networkidle", timeout=90_000)
        except PWTimeout:
            log("  ⚠ Timeout waiting for networkidle on stamp page — checking captures")

        # Give the browser up to 15 s to finish streaming
        deadline = time.time() + 15
        while not captured_pdf and time.time() < deadline:
            page.wait_for_timeout(1_000)

        browser.close()

    if not captured_pdf:
        raise RuntimeError(
            f"No application/pdf response intercepted for arnumber={arnumber}. "
            "The paper may require manual login or is behind a paywall on this network."
        )

    pdf_bytes = captured_pdf[0]

    # ── Validate magic bytes ──────────────────────────────────────────────────
    if pdf_bytes[:4] != b"%PDF":
        raise RuntimeError(
            f"Captured response does not start with %PDF magic bytes "
            f"(got {pdf_bytes[:8]!r}). "
            "Likely received an HTML login/paywall page instead of a real PDF."
        )

    return pdf_bytes, title


# ── Main Worker Loop ───────────────────────────────────────────────────────────

def process_job(job: dict) -> None:
    job_id = job["id"]
    raw    = job["url"]
    log(f"Processing job {job_id}: {raw}")

    try:
        arnumber = parse_input_to_arnumber(raw)
        if not arnumber:
            raise ValueError(f"Could not extract IEEE arnumber from: {raw!r}")

        log(f"  → arnumber={arnumber}")

        pdf_bytes, title = download_pdf_via_playwright(arnumber)

        # Ensure local folder exists
        os.makedirs(LOCAL_LAB_FOLDER, exist_ok=True)

        base_name = sanitize_filename(title)
        local_path = unique_filename(LOCAL_LAB_FOLDER, base_name, arnumber)
        pdf_filename = os.path.basename(local_path)

        # Save locally
        with open(local_path, "wb") as fh:
            fh.write(pdf_bytes)
        log(f"  ✓ Saved locally: {local_path}")

        # Upload to Drive
        log(f"  → Uploading to Google Drive…")
        report_upload(job_id, pdf_filename, title, pdf_bytes)
        log(f"  ✓ Uploaded successfully.")

        log(f"  Sleeping {DOWNLOAD_COOLDOWN_SEC}s (rate-limit cooldown)…")
        time.sleep(DOWNLOAD_COOLDOWN_SEC)

    except Exception as exc:
        err_msg = str(exc)
        log(f"  ✗ Job {job_id} failed: {err_msg}")
        try:
            report_fail(job_id, err_msg)
        except Exception as report_exc:
            log(f"  ✗ Could not report failure: {report_exc}")


def main() -> None:
    log("=" * 60)
    log("IEEE Lab-to-Drive Worker — starting up")
    log(f"Local folder : {LOCAL_LAB_FOLDER}")
    log(f"Poll interval: {POLL_INTERVAL_SEC}s")
    log("=" * 60)

    os.makedirs(LOCAL_LAB_FOLDER, exist_ok=True)

    while True:
        try:
            job = fetch_next_job()
            if job:
                process_job(job)
            else:
                log(f"No pending jobs. Sleeping {POLL_INTERVAL_SEC}s…")
                time.sleep(POLL_INTERVAL_SEC)
        except KeyboardInterrupt:
            log("Interrupted by user — exiting.")
            sys.exit(0)
        except Exception as exc:
            log(f"Unexpected top-level error: {exc} — retrying in {POLL_INTERVAL_SEC}s")
            time.sleep(POLL_INTERVAL_SEC)


if __name__ == "__main__":
    main()
