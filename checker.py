import json, os, re, sys, urllib.parse, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

TELUGU = "https://in.bookmyshow.com/movies/vizag-visakhapatnam/avengers-doomsday/buytickets/ET00526371/20261217?etCodes=*&language=telugu&refEventCode=ET00526371"
# The English link is set as BMS_URL_ENGLISH in check.yml
URLS = {lang: url for lang, url in [("Telugu", TELUGU), ("English", os.environ.get("BMS_URL_ENGLISH", "").strip())] if url}
THEATRES = ["melody"]
STATE = Path("state.json")

# For each theatre link, climb to the biggest box that holds only that theatre,
# then read the show times inside it and their text colour.
EXTRACT = r"""
() => {
  const TIME = /^\s*(\d{1,2}:\d{2}\s*[AP]M)/i;
  const links = [...document.querySelectorAll('a[href*="/cinemas/"]')].filter(a => a.innerText.trim());
  return links.map(a => {
    let box = a;
    while (box.parentElement &&
           links.filter(l => box.parentElement.contains(l)).length === 1 &&
           box.parentElement !== document.body) box = box.parentElement;
    const shows = [];
    for (const el of box.querySelectorAll('*')) {
      const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('');
      const m = own.match(TIME);
      if (m) shows.push([m[1].toUpperCase(), getComputedStyle(el).color]);
    }
    return [a.innerText.trim(), shows];
  });
}
"""

def is_grey(colour):
    r, g, b = [int(x) for x in re.findall(r"\d+", colour)[:3]]
    return max(r, g, b) - min(r, g, b) < 20 and r > 120

def telegram(text):
    data = urllib.parse.urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text[:4000]}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage", data, timeout=30)

def fetch(URL):
    date = re.search(r"/(\d{8})", URL).group(1)
    found = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="en-IN", timezone_id="Asia/Kolkata", viewport={"width": 1366, "height": 900})
        resp = page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        if resp and resp.status >= 400:
            raise RuntimeError(f"BookMyShow refused the request (HTTP {resp.status})")
        page.wait_for_timeout(8000)
        if date not in page.url:
            return {}  # redirected: this date is not open
        for _ in range(15):  # the list loads while scrolling
            for theatre, shows in page.evaluate(EXTRACT):
                for time, colour in shows:
                    found[f"{theatre} | {time}"] = "sold out" if is_grey(colour) else "available"
            page.mouse.wheel(0, 700)
            page.wait_for_timeout(700)
        browser.close()
    if not found:
        raise RuntimeError("Page loaded but no show times were found")
    return found

def changes(old, new):
    msgs = []
    for key, status in new.items():
        if THEATRES and not any(t in key.lower() for t in THEATRES):
            continue
        if status != "available":
            continue
        if key not in old:
            msgs.append(f"NEW: {key}")
        elif old[key] == "sold out":
            msgs.append(f"SEATS BACK: {key}")
    return msgs

def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {"shows": {}, "error": False}
    try:
        shows = {f"{key} | {lang}": v for lang, url in URLS.items() for key, v in fetch(url).items()}
    except Exception as e:
        if not state["error"]:  # warn once, not every 5 minutes
            telegram(f"Checker is not working: {e}")
        state["error"] = True
        STATE.write_text(json.dumps(state))
        sys.exit(str(e))
    msgs = changes(state["shows"], shows)
    if not state.get("started"):
        mine = sum(any(t in k.lower() for t in THEATRES) for k in shows)
        telegram(f"Checker started ({', '.join(URLS)}). {len(shows)} shows seen, {mine} at Melody.")
    if msgs:
        links = "\n".join(f"{lang}: {url}" for lang, url in URLS.items())
        telegram("Avengers: Doomsday, Melody\n" + "\n".join(msgs) + f"\n\nBook:\n{links}")
    # keep old entries so a partly loaded page does not cause repeat alerts
    STATE.write_text(json.dumps({"shows": {**state["shows"], **shows}, "error": False, "started": True}))
    print(f"{len(shows)} shows seen, {len(msgs)} alerts")

if __name__ == "__main__":
    main()
