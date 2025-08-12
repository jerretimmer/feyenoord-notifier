import os, base64, yaml, sys

auth_b64 = os.environ.get("AUTH_STATE_B64", "")
auth_path = "auth_feyenoord.json"
if auth_b64:
    try:
        with open(auth_path, "wb") as f:
            f.write(base64.b64decode(auth_b64))
    except Exception as e:
        print("Failed to decode AUTH_STATE_B64:", e, flush=True)

cfg = {
    "notifications": {
        "telegram_bot_token": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        "telegram_chat_id": os.environ.get("TELEGRAM_CHAT_ID", ""),
    },
    "targets": [{
        "name": "Feyenoord Tickets — UIT",
        "url": "https://tickets.feyenoord.nl/dashboard",
        "use_playwright": True,
        "playwright_storage_state": auth_path,
        "playwright_eval": '''
const clickUit = () => {
  const candidates = Array.from(document.querySelectorAll('a,button,[role="tab"],[data-tab]'));
  const uit = candidates.find(el => /(^|\\b)uit(\\b|$)/i.test((el.textContent || '').trim()));
  if (uit) uit.click();
};
clickUit();
await new Promise(r => setTimeout(r, 400));
let container = document.querySelector('[data-tab="uit"], [aria-controls*="uit"], [id*="uit"], [class*="uit"]');
if (!container) {
  const candidates = Array.from(document.querySelectorAll('a,button,[role="tab"],[data-tab]'));
  const uit = candidates.find(el => /(^|\\b)uit(\\b|$)/i.test((el.textContent || '').trim()));
  if (uit) {
    let n = uit;
    for (let i = 0; i < 8 && n; i++) {
      n = n.parentElement;
      if (n && /(section|main|div)/i.test(n.tagName)) container = n;
      if (container && (container.querySelector('article,li,.match,.event,.fixture') || (container.textContent||'').length > 200)) break;
    }
  }
}
(container || document.body).textContent || ''
        ''',
        "selector": "body",
        "unavailable_regex": "(?i)uitverkocht|geen tickets",
        "check_interval_seconds": int(os.environ.get("CHECK_INTERVAL", "5")),
        "request_timeout_seconds": 25,
        "headers": {"Referer": "https://tickets.feyenoord.nl/"},
    }]
}

with open("config.yaml", "w", encoding="utf-8") as f:
    yaml.dump(cfg, f, allow_unicode=True, sort_keys=False)

os.execvp(sys.executable, [sys.executable, "ticket_watch.py", "--config", "config.yaml"])
