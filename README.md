# IEEE Lab-to-Drive Paper Downloader

Access IEEE Xplore papers from home by triggering your Institute Lab PC (which has campus IP access) through a GitHub Pages static website and a Google Drive bridge.

```
┌──────────────────────┐    HTTPS POST     ┌──────────────────────┐
│  GitHub Pages        │ ─────────────────▶│  Google Apps Script  │
│  frontend/index.html │                   │  backend/Code.gs     │
│                      │◀─────────────────│  (queue.json)        │
└──────────────────────┘    JSON response  └──────────┬───────────┘
                                                       │ poll GET ?action=next
                                                       ▼
                                           ┌──────────────────────┐
                                           │  Lab PC Worker       │
                                           │  worker/lab_worker.py│
                                           │  (campus IP)         │
                                           └──────────┬───────────┘
                                                       │ POST action=upload
                                                       ▼
                                           ┌──────────────────────┐
                                           │  Google Drive Folder │
                                           │  (PDF appears on     │
                                           │   right panel)       │
                                           └──────────────────────┘
```

---

## Repository Structure

```
ieee-lab-downloader/
├── backend/
│   └── Code.gs              ← Google Apps Script (cloud bridge)
├── frontend/
│   └── index.html           ← GitHub Pages static site
├── worker/
│   ├── lab_worker.py        ← Python worker (runs on Lab PC)
│   ├── requirements.txt     ← Python dependencies
│   ├── start_worker.bat     ← Windows auto-restart launcher
│   └── ieee-worker.service  ← Linux systemd unit file
└── README.md
```

---

## Step 1 — Set Up Google Drive Folder

1. Open [Google Drive](https://drive.google.com) and create a new folder, e.g. **IEEE Papers**.
2. Right-click the folder → **Get link** → set to **Anyone with the link can view**.
3. Copy the folder ID from the URL:
   ```
   https://drive.google.com/drive/folders/<FOLDER_ID>
   ```
4. Keep this `FOLDER_ID` handy.

---

## Step 2 — Deploy the Google Apps Script Backend

1. Go to [script.google.com](https://script.google.com) and click **New project**.
2. Delete any placeholder code and paste the entire contents of `backend/Code.gs`.
3. At the top of `Code.gs`, fill in your values:
   ```javascript
   var FOLDER_ID  = "YOUR_GOOGLE_DRIVE_FOLDER_ID";   // from Step 1
   var SECRET_PIN = "YOUR_SECRET_PIN";               // any strong string you choose
   ```
4. Click **Deploy** → **New deployment**:
   - **Type**: Web App
   - **Execute as**: Me (your Google account)
   - **Who has access**: Anyone
5. Click **Deploy** and authorise the requested permissions when prompted.
6. Copy the **Web App URL** — it looks like:
   ```
   https://script.google.com/macros/s/AKfyc.../exec
   ```
7. Keep this URL and your chosen `SECRET_PIN` for Steps 3 and 4.

> **Re-deployment rule**: Every time you edit `Code.gs` you must create a **new deployment** (not "manage deployments → edit"). Otherwise the live URL still runs the old code.

---

## Step 3 — Publish the Frontend on GitHub Pages

1. Create a new **public** GitHub repository, e.g. `ieee-lab-downloader`.
2. Push `frontend/index.html` to the **root** (or a `docs/` folder) of the `main` branch.
3. In the repository **Settings → Pages**:
   - Source: `main` branch, folder `/` (or `/docs`)
   - Click **Save**.
4. GitHub will give you a URL like `https://<your-username>.github.io/ieee-lab-downloader/`.
5. Open that URL in your browser. The page will load but show **Not Configured** until you fill in the header.
6. In the top header:
   - **Apps Script Web App URL** — paste the URL from Step 2.
   - **Secret PIN** — your chosen PIN.
   - Click **Save & Connect**. The pill should turn **Connected** (green).

> Settings are saved in `localStorage` — they persist across page reloads in the same browser.

---

## Step 4 — Set Up the Lab PC Python Worker

### 4a. Prerequisites (Lab PC)

| Tool | Install command |
|------|-----------------|
| Python 3.10+ | [python.org](https://www.python.org/downloads/) |
| pip | bundled with Python |
| Git (optional) | [git-scm.com](https://git-scm.com) |

### 4b. Clone / Copy Files

```bat
git clone https://github.com/<your-username>/ieee-lab-downloader.git
cd ieee-lab-downloader\worker
```

Or simply copy the `worker/` folder to the Lab PC.

### 4c. Create a Virtual Environment and Install Dependencies

```bat
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

### 4d. Install Playwright Chromium

```bat
playwright install chromium
```

This downloads a standalone Chromium binary (~150 MB) managed by Playwright.

### 4e. Configure the Worker

Open `lab_worker.py` and set these two lines near the top:

```python
APPS_SCRIPT_URL = "https://script.google.com/macros/s/YOUR_DEPLOYMENT_ID/exec"
SECRET_PIN      = "YOUR_SECRET_PIN"
```

### 4f. Test-Run the Worker

```bat
venv\Scripts\activate
python lab_worker.py
```

You should see timestamped log output like:

```
[2026-01-01 12:00:00] ============================================================
[2026-01-01 12:00:00] IEEE Lab-to-Drive Worker — starting up
[2026-01-01 12:00:00] Local folder : C:\Users\<you>\Downloads\IEEE_Lab_Papers
[2026-01-01 12:00:00] Poll interval: 5s
[2026-01-01 12:00:00] ============================================================
[2026-01-01 12:00:00] No pending jobs. Sleeping 5s…
```

Now go to the GitHub Pages site, paste an IEEE URL, click **Send to Lab PC**, and watch the worker pick it up.

---

## Step 5 — Auto-Start the Worker

### Windows — Task Scheduler

1. Press **Win + R** → type `taskschd.msc` → Enter.
2. Click **Create Basic Task…**:
   - **Name**: IEEE Lab Worker
   - **Trigger**: When I log on
   - **Action**: Start a program
   - **Program/script**: `C:\path\to\worker\start_worker.bat`
3. Click **Finish**.

The batch script automatically restarts the worker on any crash. A minimised Chromium window will appear briefly for each download.

### Linux — systemd

1. Edit `ieee-worker.service`: set `User=` and both paths to match your actual username and clone directory.
2. If the lab PC has no physical display (headless server), install `xvfb` and uncomment the `xvfb-run` `ExecStart` line.
3. Install and start the service:

```bash
sudo cp worker/ieee-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable ieee-worker.service
sudo systemctl start  ieee-worker.service
```

4. Check status and logs:

```bash
sudo systemctl status ieee-worker.service
journalctl -u ieee-worker.service -f
```

---

## Verification Checklist

- [ ] `Code.gs` deployed as Web App — URL copied.
- [ ] `index.html` on GitHub Pages — **Connected** pill is green.
- [ ] `lab_worker.py` running on Lab PC — log shows "No pending jobs".
- [ ] Submit a test IEEE URL from the website.
- [ ] Worker logs show the PDF being intercepted and uploaded.
- [ ] PDF appears on the right panel of the website within ~30 seconds.
- [ ] Drive folder contains the PDF — View and Download links work.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Status pill stays **Auth Error** | Wrong PIN | Check `SECRET_PIN` matches in `Code.gs` and the website header |
| Worker prints "No application/pdf response intercepted" | Paper not licensed on campus / wrong arnumber | Verify the paper is accessible in a normal browser on the Lab PC |
| Captured bytes fail `%PDF` check | IEEE served a login page | Check campus VPN / IP authentication; ensure you are logged into IEEE Xplore in a real browser first |
| Drive upload times out | Very large PDF or slow connection | Increase `timeout=60` in `api_post()` |
| Apps Script quota exceeded | Too many calls | Google allows 20 000 URL-fetch calls/day; reduce polling or batch requests |
| "Stale downloading" jobs accumulate | Worker crashed mid-job | The `action=list` endpoint auto-resets stale jobs after 5 minutes |

---

## Security Notes

- The `SECRET_PIN` prevents random people from enqueueing downloads or reading your Drive file list. Choose a strong, random string (16+ characters).
- The Apps Script Web App is set to **Anyone** (no Google login required) so the GitHub Pages frontend can call it without OAuth — the PIN is the sole auth mechanism.
- Downloaded PDFs are stored both locally on the Lab PC and in your personal Google Drive; they are not shared publicly.

---

## License

MIT — use freely for personal academic research.
