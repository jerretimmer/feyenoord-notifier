
#!/usr/bin/env python3
"""
ticket_watch.py — A small, legal ticket availability notifier.

Adds support for Playwright storage_state (cookies/localStorage) to access pages behind login.
"""

import argparse
import json
import logging
import os
import re
import smtplib
import ssl
import sys
import time
from dataclasses import dataclass
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional, Dict, Any

import requests
from bs4 import BeautifulSoup

try:
    from playwright.sync_api import sync_playwright
    HAVE_PLAYWRIGHT = True
except Exception:
    HAVE_PLAYWRIGHT = False

try:
    from selectolax.parser import HTMLParser
    HAVE_SELECTOLAX = True
except Exception:
    HAVE_SELECTOLAX = False


@dataclass
class NotifierConfig:
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    email_from: Optional[str] = None
    email_to: Optional[str] = None
    smtp_server: Optional[str] = None
    smtp_port: Optional[int] = 587
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    email_use_tls: bool = True


@dataclass
class WatchTarget:
    name: str
    url: str
    selector: str
    unavailable_regex: Optional[str] = None
    use_playwright: bool = False
    playwright_storage_state: Optional[str] = None
    check_interval_seconds: int = 60
    request_timeout_seconds: int = 20
    headers: Optional[Dict[str, str]] = None


class Notifier:
    def __init__(self, cfg: NotifierConfig):
        self.cfg = cfg
        self.session = requests.Session()

    def _send_telegram(self, text: str):
        if not (self.cfg.telegram_bot_token and self.cfg.telegram_chat_id):
            return
        api_url = f"https://api.telegram.org/bot{self.cfg.telegram_bot_token}/sendMessage"
        try:
            resp = self.session.post(api_url, data={
                "chat_id": self.cfg.telegram_chat_id,
                "text": text,
                "disable_web_page_preview": True,
                "parse_mode": "HTML"
            }, timeout=15)
            resp.raise_for_status()
        except Exception as e:
            logging.error(f"Telegram notify failed: {e}")

    def _send_email(self, subject: str, html_body: str, text_body: str):
        if not (self.cfg.email_from and self.cfg.email_to and self.cfg.smtp_server):
            return
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self.cfg.email_from
        msg["To"] = self.cfg.email_to

        part1 = MIMEText(text_body, "plain")
        part2 = MIMEText(html_body, "html")
        msg.attach(part1)
        msg.attach(part2)

        try:
            if self.cfg.email_use_tls:
                context = ssl.create_default_context()
                server = smtplib.SMTP(self.cfg.smtp_server, self.cfg.smtp_port)
                server.starttls(context=context)
            else:
                server = smtplib.SMTP_SSL(self.cfg.smtp_server, self.cfg.smtp_port)
            if self.cfg.smtp_user and self.cfg.smtp_password:
                server.login(self.cfg.smtp_user, self.cfg.smtp_password)
            server.sendmail(self.cfg.email_from, [self.cfg.email_to], msg.as_string())
            server.quit()
        except Exception as e:
            logging.error(f"Email notify failed: {e}")

    def notify_available(self, target: WatchTarget):
        title = f"Tickets beschikbaar: {target.name}"
        url = target.url
        text = f"🎟️ Tickets lijken beschikbaar voor: {target.name}\n{url}"
        html = f"<p>🎟️ Tickets lijken beschikbaar voor: <b>{target.name}</b></p><p><a href='{url}'>{url}</a></p>"
        self._send_telegram(text)
        self._send_email(title, html, text)

    def notify_error(self, target: WatchTarget, err: str):
        title = f"Fout bij checken: {target.name}"
        url = target.url
        text = f"⚠️ Fout bij checken van {target.name}:\n{err}\n{url}"
        html = f"<p>⚠️ Fout bij checken van <b>{target.name}</b>:</p><pre>{err}</pre><p><a href='{url}'>{url}</a></p>"
        self._send_telegram(text)
        self._send_email(title, html, text)


def parse_html(content: str, selector: str) -> str:
    if HAVE_SELECTOLAX:
        tree = HTMLParser(content)
        nodes = tree.css(selector)
        return " ".join([n.text(separator=" ", strip=True) for n in nodes if n])
    soup = BeautifulSoup(content, "html.parser")
    texts = [el.get_text(" ", strip=True) for el in soup.select(selector)]
    return " ".join([t for t in texts if t])


def fetch_with_requests(url: str, timeout: int = 20, headers: Optional[Dict[str, str]] = None) -> str:
    hdrs = {
        "User-Agent": "TicketWatch/1.1 (+https://example.local)",
        "Accept-Language": "nl-NL,nl;q=0.9,en;q=0.8",
    }
    if headers:
        hdrs.update(headers)
    resp = requests.get(url, timeout=timeout, headers=hdrs)
    resp.raise_for_status()
    return resp.text


def fetch_with_playwright(url: str, timeout_ms: int = 20000, headers: Optional[Dict[str, str]] = None, storage_state: Optional[str] = None, eval_js: Optional[str] = None) -> str:
    if not HAVE_PLAYWRIGHT:
        raise RuntimeError("Playwright niet geïnstalleerd. Verwijder use_playwright of installeer playwright.")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        kwargs = {}
        if headers:
            kwargs["extra_http_headers"] = headers
        if storage_state and os.path.exists(storage_state):
            kwargs["storage_state"] = storage_state
        context = browser.new_context(**kwargs)
        page = context.new_page()
        page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except Exception:
            pass

        if eval_js:
            text = page.evaluate(f"""async () => {{
                {eval_js}
            }}""")
            context.close()
            browser.close()
            return text or ""

        html = page.content()
        context.close()
        browser.close()
        return html


def load_json(path: str, default: Any):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path: str, data: Any):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def hashlib_sha1(s: str) -> str:
    import hashlib
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def compute_key(target: WatchTarget) -> str:
    base = f"{target.name}|{target.url}|{target.selector}|{target.unavailable_regex}|{target.use_playwright}|{target.playwright_storage_state}"
    return hashlib_sha1(base)


def check_target(target: WatchTarget) -> bool:
    if target.use_playwright:
        html_or_text = fetch_with_playwright(
            target.url,
            timeout_ms=target.request_timeout_seconds * 1000,
            headers=target.headers,
            storage_state=target.playwright_storage_state,
            eval_js=getattr(target, "playwright_eval", None)
        )
        if getattr(target, "playwright_eval", None):
            text = (html_or_text or "").strip()
            logging.info("[DEBUG UIT] " + text[:200].replace("\n", " "))
        else:
            text = parse_html(html_or_text, target.selector)
    else:
        html = fetch_with_requests(target.url, timeout=target.request_timeout_seconds, headers=target.headers)
        text = parse_html(html, target.selector)


def main():
    parser = argparse.ArgumentParser(description="Ticket availability notifier (legal).")
    parser.add_argument("--config", required=True, help="Path to YAML config.")
    parser.add_argument("--state", default="watch_state.json", help="Path to JSON state file.")
    parser.add_argument("--once", action="store_true", help="Run one pass and exit.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

    import yaml
    with open(args.config, "r", encoding="utf-8") as f:
        cfg_yaml = yaml.safe_load(f)

    notifier_cfg = NotifierConfig(
        telegram_bot_token=cfg_yaml.get("notifications", {}).get("telegram_bot_token"),
        telegram_chat_id=cfg_yaml.get("notifications", {}).get("telegram_chat_id"),
        email_from=cfg_yaml.get("notifications", {}).get("email_from"),
        email_to=cfg_yaml.get("notifications", {}).get("email_to"),
        smtp_server=cfg_yaml.get("notifications", {}).get("smtp_server"),
        smtp_port=cfg_yaml.get("notifications", {}).get("smtp_port", 587),
        smtp_user=cfg_yaml.get("notifications", {}).get("smtp_user"),
        smtp_password=cfg_yaml.get("notifications", {}).get("smtp_password"),
        email_use_tls=cfg_yaml.get("notifications", {}).get("email_use_tls", True),
    )
    notifier = Notifier(notifier_cfg)

    targets_yaml = cfg_yaml.get("targets", [])
    targets = []
    for t in targets_yaml:
        targets.append(
            WatchTarget(
                name=t["name"],
                url=t["url"],
                selector=t["selector"],
                unavailable_regex=t.get("unavailable_regex"),
                use_playwright=bool(t.get("use_playwright", False)),
                playwright_storage_state=t.get("playwright_storage_state"),
                check_interval_seconds=int(t.get("check_interval_seconds", 60)),
                request_timeout_seconds=int(t.get("request_timeout_seconds", 20)),
                headers=t.get("headers") or None,
            )
        )

    if not targets:
        logging.error("Geen targets in config. Voeg items toe onder 'targets'.")
        sys.exit(2)

    state_path = args.state
    state = load_json(state_path, default={})
    last_notified: Dict[str, float] = state.get("last_notified", {})
    last_status: Dict[str, str] = state.get("last_status", {})

    time.sleep(int(os.environ.get("TW_STARTUP_JITTER", "0")) % 7)

    while True:
        for target in targets:
            key = compute_key(target)
            now = time.time()
            try:
                is_available = check_target(target)
                status = "available" if is_available else "unavailable"
                logging.info(f"[{target.name}] status: {status}")
                if status == "available":
                    prev = last_status.get(key)
                    if prev != "available":
                        notifier.notify_available(target)
                        last_notified[key] = now
                last_status[key] = status
            except Exception as e:
                logging.error(f"Check failed for {target.name}: {e}")
                last_status[key] = "error"
                prev_time = last_notified.get(key, 0)
                if now - prev_time > 6 * 3600:
                    notifier.notify_error(target, str(e))
                    last_notified[key] = now

            time.sleep(max(1, int(target.check_interval_seconds)))

        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({"last_notified": last_notified, "last_status": last_status}, f, ensure_ascii=False, indent=2)

        if args.once:
            break

        time.sleep(1)


if __name__ == "__main__":
    main()
