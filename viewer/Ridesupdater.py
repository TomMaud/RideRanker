import logging
import os
import re
import sqlite3
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup, SoupStrainer
from dotenv import load_dotenv

# Keep this import if your project relies on Tracker's import-time setup.
# It is not otherwise used directly in this file.
#from Tracker import *


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

load_dotenv()

db = os.getenv("db")

DRDB_BASE = "https://darkridedatabase.com/"
RCDB_BASE = "https://rcdb.com"

# Your previous script checked sitemap files 0 through 24.
# Increase this if DRDB publishes additional numbered sitemap files.
SITEMAP_FIRST = 0
SITEMAP_LAST = 24

# DRDB's public listings/archive is used as a second discovery source because
# some ride pages may not appear in the numbered XML sitemaps.
DRDB_ARCHIVE_URL = urljoin(DRDB_BASE, "listings/")

REQUEST_TIMEOUT = 20

requests_session = requests.Session()
requests_session.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
})


# ---------------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------------

def get_connection():
    if not db:
        raise RuntimeError(
            "The 'db' environment variable is not set. "
            "Check that your .env file contains db= followed by the database path."
        )

    conn = sqlite3.connect(db, timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def normalise_drdb_url(url):
    """
    Convert relative and absolute DRDB URLs to one consistent format.

    Query strings and fragments are removed so the same ride URL is not
    treated as multiple records.
    """
    if not url:
        raise ValueError("Cannot normalise an empty DRDB URL")

    url = urljoin(DRDB_BASE, url.strip())
    parts = urlsplit(url)

    path = parts.path.rstrip("/") + "/"

    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        path,
        "",
        ""
    ))


def cleaner(value):
    if value is None:
        return None

    value = value.strip()

    return None if value in ("", "-") else value


def get_year_from_time_cell(cell):
    """Extract opening and closing years from an RCDB table cell."""
    try:
        opening = cell.find_all("time")
        if not opening:
            return None, None

        opened = opening[0].get("datetime", "").split("-")[0] or None

        closed = None
        if len(opening) > 1:
            closed = opening[1].get("datetime", "").split("-")[0] or None

        return opened, closed

    except (AttributeError, IndexError, TypeError):
        return None, None


# ---------------------------------------------------------------------------
# Database setup
# ---------------------------------------------------------------------------

def createDatabaseandTables():
    conn = get_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS Park (
                ParkID       INTEGER PRIMARY KEY,
                ParkName     TEXT NOT NULL,
                ParkLocation TEXT NOT NULL,
                ParkStatus   TEXT NOT NULL,
                RCDBURL      TEXT,
                DRDBURL      TEXT,
                Operator     TEXT,
                ParkOpened   TEXT,
                ParkClosed   TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS Coaster (
                CoasterURL    TEXT PRIMARY KEY,
                CoasterName   TEXT NOT NULL,
                CoasterOpened TEXT,
                CoasterClosed TEXT,
                CoasterDesign TEXT,
                CoasterType   TEXT,
                CoasterStatus TEXT,
                Manufacturer  TEXT,
                CoasterParkID INTEGER NOT NULL,
                FOREIGN KEY (CoasterParkID) REFERENCES Park(ParkID)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS DarkRide (
                DarkRideURL    TEXT PRIMARY KEY,
                DarkRideName   TEXT NOT NULL,
                DarkRideType   TEXT NOT NULL,
                DarkRideOpened TEXT,
                DarkRideClosed TEXT,
                DarkRideStatus TEXT,
                DarkRideParkID INTEGER NOT NULL,
                FOREIGN KEY (DarkRideParkID) REFERENCES Park(ParkID)
            )
        """)

        conn.commit()

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Park database functions
# ---------------------------------------------------------------------------

def AddRCDBPark(Name, location, Status, RCDBURL, ParkOpened, ParkClosed):
    """
    Insert an RCDB park if it does not already exist.

    SQLite generates ParkID. This avoids reusing IDs after restarting the
    scraper and accidentally replacing existing parks.
    """
    conn = get_connection()

    try:
        row = conn.execute(
            "SELECT ParkID FROM Park WHERE RCDBURL = ?",
            (RCDBURL,)
        ).fetchone()

        if row:
            return row[0]

        cursor = conn.execute("""
            INSERT INTO Park (
                ParkName, ParkLocation, ParkStatus, RCDBURL,
                DRDBURL, Operator, ParkOpened, ParkClosed
            )
            VALUES (?, ?, ?, ?, NULL, NULL, ?, ?)
        """, (
            Name,
            location or "Unknown",
            Status or "Unknown",
            RCDBURL,
            ParkOpened,
            ParkClosed
        ))

        conn.commit()
        return cursor.lastrowid

    finally:
        conn.close()


def AddDRDB(Name, location, Status, DRDBURL,
            ParkOpened, ParkClosed, Operator):
    """
    Insert a DRDB park if it does not already exist.

    SQLite generates ParkID. If the DRDB URL already exists, return its ID.
    """
    DRDBURL = normalise_drdb_url(DRDBURL)

    conn = get_connection()

    try:
        row = conn.execute(
            "SELECT ParkID FROM Park WHERE DRDBURL = ?",
            (DRDBURL,)
        ).fetchone()

        if row:
            return row[0]

        cursor = conn.execute("""
            INSERT INTO Park (
                ParkName, ParkLocation, ParkStatus, RCDBURL,
                DRDBURL, Operator, ParkOpened, ParkClosed
            )
            VALUES (?, ?, ?, NULL, ?, ?, ?, ?)
        """, (
            Name,
            location or "Unknown",
            Status or "Unknown",
            DRDBURL,
            Operator,
            ParkOpened,
            ParkClosed
        ))

        conn.commit()
        return cursor.lastrowid

    finally:
        conn.close()


def updateDRDBPark(DRDBURL, Operator, ParkID):
    DRDBURL = normalise_drdb_url(DRDBURL)

    conn = get_connection()

    try:
        conn.execute(
            "UPDATE Park SET DRDBURL = ?, Operator = ? WHERE ParkID = ?",
            (DRDBURL, Operator, ParkID)
        )
        conn.commit()

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ride database functions
# ---------------------------------------------------------------------------

def addCoaster(URL, Name, Opened, Closed, Design, Type, Status, ParkID):
    conn = get_connection()

    try:
        conn.execute("""
            INSERT INTO Coaster (
                CoasterURL, CoasterName, CoasterOpened, CoasterClosed,
                CoasterDesign, CoasterType, CoasterStatus,
                Manufacturer, CoasterParkID
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
            ON CONFLICT(CoasterURL) DO UPDATE SET
                CoasterName = excluded.CoasterName,
                CoasterOpened = excluded.CoasterOpened,
                CoasterClosed = excluded.CoasterClosed,
                CoasterDesign = excluded.CoasterDesign,
                CoasterType = excluded.CoasterType,
                CoasterStatus = excluded.CoasterStatus,
                CoasterParkID = excluded.CoasterParkID
        """, (
            URL, Name, Opened, Closed, Design, Type, Status, ParkID
        ))

        conn.commit()

    finally:
        conn.close()


def addDarkRide(URL, Name, Type, Opened, Closed, Status, ParkID):
    """
    Upsert by the individual DRDB page URL.

    Do not deduplicate by ride name: identically named rides at different
    parks are separate installations and must remain separate records.
    """
    URL = normalise_drdb_url(URL)

    conn = get_connection()

    try:
        conn.execute("""
            INSERT INTO DarkRide (
                DarkRideURL,
                DarkRideName,
                DarkRideType,
                DarkRideOpened,
                DarkRideClosed,
                DarkRideStatus,
                DarkRideParkID
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(DarkRideURL) DO UPDATE SET
                DarkRideName = excluded.DarkRideName,
                DarkRideType = excluded.DarkRideType,
                DarkRideOpened = excluded.DarkRideOpened,
                DarkRideClosed = excluded.DarkRideClosed,
                DarkRideStatus = excluded.DarkRideStatus,
                DarkRideParkID = excluded.DarkRideParkID
        """, (
            URL,
            Name,
            Type or "Unknown",
            Opened,
            Closed,
            Status,
            ParkID
        ))

        conn.commit()

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# RCDB park matching
# ---------------------------------------------------------------------------

def checkduplicates(park, address):
    """
    Try to match a DRDB park to an existing RCDB park.

    This retains the original address-word matching approach. It is used
    only to link the park records, never to deduplicate rides.
    """
    try:
        response = requests_session.get(
            f"{RCDB_BASE}/r.htm",
            params={"nc": park, "ot": 3},
            timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()

        soup = BeautifulSoup(
            response.text,
            "lxml",
            parse_only=SoupStrainer(["tr"])
        )

        rows = soup.find_all("tr")[4:]

        best_selection = None
        best_score = 0

        address_words = [
            word.lower()
            for word in address
            if word and len(word) > 1
        ]

        for selection in rows:
            cells = selection.find_all("td")

            if len(cells) < 3:
                continue

            location = cells[2].get_text(" ", strip=True).lower()
            score = sum(1 for word in address_words if word in location)

            if score > best_score:
                best_score = score
                best_selection = selection

        if best_score <= 1 or best_selection is None:
            return None

        cells = best_selection.find_all("td")

        if len(cells) < 3:
            return None

        name = cells[1].get_text(" ", strip=True)
        link = cells[1].find("a", href=True)

        if link is None:
            return None

        rcdb_url = urljoin(RCDB_BASE, link["href"])
        location = cells[2].get_text(" ", strip=True)

        status = None
        if len(cells) > 3:
            status = cleaner(cells[3].get_text(" ", strip=True))

        opened = closed = None
        if len(cells) > 4:
            opened, closed = get_year_from_time_cell(cells[4])

        park_id = AddRCDBPark(
            name,
            location,
            status,
            rcdb_url,
            opened,
            closed
        )

        return park_id

    except requests.RequestException as e:
        print("RCDB park matching request failed:", e)
        return None

    except (IndexError, AttributeError, TypeError) as e:
        print("RCDB park matching failed:", e)
        return None


# ---------------------------------------------------------------------------
# DRDB sitemap discovery
# ---------------------------------------------------------------------------

def darkridelistings(pagenum, kinds=("rides",)):
    """
    Retained for compatibility with the original script.
    Returns discovered ride URLs rather than scraping immediately.
    """
    sitemap_url = urljoin(
        DRDB_BASE,
        f"job_listing-sitemap{pagenum}.xml"
    )

    response = requests_session.get(
        sitemap_url,
        timeout=REQUEST_TIMEOUT
    )
    response.raise_for_status()

    discovered = set()
    soup = BeautifulSoup(response.text, "xml")

    for entry in soup.find_all("url"):
        loc_tag = entry.find("loc")

        if not loc_tag:
            continue

        loc = normalise_drdb_url(loc_tag.get_text(strip=True))
        path_parts = urlsplit(loc).path.strip("/").split("/")
        kind = path_parts[0] if path_parts else ""

        if kind in kinds:
            discovered.add(loc)

    return discovered


def darkrideparklistings(pagenum, kinds=("park",)):
    sitemap_url = urljoin(
        DRDB_BASE,
        f"job_listing-sitemap{pagenum}.xml"
    )

    response = requests_session.get(
        sitemap_url,
        timeout=REQUEST_TIMEOUT
    )
    response.raise_for_status()

    discovered = set()
    soup = BeautifulSoup(response.text, "xml")

    for entry in soup.find_all("url"):
        loc_tag = entry.find("loc")

        if not loc_tag:
            continue

        loc = normalise_drdb_url(loc_tag.get_text(strip=True))
        path_parts = urlsplit(loc).path.strip("/").split("/")
        kind = path_parts[0] if path_parts else ""

        if kind in kinds:
            discovered.add(loc)

    return discovered


def discover_sitemap_rides():
    """
    Collect ride URLs from all configured numbered DRDB sitemap files.
    """
    discovered = set()

    for page_number in range(SITEMAP_FIRST, SITEMAP_LAST + 1):
        print(f"Checking DRDB sitemap {page_number}...")

        try:
            page_urls = darkridelistings(page_number)
            discovered.update(page_urls)

            print(
                f"  Found {len(page_urls)} ride URLs "
                f"({len(discovered)} unique across sitemaps)"
            )

        except requests.RequestException as e:
            print(
                f"  Could not read sitemap {page_number}: {e}"
            )

    return discovered


# ---------------------------------------------------------------------------
# DRDB archive discovery
# ---------------------------------------------------------------------------

def get_next_archive_page(soup, current_url):
    """
    Find the next page in a WordPress-style archive.

    Supports common WordPress pagination markup:
      - a.next.page-numbers
      - a[rel=next]
      - a link whose visible text is Next / Older
    """
    next_link = soup.select_one("a.next.page-numbers")

    if next_link is None:
        next_link = soup.find("a", rel=lambda value: (
            value and "next" in value
        ))

    if next_link is None:
        for link in soup.find_all("a", href=True):
            label = link.get_text(" ", strip=True).lower()

            if label in ("next", "next page", "older posts", "older"):
                next_link = link
                break

    if next_link and next_link.get("href"):
        next_url = urljoin(current_url, next_link["href"])

        # Only follow pagination within the DRDB site.
        next_parts = urlsplit(next_url)
        base_parts = urlsplit(DRDB_BASE)

        if next_parts.netloc.lower() == base_parts.netloc.lower():
            return next_url

    return None


def discover_archive_rides():
    """
    Crawl DRDB's public /listings/ archive and collect links to /rides/.

    The archive is a second discovery source alongside the XML sitemaps.
    URLs are stored in a set so repeated links across archive pages are
    collected only once.
    """
    current_url = DRDB_ARCHIVE_URL

    discovered = set()
    visited_pages = set()

    while current_url and current_url not in visited_pages:
        visited_pages.add(current_url)

        try:
            response = requests_session.get(
                current_url,
                timeout=REQUEST_TIMEOUT
            )
            response.raise_for_status()

            soup = BeautifulSoup(response.text, "lxml")

            page_count_before = len(discovered)

            for link in soup.find_all("a", href=True):
                candidate = urljoin(current_url, link["href"])
                parts = urlsplit(candidate)

                if parts.netloc.lower() not in (
                    "darkridedatabase.com",
                    "www.darkridedatabase.com"
                ):
                    continue

                # Only collect individual ride pages.
                if not parts.path.startswith("/rides/"):
                    continue

                # Exclude query strings/fragments and normalise trailing slash.
                discovered.add(normalise_drdb_url(candidate))

            new_on_page = len(discovered) - page_count_before

            print(
                f"Archive page {len(visited_pages)}: {current_url} | "
                f"{new_on_page} new rides | "
                f"{len(discovered)} unique archive rides"
            )

            next_url = get_next_archive_page(soup, current_url)

            if next_url in visited_pages:
                break

            current_url = next_url

        except requests.RequestException as e:
            print("Archive request failed:", current_url, e)
            break

    print("\nArchive discovery complete.")
    print("Archive pages visited:", len(visited_pages))
    print("Unique archive ride URLs:", len(discovered))

    return discovered


# ---------------------------------------------------------------------------
# DRDB ride page scraper
# ---------------------------------------------------------------------------

def darkridepage(page):
    try:
        page = normalise_drdb_url(page)

        response = requests_session.get(
            page,
            timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "lxml")

        title = soup.find("h1")

        if title is None:
            print("Missing ride heading:", page)
            return False

        name = title.get_text(" ", strip=True)

        # Extract the General info list.
        info = {}

        heading = soup.find(
            "h5",
            string=re.compile(r"General info", re.IGNORECASE)
        )

        if heading:
            for li in heading.find_all_next("li"):
                if li.find_previous("h5") != heading:
                    break

                parts = list(li.stripped_strings)

                if len(parts) >= 2:
                    info[parts[0].lower()] = " ".join(parts[1:])

        ride_type = info.get("type")
        status = info.get("status")
        opened = info.get("opened")
        closed = next(
            (value for key, value in info.items() if "clos" in key),
            None
        )

        # Find the associated park.
        park_heading = soup.find(
            "h5",
            string=re.compile(r"^\s*Park\s*$", re.IGNORECASE)
        )

        if park_heading is None:
            print("No park heading:", page)
            return False

        park_object = park_heading.find_next("a", href=True)

        if park_object is None:
            print("No park link:", page)
            return False

        park_name = park_object.get_text(" ", strip=True)
        park_url = normalise_drdb_url(
            urljoin(page, park_object["href"])
        )

        conn = get_connection()

        try:
            row = conn.execute(
                "SELECT ParkID FROM Park WHERE DRDBURL = ?",
                (park_url,)
            ).fetchone()
        finally:
            conn.close()

        # If the park is not registered, scrape its page and try again.
        if row is None:
            print("Park not registered; scraping:", park_name)

            darkrideparkpage(park_url)

            conn = get_connection()

            try:
                row = conn.execute(
                    "SELECT ParkID FROM Park WHERE DRDBURL = ?",
                    (park_url,)
                ).fetchone()
            finally:
                conn.close()

        if row is None:
            print(
                "UNMATCHED RIDE:",
                name,
                "| PARK:",
                park_name,
                "| PARK URL:",
                park_url,
                "| RIDE URL:",
                page
            )
            return False

        addDarkRide(
            page,
            name,
            ride_type,
            opened,
            closed,
            status,
            row[0]
        )

        print("Added/updated:", name, "|", park_name)
        return True

    except requests.RequestException as e:
        print("Ride request failed:", page, e)
        return False

    except Exception as e:
        logging.exception("Error scraping ride %s: %s", page, e)
        return False


# ---------------------------------------------------------------------------
# DRDB park page scraper
# ---------------------------------------------------------------------------

def darkrideparkpage(url):
    url = normalise_drdb_url(url)

    try:
        response = requests_session.get(
            url,
            timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "lxml")

        title = soup.find("h1")

        if title is None:
            print("Missing park heading:", url)
            return False

        name = title.get_text(" ", strip=True)

        info = {}

        heading = soup.find(
            "h5",
            string=re.compile("General info", re.IGNORECASE)
        )

        if heading:
            for element in heading.next_elements:
                if getattr(element, "name", None) == "h5":
                    break

                if getattr(element, "name", None) == "li":
                    parts = list(element.stripped_strings)

                    if len(parts) >= 2:
                        info[parts[0].lower()] = " ".join(parts[1:])

        operator = info.get("operator")
        status = info.get("status")
        opened = info.get("opened")
        closed = next(
            (value for key, value in info.items() if "clos" in key),
            None
        )

        # Extract location/address information.
        address_words = []
        location_heading = soup.find(
            "h5",
            string=re.compile("Location", re.IGNORECASE)
        )

        if location_heading:
            location_element = location_heading.find_next(
                ["li", "p", "div"]
            )

            if location_element:
                address_text = location_element.get_text(
                    " ",
                    strip=True
                )
                address_text = address_text.lower().replace(",", " ")
                address_words = [
                    word for word in address_text.split()
                    if len(word) > 1
                ]

        # Try to associate the DRDB park with an existing RCDB park.
        matched_park_id = None

        if address_words:
            matched_park_id = checkduplicates(name, address_words)

        if matched_park_id:
            updateDRDBPark(url, operator, matched_park_id)
            print("Linked DRDB park to existing RCDB park:", name)
        else:
            park_id = AddDRDB(
                name,
                " ".join(address_words) or "Unknown",
                status,
                url,
                opened,
                closed,
                operator
            )
            print("Added/updated DRDB park:", name, "| ID:", park_id)

        return True

    except requests.RequestException as e:
        print("Park request failed:", url, e)
        return False

    except Exception as e:
        logging.exception("Error scraping park %s: %s", url, e)
        return False


# ---------------------------------------------------------------------------
# RCDB coaster and park scraping
# ---------------------------------------------------------------------------

def coasterspage(page):
    try:
        response = requests_session.get(
            f"{RCDB_BASE}/r.htm",
            params={"page": page, "ot": 2},
            timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()

        soup = BeautifulSoup(
            response.text,
            "lxml",
            parse_only=SoupStrainer(["tr"])
        )

        rows = soup.find_all("tr")[4:]

        for selection in rows:
            try:
                cells = selection.find_all("td")

                if len(cells) < 3:
                    continue

                name = cells[1].get_text(" ", strip=True)
                coaster_link = cells[1].find("a", href=True)

                if coaster_link is None:
                    continue

                url = urljoin(RCDB_BASE, coaster_link["href"])

                park_link = cells[2].find("a", href=True)

                if park_link is None:
                    continue

                park_url = urljoin(RCDB_BASE, park_link["href"])

                ride_type = cleaner(cells[3].get_text(" ", strip=True)) \
                    if len(cells) > 3 else None

                design = cleaner(cells[4].get_text(" ", strip=True)) \
                    if len(cells) > 4 else None

                status = cleaner(cells[5].get_text(" ", strip=True)) \
                    if len(cells) > 5 else None

                opened, closed = get_year_from_time_cell(cells[6]) \
                    if len(cells) > 6 else (None, None)

                conn = get_connection()

                try:
                    row = conn.execute(
                        "SELECT ParkID FROM Park WHERE RCDBURL = ?",
                        (park_url,)
                    ).fetchone()
                finally:
                    conn.close()

                if row is None:
                    continue

                addCoaster(
                    url,
                    name,
                    opened,
                    closed,
                    design,
                    ride_type,
                    status,
                    row[0]
                )

            except Exception as e:
                print("Error processing coaster row:", e)

    except requests.RequestException as e:
        print("RCDB coaster page request failed:", page, e)


def parkspage(page):
    try:
        response = requests_session.get(
            f"{RCDB_BASE}/r.htm",
            params={"page": page, "ot": 3},
            timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()

        soup = BeautifulSoup(
            response.text,
            "lxml",
            parse_only=SoupStrainer(["tr"])
        )

        rows = soup.find_all("tr")[4:]

        for selection in rows:
            try:
                cells = selection.find_all("td")

                if len(cells) < 3:
                    continue

                name = cells[1].get_text(" ", strip=True)
                park_link = cells[1].find("a", href=True)

                if park_link is None:
                    continue

                url = urljoin(RCDB_BASE, park_link["href"])
                location = cells[2].get_text(" ", strip=True)

                status = cleaner(cells[3].get_text(" ", strip=True)) \
                    if len(cells) > 3 else None

                opened, closed = get_year_from_time_cell(cells[4]) \
                    if len(cells) > 4 else (None, None)

                AddRCDBPark(
                    name,
                    location,
                    status,
                    url,
                    opened,
                    closed
                )

            except Exception as e:
                print("Error processing park row:", e)

    except requests.RequestException as e:
        print("RCDB park page request failed:", page, e)


# ---------------------------------------------------------------------------
# Main DRDB update process
# ---------------------------------------------------------------------------

def update_dark_rides():
    """
    Discover rides from both the numbered XML sitemaps and the public
    listings archive, then scrape each unique ride URL once.
    """
    print("\n========== DRDB RIDE DISCOVERY ==========\n")

    sitemap_rides = discover_sitemap_rides()

    print("\nSitemap discovery complete.")
    print("Unique sitemap ride URLs:", len(sitemap_rides))

    archive_rides = discover_archive_rides()

    print("\n========== COMBINING RIDE URLS ==========\n")

    all_rides = sitemap_rides | archive_rides

    print("Sitemap rides:", len(sitemap_rides))
    print("Archive rides:", len(archive_rides))
    print("Combined unique ride URLs:", len(all_rides))

    print("\n========== SCRAPING RIDES ==========\n")

    successful = 0
    failed = 0

    for index, ride_url in enumerate(sorted(all_rides), start=1):
        print(f"\n[{index}/{len(all_rides)}] {ride_url}")

        if darkridepage(ride_url):
            successful += 1
        else:
            failed += 1

    print("\n========== RIDE UPDATE COMPLETE ==========\n")
    print("Discovered:", len(all_rides))
    print("Successful:", successful)
    print("Failed/unmatched:", failed)


# ---------------------------------------------------------------------------
# Script entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    createDatabaseandTables()
    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT DarkRideURL FROM DarkRide WHERE DarkRideType = ?",
        ("Rollercoaster",)
    ).fetchall()
    for item in row:
        conn.execute("DELETE FROM DarkRide WHERE DarkRideURL = ?", (item[0],))
    conn.commit()
    conn.close()
    # To update RCDB coaster and park data as well, uncomment and configure
    # the loops below. These are deliberately not run by the DRDB updater.
    #
    # for page in range(0, YOUR_COASTER_PAGE_COUNT):
    #     coasterspage(page)
    #
    # for page in range(0, YOUR_PARK_PAGE_COUNT):
    #     parkspage(page)
