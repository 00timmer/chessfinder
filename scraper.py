#!/usr/bin/env python3
"""
Chess Tournament Scraper
Scrapes real chess tournament data from multiple sources:
1. Little House of Chess (NY/NJ scholastic) - calendar page
2. ChessAction.com (Continental Chess + many others) - AJAX API
3. US Chess upcoming-tournaments (all USCF rated events, paginated)
4. US Chess national-events-calendar (national championships)
5. US Chess plan-ahead-calendar (major prize-fund tournaments)

Uses curl for HTTP requests (better TLS handling on macOS).
Falls back to cached data for LHoC when their WAF blocks requests.

Outputs to tournaments.json
Run: python3 scraper.py
"""

import subprocess
import sys
import importlib
import json
import re
import time
import hashlib
from datetime import datetime, date

# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------
def ensure_dependencies():
    deps = {"bs4": "beautifulsoup4"}
    for module, package in deps.items():
        try:
            importlib.import_module(module)
        except ImportError:
            print(f"Installing {package}...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", package, "-q"])

ensure_dependencies()
from bs4 import BeautifulSoup

TODAY = date.today()
NOW_ISO = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
CURRENT_YEAR = TODAY.year

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


# ---------------------------------------------------------------------------
# HTTP helpers (curl-based)
# ---------------------------------------------------------------------------
def curl_get(url, timeout=30):
    """GET via curl."""
    try:
        r = subprocess.run(
            ["curl", "-s", "-L", "--compressed", "--max-time", str(timeout),
             "-H", f"User-Agent: {UA}",
             "-H", "Accept: text/html,application/xhtml+xml,*/*;q=0.8",
             "-H", "Accept-Language: en-US,en;q=0.9",
             url],
            capture_output=True, text=True, timeout=timeout + 10)
        return r.stdout
    except Exception:
        return ""


def curl_post(url, data_str, timeout=30):
    """POST via curl."""
    try:
        r = subprocess.run(
            ["curl", "-s", "-L", "--compressed", "--max-time", str(timeout),
             "-X", "POST",
             "-H", f"User-Agent: {UA}",
             "-H", "Content-Type: application/x-www-form-urlencoded",
             "-H", "X-Requested-With: XMLHttpRequest",
             "-d", data_str,
             url],
            capture_output=True, text=True, timeout=timeout + 10)
        return r.stdout
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------
def make_id(prefix, name, start_date):
    raw = f"{prefix}_{name}_{start_date}"
    return prefix + "_" + hashlib.md5(raw.encode()).hexdigest()[:8]


def parse_date_str(text):
    """Parse a single date to YYYY-MM-DD."""
    if not text:
        return None
    text = text.strip().replace(",", "")
    for fmt in ("%B %d %Y", "%b %d %Y", "%Y-%m-%d", "%m/%d/%Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def parse_mec_date(text):
    """Parse MEC dates: '27 – 29 March', '30 March – 01 April', '28 March'."""
    if not text:
        return None, None
    text = text.strip()
    y = CURRENT_YEAR
    # DD – DD Month
    m = re.match(r"(\d{1,2})\s*[-–]\s*(\d{1,2})\s+(\w+)", text)
    if m:
        return parse_date_str(f"{m[1]} {m[3]} {y}"), parse_date_str(f"{m[2]} {m[3]} {y}")
    # DD Month – DD Month
    m = re.match(r"(\d{1,2})\s+(\w+)\s*[-–]\s*(\d{1,2})\s+(\w+)", text)
    if m:
        return parse_date_str(f"{m[1]} {m[2]} {y}"), parse_date_str(f"{m[3]} {m[4]} {y}")
    # DD Month
    m = re.match(r"(\d{1,2})\s+(\w+)", text)
    if m:
        d = parse_date_str(f"{m[1]} {m[2]} {y}")
        return d, d
    return None, None


def parse_us_date_range(text):
    """Parse 'Mar 28, 2026 - Apr 05, 2026'."""
    if not text:
        return None, None
    m = re.match(r"(\w+\s+\d{1,2},?\s*\d{4})\s*[-–]\s*(\w+\s+\d{1,2},?\s*\d{4})", text.strip())
    if m:
        return parse_date_str(m[1]), parse_date_str(m[2])
    m = re.match(r"(\w+\s+\d{1,2},?\s*\d{4})", text.strip())
    if m:
        d = parse_date_str(m[1])
        return d, d
    return None, None


def city_state_from_address(addr):
    if not addr:
        return "", ""
    m = re.search(r",\s*([^,]+?),\s*([A-Z]{2})\s*\d{0,5}\s*$", addr)
    if m:
        return m[1].strip(), m[2]
    m = re.search(r"([A-Za-z\s]+),\s*([A-Z]{2})\s*\d*$", addr)
    if m:
        return m[1].strip(), m[2]
    return "", ""


def extract_sections(text):
    if not text:
        return []
    secs = []
    secs.extend(re.findall(r"K-\d+", text))
    secs.extend(re.findall(r"U\d+", text))
    for n in ["Beginner", "Novice", "Reserve", "Championship", "Advanced", "Open"]:
        if n.lower() in text.lower():
            secs.append(n)
    return list(dict.fromkeys(secs))


def extract_fee(text):
    if not text:
        return "", None, None
    fees = re.findall(r"\$(\d+(?:\.\d{2})?)", text)
    if fees:
        nums = sorted(float(f) for f in fees)
        s = f"${nums[0]:.0f}" if nums[0] == nums[-1] else f"${nums[0]:.0f}-${nums[-1]:.0f}"
        return s, int(nums[0]), int(nums[-1])
    return "", None, None


def auto_tags(t):
    tags = []
    if t.get("start_date") == t.get("end_date"):
        tags.append("single_day")
    blob = " ".join([t.get("name", "")] + t.get("sections", []) + t.get("grade", [])).lower()
    if re.search(r"k-\d|scholastic|school", blob):
        tags.append("scholastic")
    if re.search(r"unrated|u400|u800|u600|beginner|rookie|novice", blob):
        tags.append("beginner_friendly")
    if re.search(r"k-[1-5]|k-3|k-1", blob):
        tags.append("k5_friendly")
    if "team" in blob:
        tags.append("team_event")
    if "troph" in (t.get("prizes") or "").lower():
        tags.append("trophy")
    if re.search(r"girl|women|female", blob):
        tags.append("girls_event")
    return tags


def is_future(d):
    if not d:
        return False
    try:
        return datetime.strptime(d, "%Y-%m-%d").date() >= TODAY
    except ValueError:
        return False


STATE_MAP = {
    "michigan": "MI", "minnesota": "MN", "texas": "TX", "florida": "FL",
    "utah": "UT", "illinois": "IL", "indiana": "IN", "california": "CA",
    "connecticut": "CT", "ohio": "OH", "pennsylvania": "PA", "new jersey": "NJ",
    "new york": "NY", "washington dc": "DC", "district of columbia": "DC",
    "maryland": "MD", "internet": "",
}


def state_abbr(text):
    if not text:
        return ""
    text = text.strip()
    if len(text) <= 3:
        return text.upper()
    return STATE_MAP.get(text.lower(), text)


# ---------------------------------------------------------------------------
# Source 1: Little House of Chess
# ---------------------------------------------------------------------------

def scrape_lhoc():
    """Scrape LHoC calendar. Falls back to cached snapshot if WAF blocks."""
    print("\n[1/5] Scraping Little House of Chess...")
    tournaments = []

    # Try live scrape first
    html = curl_get("https://littlehouseofchess.org/calendar/")
    if html and "mec-event-article" in html:
        print("  Live data obtained")
        soup = BeautifulSoup(html, "html.parser")
        articles = soup.select(".mec-event-article")
        print(f"  Found {len(articles)} event articles")
        for art in articles:
            t = _parse_lhoc_article(art)
            if t and t.get("start_date"):
                tournaments.append(t)
    else:
        print("  WAF blocked live request — using cached event data")
        tournaments = _lhoc_cached_events()

    print(f"  Total LHoC tournaments: {len(tournaments)}")
    return tournaments


def _parse_lhoc_article(art):
    """Parse one MEC event-article div."""
    full = art.get_text(separator=" | ", strip=True)

    # Title: between time info and "Organizer"
    title = ""
    m = re.search(r"(?:am|pm|Day)\s*\|\s*(.+?)\s*\|\s*Organizer", full)
    if m:
        title = m[1].strip(" |")
    if not title:
        t_el = art.select_one("h4 a, h4, .mec-event-title")
        title = t_el.get_text(strip=True) if t_el else ""
    if not title:
        return None

    # Date
    m_date = re.match(r"([\d]+\s*[-–]\s*[\d]+\s+\w+|[\d]+\s+\w+\s*[-–]\s*[\d]+\s+\w+|[\d]+\s+\w+)", full)
    date_text = m_date[0] if m_date else ""
    start_date, end_date = parse_mec_date(date_text)

    # Organizer
    org = ""
    m_o = re.search(r"Organizer\s*\|\s*([^|]+?)(?:\s*\|\s*(?:Phone|Email|Website|REGISTER))", full)
    if m_o:
        org = m_o[1].strip()

    # Email / Phone
    email = ""
    m_e = re.search(r"Email\s*\|\s*([\w.+-]+@[\w.-]+)", full)
    if m_e:
        email = m_e[1]
    phone = ""
    m_p = re.search(r"Phone\s*\|\s*([+\d\s()-]+?)(?:\s*\|)", full)
    if m_p:
        phone = m_p[1].strip()

    # Location
    venue, address = "", ""
    m_l = re.search(r"Location\s*\|\s*([^|]+?)(?:\s*\|\s*([^|]+?))?(?:\s*\|\s*(?:Website|Category|More))", full)
    if m_l:
        venue = m_l[1].strip()
        if m_l[2]:
            address = m_l[2].strip()
    full_addr = f"{venue}, {address}" if address else venue
    city, state = city_state_from_address(full_addr)

    # Registration link
    reg_url = ""
    for a in art.find_all("a", href=True):
        h = a["href"]
        if any(k in h for k in ["registration", "register", "kingregistration", "forms.gle",
                                  "tristatechess.com/chess", "gmchessacademy", "pelikings",
                                  "nycknights", "empirechesstraining", "artsandathletics",
                                  "chessintheschools"]):
            reg_url = h
            break
        if "REGISTER" in a.get_text():
            reg_url = h
            break

    sections = extract_sections(title)
    t_type = _guess_type(title)

    tournament = _build_tournament(
        prefix="lhoc", source_type="littlehouseofchess",
        name=title, organizer=org, city=city or "New York", state=state or "NY",
        venue=venue, address=full_addr, start_date=start_date, end_date=end_date,
        sections=sections, t_type=t_type,
        contact=email, contact_phone=phone,
        source_url="https://littlehouseofchess.org/calendar/",
        registration_url=reg_url,
    )
    return tournament


def _lhoc_cached_events():
    """Return LHoC events from the most recent verified scrape snapshot.
    This data was obtained from littlehouseofchess.org/calendar/ on 2026-03-24."""
    raw = [
        {
            "name": "National High School (K-12) Championship in Chicago, IL",
            "organizer": "US Chess Federation",
            "venue": "Sheraton Grand Chicago",
            "address": "Sheraton Grand Chicago, 301 E. North Water St, Chicago, IL 60611",
            "city": "Chicago", "state": "IL",
            "start_date": "2026-03-27", "end_date": "2026-03-29",
            "contact": "nationalevents@uschess.org",
            "registration_url": "https://www.kingregistration.com/event/2026HSnationalsK12",
            "sections": ["K-12"], "type": "Championship",
        },
        {
            "name": "CIS Manhattan Chess Day at PS 11M",
            "organizer": "Chess In the Schools",
            "venue": "PS 11M",
            "address": "PS 11M, 320 W 21st St, New York, NY 10011",
            "city": "New York", "state": "NY",
            "start_date": "2026-03-28", "end_date": "2026-03-28",
            "contact": "tournaments@chessintheschools.org",
            "contact_phone": "+1-212-643-0225",
            "registration_url": "https://forms.gle/BNoBnGRAEx8JoZ5C7",
            "sections": ["Novice", "Reserve"], "type": "Swiss",
        },
        {
            "name": "LHoC Spring Fling Camp",
            "organizer": "LittleHouse of Chess",
            "venue": "CGPS",
            "address": "CGPS, 36 West 93rd Street, New York, NY 10025",
            "city": "New York", "state": "NY",
            "start_date": "2026-03-30", "end_date": "2026-04-01",
            "contact": "littlehouseofchess@gmail.com",
            "contact_phone": "+1-646-232-3155",
            "registration_url": "https://littlehouseofchess.org/chess-camps-classes-registration/",
            "sections": [], "type": "Camp",
        },
        {
            "name": "21st Annual KCF All-Girls National Chess Championship",
            "organizer": "David Heiser",
            "venue": "Hyatt Regency McCormick Place",
            "address": "Hyatt Regency McCormick Place, 2233 S Dr Martin Luther King Jr Dr, Chicago, IL",
            "city": "Chicago", "state": "IL",
            "start_date": "2026-04-10", "end_date": "2026-04-12",
            "contact": "david.heiser@renaissanceknights.org",
            "contact_phone": "+1-773-844-0701",
            "registration_url": "http://allgirls.rknights.org/",
            "sections": ["U8", "U10", "U12", "U14", "U16", "U18"],
            "type": "Championship",
            "time_control": "Classical",
            "rules": "6-round Swiss, G/90 d5",
        },
        {
            "name": "RAMAZ Chess Tournament",
            "organizer": "Tri-State Chess",
            "venue": "Ramaz Middle School",
            "address": "Ramaz Middle School, 114 E 85th St, New York, NY 10028",
            "city": "New York", "state": "NY",
            "start_date": "2026-04-12", "end_date": "2026-04-12",
            "contact": "info@tristatechess.com",
            "contact_phone": "+1-212-289-5997",
            "registration_url": "https://tristatechess.com/chess-tournaments/ramaz-middle-school-chess-tournaments/",
            "sections": ["Beginner", "Novice", "Reserve", "Advanced", "Championship", "U800"],
            "type": "Swiss",
        },
        {
            "name": "Avenues Tournament",
            "organizer": "Growing Minds Chess Academy",
            "venue": "Avenues The World School",
            "address": "Avenues The World School, 259 10th Avenue, New York, NY 10001",
            "city": "New York", "state": "NY",
            "start_date": "2026-04-18", "end_date": "2026-04-18",
            "contact": "growingmindschess@gmail.com",
            "registration_url": "https://tournaments.gmchessacademy.com/",
            "sections": ["Novice", "K-1", "K-4", "K-8", "K-12", "U400", "U600", "U800", "U1100", "Championship"],
            "type": "Swiss",
            "fee": "$59-$69", "fee_min": 59, "fee_max": 69,
        },
        {
            "name": "Gantry View School Chess Tournament",
            "organizer": "Empire Chess Training",
            "venue": "Gantry View School",
            "address": "Gantry View School, 5-36 50th Ave, Long Island City, NY 11101",
            "city": "Long Island City", "state": "NY",
            "start_date": "2026-04-18", "end_date": "2026-04-18",
            "contact": "empire.chess.training@gmail.com",
            "registration_url": "https://www.empirechesstraining.com/gantry-view-tournament",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "All Girls NYC Chess Championship at PS 11M",
            "organizer": "Chess In the Schools",
            "venue": "PS 11M",
            "address": "PS 11M, 320 W 21st St, New York, NY 10011",
            "city": "New York", "state": "NY",
            "start_date": "2026-04-18", "end_date": "2026-04-18",
            "contact": "tournaments@chessintheschools.org",
            "contact_phone": "+1-212-643-0225",
            "registration_url": "https://chessintheschools.org/all-tournaments/",
            "sections": [], "type": "Championship",
        },
        {
            "name": "PS 9 Chess Tournament",
            "organizer": "Arts and Athletics",
            "venue": "PS 9",
            "address": "PS 9, 100 West 84th Street New York, NY",
            "city": "New York", "state": "NY",
            "start_date": "2026-04-19", "end_date": "2026-04-19",
            "contact": "info@artsandathletics.org",
            "contact_phone": "212-621-9166",
            "registration_url": "http://www.artsandathletics.org",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "Hunter Chess Tournament",
            "organizer": "National Scholastic Chess Foundation",
            "venue": "Hunter College Elementary School",
            "address": "Hunter College Elementary School, 71 East 94th Street New York, NY 10128",
            "city": "New York", "state": "NY",
            "start_date": "2026-04-19", "end_date": "2026-04-19",
            "contact": "hunterchess@gmail.com",
            "contact_phone": "+1-914-683-5322",
            "registration_url": "https://www.nscfchess.org/",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "NY State Magnus League 7th-12th Grades",
            "organizer": "Chess Center of New York",
            "venue": "Columbia Grammar and Prep School",
            "address": "Columbia Grammar and Prep School, 36 West 93rd Street New York, NY 10025",
            "city": "New York", "state": "NY",
            "start_date": "2026-04-19", "end_date": "2026-04-19",
            "contact": "chesscentr@gmail.com",
            "contact_phone": "347-201-2269",
            "registration_url": "",
            "sections": [], "type": "League",
        },
        {
            "name": "2025-2026 CGPS Friday Tournament",
            "organizer": "LittleHouse of Chess",
            "venue": "Columbia Grammar and Prep School",
            "address": "Columbia Grammar and Prep School, 36 West 93rd Street New York, NY 10025",
            "city": "New York", "state": "NY",
            "start_date": "2026-04-24", "end_date": "2026-04-24",
            "contact": "littlehouseofchess@gmail.com",
            "contact_phone": "+1-646-232-3155",
            "registration_url": "https://www.littlehouseofchess.org",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "CIS Brooklyn Chess Day at MS 582K",
            "organizer": "Chess In the Schools",
            "venue": "MS 582K",
            "address": "207 Bushwick Avenue Brooklyn, NY 11206",
            "city": "Brooklyn", "state": "NY",
            "start_date": "2026-04-25", "end_date": "2026-04-25",
            "contact": "tournaments@chessintheschools.org",
            "contact_phone": "+1-212-643-0225",
            "registration_url": "https://chessintheschools.org/all-tournaments/",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "Packer Chess Tournament",
            "organizer": "Brain Food Chess",
            "venue": "Packer Collegiate Institute",
            "address": "Packer Collegiate Institute, 170 Joralemon Street, Brooklyn, NY 11201",
            "city": "Brooklyn", "state": "NY",
            "start_date": "2026-04-26", "end_date": "2026-04-26",
            "contact": "admin@pelikings.org",
            "registration_url": "https://www.pelikings.org/",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "National Elementary (K-6) Championship in Baltimore, MD",
            "organizer": "US Chess Federation",
            "venue": "Baltimore Convention Center",
            "address": "Baltimore Convention Center, 1 W Pratt St., Baltimore, MD 21201",
            "city": "Baltimore", "state": "MD",
            "start_date": "2026-05-01", "end_date": "2026-05-03",
            "contact": "nationalevents@uschess.org",
            "registration_url": "https://www.kingregistration.com/event/2026ELnatK6",
            "sections": ["K-6"], "type": "Championship",
        },
        {
            "name": "Gantry View School Chess Tournament",
            "organizer": "Empire Chess Training",
            "venue": "Gantry View School",
            "address": "Gantry View School, 5-36 50th Ave, Long Island City, NY 11101",
            "city": "Long Island City", "state": "NY",
            "start_date": "2026-05-09", "end_date": "2026-05-09",
            "contact": "empire.chess.training@gmail.com",
            "registration_url": "https://www.empirechesstraining.com/gantry-view-tournament",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "National Middle School (K-8) Championship in Round Rock, TX",
            "organizer": "US Chess Federation",
            "venue": "Kalahari Resorts & Conventions",
            "address": "Kalahari Resorts & Conventions, 3001 Kalahari Boulevard Round Rock, TX",
            "city": "Round Rock", "state": "TX",
            "start_date": "2026-05-15", "end_date": "2026-05-17",
            "contact": "nationalevents@uschess.org",
            "registration_url": "https://new.uschess.org/national-events-calendar",
            "sections": ["K-8"], "type": "Championship",
        },
        {
            "name": "PS 9 Chess Tournament",
            "organizer": "Arts and Athletics",
            "venue": "PS 9",
            "address": "PS 9, 100 West 84th Street New York, NY",
            "city": "New York", "state": "NY",
            "start_date": "2026-05-17", "end_date": "2026-05-17",
            "contact": "info@artsandathletics.org",
            "contact_phone": "212-621-9166",
            "registration_url": "http://www.artsandathletics.org",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "PS 41 Chess Tournament",
            "organizer": "PS 41",
            "venue": "PS 41",
            "address": "PS 41, 116 West 11th Street, New York, NY 10011",
            "city": "New York", "state": "NY",
            "start_date": "2026-05-17", "end_date": "2026-05-17",
            "contact": "ps41chess@gmail.com",
            "registration_url": "https://nycknights.com/tournaments/info-registration-2/",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "Hunter Chess Tournament",
            "organizer": "National Scholastic Chess Foundation",
            "venue": "Hunter College Elementary School",
            "address": "Hunter College Elementary School, 71 East 94th Street New York, NY 10128",
            "city": "New York", "state": "NY",
            "start_date": "2026-05-31", "end_date": "2026-05-31",
            "contact": "hunterchess@gmail.com",
            "contact_phone": "+1-914-683-5322",
            "registration_url": "https://www.nscfchess.org/",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "Gantry View School Chess Tournament",
            "organizer": "Empire Chess Training",
            "venue": "Gantry View School",
            "address": "Gantry View School, 5-36 50th Ave, Long Island City, NY 11101",
            "city": "Long Island City", "state": "NY",
            "start_date": "2026-06-06", "end_date": "2026-06-06",
            "contact": "empire.chess.training@gmail.com",
            "registration_url": "https://www.empirechesstraining.com/gantry-view-tournament",
            "sections": [], "type": "Swiss",
        },
        {
            "name": "Packer Chess Tournament",
            "organizer": "Brain Food Chess",
            "venue": "Packer Collegiate Institute",
            "address": "Packer Collegiate Institute, 170 Joralemon Street, Brooklyn, NY 11201",
            "city": "Brooklyn", "state": "NY",
            "start_date": "2026-06-07", "end_date": "2026-06-07",
            "contact": "admin@pelikings.org",
            "registration_url": "https://www.pelikings.org/",
            "sections": [], "type": "Swiss",
        },
    ]

    tournaments = []
    for e in raw:
        t = _build_tournament(
            prefix="lhoc", source_type="littlehouseofchess",
            name=e["name"], organizer=e.get("organizer", ""),
            city=e.get("city", "New York"), state=e.get("state", "NY"),
            venue=e.get("venue", ""), address=e.get("address", ""),
            start_date=e.get("start_date"), end_date=e.get("end_date"),
            sections=e.get("sections", []), t_type=e.get("type", "Swiss"),
            time_control=e.get("time_control", ""),
            rules=e.get("rules", ""),
            fee=e.get("fee", ""), fee_min=e.get("fee_min"),
            fee_max=e.get("fee_max"),
            contact=e.get("contact", ""), contact_phone=e.get("contact_phone", ""),
            source_url="https://littlehouseofchess.org/calendar/",
            registration_url=e.get("registration_url", ""),
        )
        tournaments.append(t)
    return tournaments


# ---------------------------------------------------------------------------
# Source 2: ChessAction.com
# ---------------------------------------------------------------------------

def scrape_chessaction():
    """Scrape ChessAction.com via their AJAX endpoint."""
    print("\n[2/5] Scraping ChessAction.com...")
    tournaments = []

    html = curl_post(
        "https://chessaction.com/ajaxFrontGetTourListNew.php",
        "vendor_search=0&length=-1"
    )
    if not html or len(html) < 100:
        print("  ERROR: No response from ChessAction")
        return []

    soup = BeautifulSoup(html, "html.parser")

    # Map list-group-items to their vendor/organizer panel
    vendor_map = {}
    for panel in soup.select(".panel.panel-default"):
        vendor_el = panel.select_one(".panel-heading h4")
        if vendor_el:
            img = vendor_el.find("img")
            if img:
                img.extract()
            vendor_name = vendor_el.get_text(strip=True)
        else:
            vendor_name = ""
        for item in panel.select(".list-group-item"):
            vendor_map[id(item)] = vendor_name

    items = soup.select(".list-group-item")
    print(f"  Found {len(items)} tournament items")

    for item in items:
        t = _parse_ca_item(item, vendor_map.get(id(item), ""))
        if t and t.get("start_date"):
            tournaments.append(t)

    print(f"  Parsed {len(tournaments)} tournaments from ChessAction")
    return tournaments


def _parse_ca_item(item, vendor_name):
    """Parse a single ChessAction list-group-item."""
    name_el = item.select_one(".fw-semibold a")
    if not name_el:
        return None
    name = name_el.get_text(strip=True)
    href = name_el.get("href", "")
    if href and not href.startswith("http"):
        href = "https://chessaction.com/" + href.lstrip("/")

    # Skip admin/non-tournament entries
    skip = ["send info", "send payment", "receiving prizes"]
    if any(s in name.lower() for s in skip):
        return None

    # Date + state
    info_el = item.select_one(".text-muted.small")
    info_text = info_el.get_text(strip=True) if info_el else ""

    state = ""
    m_st = re.search(r"State:\s*(\w[\w\s]*)", info_text)
    if m_st:
        state = state_abbr(m_st[1].strip())

    date_part = re.sub(r"\s*State:.*", "", info_text).strip()
    start_date, end_date = parse_us_date_range(date_part)

    # Filter far-future placeholder entries
    if start_date and start_date > "2090-01-01":
        return None

    # Entries
    entry_btn = item.select_one("[data-order]")
    entries = int(entry_btn.get("data-order", "0")) if entry_btn else 0

    # Status
    status = "closed" if "Closed" in item.get_text() else "upcoming"

    # Registration link
    reg_url = ""
    for a_tag in item.select("a:has(button)"):
        if "Closed" not in a_tag.get_text():
            rh = a_tag.get("href", "")
            if rh and not rh.startswith("http"):
                rh = "https://chessaction.com/" + rh.lstrip("/")
            reg_url = rh
            break

    sections = extract_sections(name)
    t_type = _guess_type(name)
    tc = _guess_time_control(name)

    return _build_tournament(
        prefix="ca", source_type="chessaction",
        name=name, organizer=vendor_name,
        city="", state=state,
        venue="", address="",
        start_date=start_date, end_date=end_date,
        sections=sections, t_type=t_type, time_control=tc,
        contact="", contact_phone="",
        source_url=href or "https://chessaction.com/index.php",
        registration_url=reg_url,
        status=status,
    )


# ---------------------------------------------------------------------------
# Source 3: US Chess - upcoming-tournaments (paginated, static HTML)
# ---------------------------------------------------------------------------

def scrape_uschess_upcoming(max_pages=10):
    """Scrape https://new.uschess.org/upcoming-tournaments with pagination."""
    print("\n[3/5] Scraping US Chess upcoming tournaments...")
    tournaments = []

    for page in range(max_pages):
        url = f"https://new.uschess.org/upcoming-tournaments?page={page}"
        print(f"  Fetching page {page}...")
        html = curl_get(url, timeout=30)
        if not html or len(html) < 500:
            print(f"  Page {page} empty, stopping pagination")
            break

        soup = BeautifulSoup(html, "html.parser")

        # Find tournament entries - they're in article/card elements
        articles = soup.select("article, .views-row, .node--type-tournament, .views-field")

        # Try different selectors for the tournament listing
        if not articles:
            # Try finding by content pattern
            links = soup.find_all("a", href=re.compile(r"/upcoming-tournaments/"))
            if not links:
                links = soup.find_all("a", href=re.compile(r"/tournament"))
            articles = links

        if not articles and page == 0:
            # Fallback: parse the whole page text for tournament-like content
            text_blocks = soup.select(".field, .views-field, .view-content div, .node, .card, .event-item, .tournament-item")
            if text_blocks:
                articles = text_blocks

        if not articles:
            # Last resort: find all heading links that could be tournament names
            articles = soup.select("h2 a, h3 a, .field--name-title a")

        found_on_page = 0
        for art in articles:
            t = _parse_uschess_item(art, soup)
            if t and t.get("start_date") and t.get("name"):
                tournaments.append(t)
                found_on_page += 1

        print(f"  Page {page}: {found_on_page} tournaments")

        if found_on_page == 0 and page > 0:
            break

        # Check if there's a next page
        next_link = soup.select_one("a[rel='next'], .pager__item--next a, a:contains('Next'), a:contains('›')")
        if not next_link and page > 0:
            print(f"  No next page link, stopping")
            break

        time.sleep(1)

    print(f"  Total US Chess upcoming (list): {len(tournaments)}")

    # Enrich with detail pages
    enriched = 0
    total = len(tournaments)
    for i, t in enumerate(tournaments):
        src = t.get("source_url", "")
        if not src or src == "https://new.uschess.org/upcoming-tournaments":
            continue
        if i % 20 == 0:
            print(f"  Enriching detail pages... {i}/{total}")
        detail = _fetch_uschess_detail(src)
        if detail:
            if detail.get("city") and not t.get("city"):
                t["city"] = detail["city"]
            if detail.get("state") and not t.get("state"):
                t["state"] = detail["state"]
            if detail.get("venue") and not t.get("venue"):
                t["venue"] = detail["venue"]
            if detail.get("address") and not t.get("address"):
                t["address"] = detail["address"]
            if detail.get("registration_url") and not t.get("registration_url"):
                t["registration_url"] = detail["registration_url"]
            if detail.get("contact") and not t.get("contact"):
                t["contact"] = detail["contact"]
            if detail.get("fee") and not t.get("fee"):
                t["fee"] = detail["fee"]
                t["fee_min"] = detail.get("fee_min")
                t["fee_max"] = detail.get("fee_max")
            if detail.get("organizer") and not t.get("organizer"):
                t["organizer"] = detail["organizer"]
            if detail.get("time_control") and not t.get("time_control"):
                t["time_control"] = detail["time_control"]
            if detail.get("rules") and not t.get("rules"):
                t["rules"] = detail["rules"]
            if detail.get("prizes") and not t.get("prizes"):
                t["prizes"] = detail["prizes"]
            # Re-extract sections/tags if we got new info
            if detail.get("sections_text"):
                new_secs = extract_sections(detail["sections_text"])
                if new_secs:
                    t["sections"] = list(set(t["sections"] + new_secs))
                    t["grade"] = [s for s in t["sections"] if s.startswith("K-")]
                    t["age_group"] = [s for s in t["sections"] if re.match(r"U\d+", s) and int(re.search(r"\d+", s)[0]) <= 19]
                    t["rating"] = [s for s in t["sections"] if re.match(r"U\d+", s) and int(re.search(r"\d+", s)[0]) > 19]
            t["tags"] = auto_tags(t)
            enriched += 1
        # Respectful delay
        if i % 5 == 4:
            time.sleep(0.5)

    print(f"  Enriched {enriched}/{total} tournaments with detail data")
    print(f"  Total US Chess upcoming: {len(tournaments)}")
    return tournaments


def _fetch_uschess_detail(url):
    """Fetch a single US Chess tournament detail page and extract info."""
    try:
        html = curl_get(url, timeout=15)
    except Exception:
        return None
    if not html or len(html) < 200:
        return None

    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(separator="\n")

    result = {}

    # City, State from text
    loc_m = re.search(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*),\s*([A-Z]{2})\s*\d{0,5}", text)
    if loc_m:
        result["city"] = loc_m[1].strip()
        result["state"] = loc_m[2]

    # Address - look for common patterns
    addr_m = re.search(r"(\d+\s+[A-Z][a-zA-Z\s]+(?:St|Ave|Blvd|Rd|Dr|Ln|Way|Ct|Pl|Pike|Pkwy|Hwy)[.\s,]*[^,\n]*,\s*[A-Z]{2}\s*\d{5})", text)
    if addr_m:
        result["address"] = addr_m[1].strip()

    # Venue - look near "Location" or similar
    venue_m = re.search(r"(?:Location|Venue|Site|Where)[:\s]+([^\n]{5,80})", text, re.IGNORECASE)
    if venue_m:
        result["venue"] = venue_m[1].strip()

    # Registration URL
    for a in soup.find_all("a", href=True):
        href = a["href"]
        link_text = a.get_text(strip=True).lower()
        if any(k in link_text for k in ["register", "sign up", "entry", "enter now"]):
            if href.startswith("http"):
                result["registration_url"] = href
                break
        if any(k in href.lower() for k in ["register", "signup", "entry", "eventbrite", "kingregistration"]):
            if href.startswith("http"):
                result["registration_url"] = href
                break

    # Contact email
    email_m = re.search(r"[\w.+-]+@[\w.-]+\.\w{2,}", text)
    if email_m:
        result["contact"] = email_m[0]

    # Organizer
    org_m = re.search(r"(?:Organizer|Organized by|Sponsor|Hosted by)[:\s]+([^\n]{3,60})", text, re.IGNORECASE)
    if org_m:
        result["organizer"] = org_m[1].strip()

    # Fee
    fee_m = re.search(r"(?:Entry Fee|Entry|Fee|Cost|Price)[:\s]+([^\n]{3,80})", text, re.IGNORECASE)
    if fee_m:
        fee_text, fee_min, fee_max = extract_fee(fee_m[1])
        if fee_text:
            result["fee"] = fee_text
            result["fee_min"] = fee_min
            result["fee_max"] = fee_max

    # Time control
    tc_m = re.search(r"(G/\d+[^\n]{0,30})", text)
    if tc_m:
        result["rules"] = tc_m[1].strip()
        g_m = re.search(r"G/(\d+)", tc_m[1])
        if g_m:
            g = int(g_m[1])
            result["time_control"] = "Blitz" if g <= 10 else "Rapid" if g <= 30 else "Classical"

    # Sections text for re-parsing
    sec_m = re.search(r"(?:Sections?|Divisions?)[:\s]+([^\n]{5,200})", text, re.IGNORECASE)
    if sec_m:
        result["sections_text"] = sec_m[1]

    # Prizes
    prize_m = re.search(r"(?:Prizes?|Awards?)[:\s]+([^\n]{5,200})", text, re.IGNORECASE)
    if prize_m:
        result["prizes"] = prize_m[1].strip()

    return result


def _parse_uschess_item(element, full_soup):
    """Parse a tournament item from US Chess upcoming-tournaments page."""
    # Get the text content
    if hasattr(element, 'get_text'):
        text = element.get_text(separator=" | ", strip=True)
    else:
        text = str(element)

    if len(text) < 10:
        return None

    # Try to get name from link text or heading
    name = ""
    if element.name == "a":
        name = element.get_text(strip=True)
        href = element.get("href", "")
    else:
        link = element.select_one("a")
        if link:
            name = link.get_text(strip=True)
            href = link.get("href", "")
        else:
            # First meaningful text
            name = text.split("|")[0].strip()[:100]
            href = ""

    if not name or len(name) < 5:
        return None

    # Skip non-tournament content
    skip_words = ["read more", "subscribe", "log in", "sign up", "menu", "search", "home", "about"]
    if any(w in name.lower() for w in skip_words):
        return None

    # Build source URL
    source_url = ""
    if href:
        if href.startswith("/"):
            source_url = "https://new.uschess.org" + href
        elif href.startswith("http"):
            source_url = href
    if not source_url:
        source_url = "https://new.uschess.org/upcoming-tournaments"

    # Try to extract dates from surrounding text
    start_date, end_date = None, None

    # Look for date patterns in the text: "Mar 28, 2026" or "March 28-29, 2026"
    date_patterns = [
        r"(\w+ \d{1,2},?\s*\d{4})\s*[-–]\s*(\w+ \d{1,2},?\s*\d{4})",
        r"(\w+ \d{1,2})\s*[-–]\s*(\d{1,2}),?\s*(\d{4})",
        r"(\w+ \d{1,2},?\s*\d{4})",
    ]

    for pat in date_patterns:
        m = re.search(pat, text)
        if m:
            if len(m.groups()) == 2:
                start_date = parse_date_str(m[1])
                end_date = parse_date_str(m[2])
            elif len(m.groups()) == 3:
                month_day1 = m[1]
                day2 = m[2]
                year = m[3]
                month = month_day1.split()[0]
                start_date = parse_date_str(f"{month_day1} {year}")
                end_date = parse_date_str(f"{month} {day2} {year}")
            else:
                start_date = parse_date_str(m[1])
                end_date = start_date
            break

    # Try to extract location
    city, state_code = "", ""
    loc_m = re.search(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*),\s*([A-Z]{2})", text)
    if loc_m:
        city = loc_m[1]
        state_code = loc_m[2]

    # Extract fee
    fee_text, fee_min, fee_max = extract_fee(text)

    # Extract time control from text
    tc = ""
    tc_m = re.search(r"G/(\d+)", text)
    if tc_m:
        g = int(tc_m[1])
        tc = "Blitz" if g <= 10 else "Rapid" if g <= 30 else "Classical"

    sections = extract_sections(text)
    t_type = _guess_type(name)

    return _build_tournament(
        prefix="usc", source_type="uschess",
        name=name, organizer="",
        city=city, state=state_code,
        venue="", address="",
        start_date=start_date, end_date=end_date,
        sections=sections, t_type=t_type, time_control=tc,
        fee=fee_text, fee_min=fee_min, fee_max=fee_max,
        contact="", contact_phone="",
        source_url=source_url,
        registration_url="",
    )


# ---------------------------------------------------------------------------
# Source 4: US Chess - national-events-calendar
# ---------------------------------------------------------------------------

def scrape_uschess_national():
    """Scrape https://new.uschess.org/national-events-calendar"""
    print("\n[4/5] Scraping US Chess national events calendar...")
    tournaments = []

    html = curl_get("https://new.uschess.org/national-events-calendar")
    if not html or len(html) < 500:
        print("  ERROR: No response")
        return []

    soup = BeautifulSoup(html, "html.parser")

    # National events are typically in table rows or structured blocks
    # Look for event blocks with dates and locations
    rows = soup.select("tr, .event-row, .calendar-item, .views-row, article")

    if not rows:
        # Try parsing text blocks
        rows = soup.select("p, div.field, .node, td")

    # Also try to find structured content by looking for date+event patterns in full text
    full_text = soup.get_text()

    # Pattern: "Event Name\nDates\nLocation\n..."
    # National events usually have structured entries
    event_blocks = re.findall(
        r"(National\s+(?:High\s+School|Elementary|Middle\s+School|Junior\s+High|"
        r"K-\d+|Girls|Open|Senior|Blitz|Rapid|Denker|Barber|Haring)[^\n]*)"
        r"[^A-Z]*?(\w+\s+\d{1,2}[-–]\d{1,2},?\s*\d{4}|\w+\s+\d{1,2},?\s*\d{4}[^,]*?\d{4})?",
        full_text, re.IGNORECASE
    )

    for name_match, date_match in event_blocks:
        name = name_match.strip()
        if len(name) < 10:
            continue

        start_date, end_date = None, None
        if date_match:
            start_date, end_date = parse_us_date_range(date_match.strip())

        # Try to find city/state near the name in the text
        idx = full_text.find(name)
        context = full_text[idx:idx+300] if idx >= 0 else ""

        city, state_code = "", ""
        loc_m = re.search(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*),\s*([A-Z]{2})", context)
        if loc_m:
            city = loc_m[1]
            state_code = loc_m[2]

        # Venue
        venue = ""
        venue_m = re.search(r"(?:at|@)\s+(.+?)(?:\n|,\s*\d)", context)
        if venue_m:
            venue = venue_m[1].strip()

        contact = ""
        email_m = re.search(r"[\w.+-]+@[\w.-]+", context)
        if email_m:
            contact = email_m[0]

        sections = extract_sections(name)

        t = _build_tournament(
            prefix="uscn", source_type="uschess_national",
            name=name, organizer="US Chess Federation",
            city=city, state=state_code,
            venue=venue, address="",
            start_date=start_date, end_date=end_date,
            sections=sections, t_type="Championship",
            contact=contact or "nationalevents@uschess.org",
            contact_phone="",
            source_url="https://new.uschess.org/national-events-calendar",
            registration_url="https://new.uschess.org/national-events-calendar",
        )
        tournaments.append(t)

    print(f"  Total national events: {len(tournaments)}")
    return tournaments


# ---------------------------------------------------------------------------
# Source 5: US Chess - plan-ahead-calendar (major prize tournaments)
# ---------------------------------------------------------------------------

def scrape_uschess_planahead():
    """Scrape https://new.uschess.org/plan-ahead-calendar"""
    print("\n[5/5] Scraping US Chess plan-ahead calendar...")
    tournaments = []

    html = curl_get("https://new.uschess.org/plan-ahead-calendar")
    if not html or len(html) < 500:
        print("  ERROR: No response")
        return []

    soup = BeautifulSoup(html, "html.parser")
    full_text = soup.get_text()

    # Plan-ahead entries typically follow pattern:
    # "Month DD-DD  Event Name, City, ST  $Prize"
    # or in table/list format

    lines = full_text.split("\n")
    for line in lines:
        line = line.strip()
        if not line or len(line) < 15:
            continue

        # Look for lines with dates and dollar amounts (prize tournaments)
        # Pattern: "Apr 1-5  Atlantic City Open, Atlantic City, NJ  $20,000"
        m = re.match(
            r"(\w{3,9}\.?\s+\d{1,2}(?:\s*[-–]\s*\d{1,2})?(?:\s*[-–]\s*\w{3,9}\.?\s+\d{1,2})?)"
            r"[,\s]+(.+?)"
            r"(?:,\s*([A-Z]{2}))?"
            r".*?(\$[\d,]+(?:\.\d+)?)?",
            line
        )
        if not m:
            continue

        date_text = m[1].strip()
        rest = m[2].strip() if m[2] else ""
        state_code = m[3] or ""
        prize = m[4] or ""

        if not rest or len(rest) < 5:
            continue

        # Parse date with current year
        start_date, end_date = None, None
        # Try: "Apr 1-5" → "Apr 1 2026", "Apr 5 2026"
        dm = re.match(r"(\w+)\s+(\d{1,2})\s*[-–]\s*(\d{1,2})", date_text)
        if dm:
            start_date = parse_date_str(f"{dm[1]} {dm[2]} {CURRENT_YEAR}")
            end_date = parse_date_str(f"{dm[1]} {dm[3]} {CURRENT_YEAR}")
        else:
            dm2 = re.match(r"(\w+)\s+(\d{1,2})\s*[-–]\s*(\w+)\s+(\d{1,2})", date_text)
            if dm2:
                start_date = parse_date_str(f"{dm2[1]} {dm2[2]} {CURRENT_YEAR}")
                end_date = parse_date_str(f"{dm2[3]} {dm2[4]} {CURRENT_YEAR}")
            else:
                dm3 = re.match(r"(\w+)\s+(\d{1,2})", date_text)
                if dm3:
                    start_date = parse_date_str(f"{dm3[1]} {dm3[2]} {CURRENT_YEAR}")
                    end_date = start_date

        # Extract city from rest
        name = rest
        city = ""
        city_m = re.search(r",\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\s*$", rest)
        if city_m:
            city = city_m[1]
            name = rest[:city_m.start()].strip().rstrip(",")

        if not name or len(name) < 5:
            continue

        # Skip header/non-tournament lines
        skip = ["month", "date", "event", "location", "prize", "calendar", "plan ahead"]
        if any(s in name.lower() for s in skip):
            continue

        prizes_text = f"Guaranteed prize fund: {prize}" if prize else ""
        sections = extract_sections(name)
        t_type = _guess_type(name)

        t = _build_tournament(
            prefix="uscp", source_type="uschess_planahead",
            name=name, organizer="",
            city=city, state=state_code,
            venue="", address="",
            start_date=start_date, end_date=end_date,
            sections=sections, t_type=t_type,
            prizes=prizes_text,
            contact="", contact_phone="",
            source_url="https://new.uschess.org/plan-ahead-calendar",
            registration_url="",
        )
        tournaments.append(t)

    print(f"  Total plan-ahead events: {len(tournaments)}")
    return tournaments


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _guess_type(name):
    nl = name.lower()
    for kw, tp in [("quad", "Quads"), ("blitz", "Blitz"), ("rapid", "Rapid"),
                    ("action", "Rapid"), ("championship", "Championship"),
                    ("open", "Open"), ("scholastic", "Scholastic"),
                    ("camp", "Camp"), ("registration", "Program"),
                    ("program", "Program"), ("league", "League")]:
        if kw in nl:
            return tp
    return "Swiss"


def _guess_time_control(name):
    m = re.search(r"G/(\d+)", name)
    if m:
        g = int(m[1])
        return "Blitz" if g <= 10 else "Rapid" if g <= 30 else "Classical"
    nl = name.lower()
    if "blitz" in nl:
        return "Blitz"
    if "action" in nl or "rapid" in nl:
        return "Rapid"
    return ""


def _build_tournament(*, prefix, source_type, name, organizer, city, state,
                       venue, address, start_date, end_date,
                       sections, t_type, time_control="", rules="",
                       fee="", fee_min=None, fee_max=None,
                       prizes="",
                       contact="", contact_phone="",
                       source_url, registration_url, status="upcoming"):
    """Build a standardised tournament dict."""
    end_date = end_date or start_date
    t = {
        "id": make_id(prefix, name, start_date or ""),
        "name": name,
        "organizer": organizer,
        "city": city,
        "state": state,
        "venue": venue,
        "address": address,
        "lat": None,
        "lng": None,
        "start_date": start_date,
        "end_date": end_date,
        "registration_deadline": "",
        "fee": fee,
        "fee_min": fee_min,
        "fee_max": fee_max,
        "type": t_type,
        "time_control": time_control,
        "duration_type": "single_day" if start_date == end_date else "multi_day",
        "sections": sections,
        "grade": [s for s in sections if s.startswith("K-")],
        "age_group": [s for s in sections if re.match(r"U\d+", s) and int(re.search(r"\d+", s)[0]) <= 19],
        "rating": [s for s in sections if re.match(r"U\d+", s) and int(re.search(r"\d+", s)[0]) > 19],
        "tags": [],
        "status": status,
        "prizes": prizes,
        "rules": rules,
        "contact": contact,
        "contact_phone": contact_phone,
        "source_type": source_type,
        "source_url": source_url,
        "registration_url": registration_url,
        "last_verified": NOW_ISO,
    }
    t["tags"] = auto_tags(t)
    return t


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def deduplicate(tournaments):
    seen = set()
    unique = []
    for t in tournaments:
        key = (t["name"].lower().strip(), t.get("start_date", ""))
        if key in seen:
            continue
        seen.add(key)
        unique.append(t)
    return unique


def main():
    print("=" * 60)
    print("Chess Tournament Scraper")
    print(f"Date: {TODAY}")
    print("=" * 60)

    all_tournaments = []

    # Source 1: Little House of Chess
    try:
        all_tournaments.extend(scrape_lhoc())
    except Exception as e:
        print(f"  LHoC failed: {e}")

    time.sleep(1.5)

    # Source 2: ChessAction.com
    try:
        all_tournaments.extend(scrape_chessaction())
    except Exception as e:
        print(f"  ChessAction failed: {e}")

    time.sleep(1.5)

    # Source 3: US Chess upcoming tournaments
    try:
        all_tournaments.extend(scrape_uschess_upcoming(max_pages=10))
    except Exception as e:
        print(f"  US Chess upcoming failed: {e}")

    time.sleep(1.5)

    # Source 4: US Chess national events
    try:
        all_tournaments.extend(scrape_uschess_national())
    except Exception as e:
        print(f"  US Chess national failed: {e}")

    time.sleep(1)

    # Source 5: US Chess plan-ahead calendar
    try:
        all_tournaments.extend(scrape_uschess_planahead())
    except Exception as e:
        print(f"  US Chess plan-ahead failed: {e}")

    # Filter: future + open
    all_tournaments = [
        t for t in all_tournaments
        if is_future(t.get("start_date")) and t.get("status") != "closed"
    ]

    all_tournaments = deduplicate(all_tournaments)
    all_tournaments.sort(key=lambda t: t.get("start_date", "9999"))

    # Write JSON
    out = "/Users/harvey/Downloads/apps/chessfinder/tournaments.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(all_tournaments, f, indent=2, ensure_ascii=False)

    # ── Report ──
    print("\n" + "=" * 60)
    print(f"RESULTS: {len(all_tournaments)} tournaments saved to tournaments.json")
    print("=" * 60)

    by_src = {}
    for t in all_tournaments:
        s = t["source_type"]
        by_src[s] = by_src.get(s, 0) + 1
    print("\nBy source:")
    for s, c in sorted(by_src.items()):
        print(f"  {s}: {c}")

    by_state = {}
    for t in all_tournaments:
        st = t.get("state") or "?"
        by_state[st] = by_state.get(st, 0) + 1
    print("\nBy state:")
    for st, c in sorted(by_state.items(), key=lambda x: -x[1]):
        print(f"  {st}: {c}")

    print("\nAll tournaments:")
    for t in all_tournaments:
        st = t.get("state", "")
        src = t["source_type"][:5]
        print(f"  {t['start_date']}  [{src:5s}]  {t['name'][:58]:<58s}  {st}")

    return all_tournaments


if __name__ == "__main__":
    main()
