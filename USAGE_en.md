# AI News Tracker Usage Guide (English)

Version: v1.0.15+

## 1. Overview

AI News Tracker monitors content using your platform + author/group list, filters low-value noise, summarizes key insights, and syncs results to Obsidian.

## 2. Install & Start

1. Install the Windows package, or run from source.
2. Source setup example:

```powershell
cd "<your-project-dir>"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py init
python web_app.py
```

3. Open: `http://127.0.0.1:5050`

## 3. First-time Configuration (Required)

Fill in the Settings page:

1. `Vault Path`: your Obsidian vault root
2. `Daily Folder`: e.g. `AI-News/Daily`
3. `Database File`: e.g. `AI-News/AI-News-DB.md`

The app will auto-create missing folders/files after save.

## 4. Managing Platform/Author Lists

Supported methods:

1. Manual add/edit/remove
2. Batch import (JSON / YAML / line-based text)

Line-based import example:

```text
zhihu,Author A,https://www.zhihu.com/people/<your-member-token>
github,openai,https://github.com/openai
wechat_group,Sample Discussion Group,
```

## 5. Scan and Summaries

After clicking "Start Scan":

1. Progress bar is shown
2. Step status is shown (Fetch -> Filter -> Summarize -> Index -> Sync)
3. Scan summary is generated (new count, key points, filtered stats)

You can pause/cancel the current task and restart with new options.

## 6. Obsidian Sync

Recommended structure:

```text
<your-vault>/AI-News/
  ├─ Daily/
  ├─ Summaries/
  └─ AI-News-DB.md
```

Generated Markdown files are synced directly for Obsidian indexing.

## 7. WeChat Group Summaries (WxAuto)

### 7.1 Directory Import Mode (Stable)

For exported chat files (txt/md/json):

1. Select import directory
2. Pick group files
3. Set time range
4. Run summary and sync

### 7.2 Realtime Mode (Online)

For live tracking:

1. Keep Windows WeChat logged in
2. Refresh sessions on WxAuto page
3. Read messages or start listener
4. Summarize and write to Obsidian

## 8. Content Quality Filtering

The system prioritizes removing:

1. Small talk, greetings, emoji-only messages
2. Ads/spam/promotional noise
3. Repetitive low-information content

The system prioritizes keeping:

1. Messages with clear insights/conclusions/methods
2. Information useful for AI/product/engineering decisions

## 9. FAQ

1. Config save failed: `unable to open database file`
- Ensure the path exists and is writable
- Try a simple local folder first (e.g. `D:/AI-News-Data`)

2. No updates in Obsidian after scan
- Verify Vault path and target folders
- Ensure Obsidian is not excluding that folder

3. WxAuto cannot find group sessions
- Confirm desktop WeChat is logged in
- Open the target group in WeChat first, then refresh sessions

## 10. Compliance & Disclaimer

Please comply with:

1. Local laws and regulations
2. Platform terms of service
3. Your organization’s data/privacy policies
