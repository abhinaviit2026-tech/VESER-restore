"""Local directory refreshed from the user's linked web sessions."""

import re
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

DB = Path(__file__).resolve().parents[2] / "data" / "mobile-contacts.sqlite"


@contextmanager
def _connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS directory (platform TEXT, name TEXT, PRIMARY KEY(platform,name))")
        db.execute("CREATE TABLE IF NOT EXISTS contact_aliases (platform TEXT, alias TEXT, label TEXT, contact TEXT, PRIMARY KEY(platform,alias))")
        yield db


def save(platform, names):
    with _connect() as db:
        db.executemany("INSERT OR IGNORE INTO directory VALUES (?, ?)",
                       ((platform, name.strip()) for name in names if name.strip()))


def resolve(platform, contact):
    wanted = contact.strip().lstrip("@")
    with _connect() as db:
        rows = db.execute("SELECT name FROM directory WHERE platform=? AND name=? COLLATE NOCASE",
                          (platform, wanted)).fetchall()
        if len(rows) == 1:
            return rows[0][0]
        key = " ".join(wanted.split()).casefold()
        alias = db.execute("SELECT contact FROM contact_aliases WHERE platform=? AND alias=?",
                           (platform, key)).fetchone()
        return alias[0] if alias else wanted


def contact_directory(platform):
    with _connect() as db:
        contacts = [row[0] for row in db.execute("SELECT name FROM directory WHERE platform=? ORDER BY name COLLATE NOCASE", (platform,))]
        rows = db.execute("SELECT label,contact FROM contact_aliases WHERE platform=? ORDER BY label COLLATE NOCASE", (platform,))
        return contacts, [{"nickname": label, "contact": contact} for label, contact in rows]


def save_nickname(platform, contact, nickname):
    label = " ".join(str(nickname or "").split())
    if not label or len(label) > 80:
        raise ValueError("Enter a nickname of 1–80 characters")
    key = label.casefold()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT name FROM directory WHERE platform=? AND name=? COLLATE NOCASE",
                          (platform, contact.strip())).fetchall()
        if len(rows) != 1:
            raise ValueError("Select one exact saved contact")
        exact = rows[0][0]
        occupied = db.execute("SELECT contact FROM contact_aliases WHERE platform=? AND alias=?",
                              (platform, key)).fetchone()
        namesake = db.execute("SELECT name FROM directory WHERE platform=? AND name=? COLLATE NOCASE",
                              (platform, label)).fetchone()
        if any(row and row[0] != exact for row in (occupied, namesake)):
            raise ValueError("That nickname is already used by another contact")
        db.execute("INSERT OR IGNORE INTO contact_aliases VALUES (?,?,?,?)",
                   (platform, key, label, exact))
    return contact_directory(platform)


def save_whatsapp_chat(agent, contact):
    contact = str(contact or "").strip()
    if not 1 <= len(contact) <= 100:
        raise ValueError("Enter the exact WhatsApp chat name")
    saved, _ = contact_directory("whatsapp")
    match = next((name for name in saved if name.casefold() == contact.casefold()), None)
    if match:
        return match
    with agent._driver_lock:
        if not agent.is_ready() and not agent.init(True):
            raise RuntimeError("WhatsApp Web needs to be linked before saving a chat")
        if not agent.open_chat(contact):
            raise ValueError("No exact WhatsApp chat matched that name")
        exact = agent._header_name_fast() or contact
        if exact.casefold() != contact.casefold():
            raise ValueError("The opened chat did not match the requested name")
        save("whatsapp", [exact])
        return exact


def send_once(platform, agent, contact, message, *, still_authorized=lambda: True):
    from selenium.common.exceptions import TimeoutException
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import WebDriverWait

    def visible_box(driver):
        selector = ('[data-testid="conversation-compose-box-input"], footer [contenteditable="true"]'
                    if platform == "whatsapp" else
                    '[contenteditable="true"][role="textbox"], textarea[placeholder="Message..."]')
        return next((box for box in driver.find_elements(By.CSS_SELECTOR, selector)
                     if box.is_displayed() and box.is_enabled()), None)

    def matching_messages(driver):
        return driver.execute_script(r"""
            const roots = document.querySelectorAll(arguments[0]);
            return Array.from(roots).filter(root => !arguments[2]
                || root.matches('.message-out') || root.querySelector('[aria-label="You:"], [aria-label^="You  "]'))
                .reduce((n, root) => n +
                (root.innerText || '').split('\n').filter(line => line.trim() === arguments[1]).length, 0);
        """, "#main [data-id]" if platform == "whatsapp" else "main, [role='main']", message,
           platform == "whatsapp")

    with agent._driver_lock:
        if not agent.open_chat(contact):
            if platform == "instagram" and "/accounts/suspended" in agent.driver.current_url:
                raise RuntimeError("Instagram redirected this saved account to Accounts Suspended. Nothing sent.")
            raise RuntimeError(f"Could not verify the exact {platform} chat for {contact}. Nothing sent.")
        driver = agent.driver
        box = WebDriverWait(driver, 8).until(visible_box)
        value = lambda element: (element.get_attribute("value") or element.get_attribute("innerText") or "").strip()
        if value(box):
            raise RuntimeError("The chat has an existing draft. Nothing sent.")
        before = matching_messages(driver)
        time.sleep(3)
        if not still_authorized() or value(box):
            return False
        box.click()
        driver.execute_cdp_cmd("Input.insertText", {"text": message})
        if value(box) != message:
            raise RuntimeError("The composer text did not match the requested message. Nothing sent.")
        if not still_authorized():
            box.send_keys(Keys.CONTROL + "a", Keys.BACKSPACE)
            return False
        box.send_keys(Keys.ENTER)
        try:
            WebDriverWait(driver, 8).until(lambda d: (
                (composer := visible_box(d)) and not value(composer) and matching_messages(d) > before
            ))
            return True
        except TimeoutException:
            return None


def refresh(platform, agent):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    if not agent.is_ready() and not agent.init(True):
        raise RuntimeError(f"{platform.title()} web cache needs login")
    with agent._driver_lock:
        driver = agent.driver
        if platform == "instagram":
            driver.get("https://www.instagram.com/")
            if "/accounts/suspended" in driver.current_url:
                raise RuntimeError("Instagram redirected this saved account to Accounts Suspended.")
            profile = WebDriverWait(driver, 12).until(lambda d: d.execute_script(r"""
                const image = [...document.querySelectorAll('nav img, a img')]
                    .find(img => /^(your profile picture|profile)$/i.test(img.alt));
                const path = image?.closest('a')?.pathname;
                return path && /^\/[a-z0-9._]+\/$/i.test(path) ? path : null;
            """))
            driver.get("https://www.instagram.com" + profile)
            WebDriverWait(driver, 12).until(lambda d: d.find_element(
                By.CSS_SELECTOR, 'a[href$="/followers/"]')).click()
            scope, links = '[role="dialog"]', 'a[href]'
        else:
            WebDriverWait(driver, 12).until(lambda d: d.find_element(
                By.CSS_SELECTOR, '[aria-label="New chat"], [title="New chat"], [data-icon="new-chat-outline"]')).click()
            scope, links = '#side, [role="dialog"], [data-testid="drawer-left"]', '[role="listitem"] span[title], [role="row"] span[title], [data-testid="cell-frame-title"] span[title]'
        snapshot = """
            const roots = [...document.querySelectorAll(arguments[0])];
            const rows = roots.flatMap(root => [...root.querySelectorAll(arguments[1])]);
            const scroller = roots.flatMap(root => [root, ...root.querySelectorAll('div')])
                .find(e => e.scrollHeight > e.clientHeight + 3 && /auto|scroll/.test(getComputedStyle(e).overflowY));
            const values = rows.map(e => arguments[2] ? e.pathname : e.getAttribute('title'));
            if (scroller) scroller.scrollTop += Math.max(scroller.clientHeight * .75, 100);
            return {values, end: !scroller || scroller.scrollTop >= scroller.scrollHeight - scroller.clientHeight - 3};
        """
        discovered = set()
        unchanged = 0
        try:
            WebDriverWait(driver, 12).until(lambda d: d.execute_script(
                "return [...document.querySelectorAll(arguments[0])].some(root => root.querySelector(arguments[1]))",
                scope, links))
            deadline = time.monotonic() + 44
            while time.monotonic() < deadline:
                result = driver.execute_script(snapshot, scope, links, platform == "instagram")
                before = len(discovered)
                for value in result["values"]:
                    if not value:
                        continue
                    if platform == "instagram":
                        match = re.fullmatch(r"/([a-zA-Z0-9._]{1,30})/", value)
                        if match:
                            discovered.add(match[1].lower())
                    else:
                        discovered.add(value)
                unchanged = unchanged + 1 if result["end"] and before == len(discovered) else 0
                if unchanged >= 3:
                    break
                time.sleep(.45)
        finally:
            # Leave the messaging browser in its regular inbox view.
            driver.get("https://www.instagram.com/direct/inbox/" if platform == "instagram"
                       else "https://web.whatsapp.com/")
        save(platform, discovered)
        return len(discovered), unchanged >= 3
