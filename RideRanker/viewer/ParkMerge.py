import sqlite3
from dotenv import load_dotenv
import os


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

load_dotenv()

db = os.getenv("db")

import re
import sqlite3
import sys

from rapidfuzz import fuzz  # pip install rapidfuzz


def _words(text):
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def find_candidates(threshold=85):
    """Pair each park that only came from the Dark Ride DB with the most likely
    park that only came from RCDB. Returns a list of dicts, best matches first."""
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rc = conn.execute("SELECT ParkID, ParkName, ParkLocation FROM Park "
                      "WHERE RCDBURL IS NOT NULL AND DRDBURL IS NULL").fetchall()
    dr = conn.execute("SELECT ParkID, ParkName, ParkLocation FROM Park "
                      "WHERE DRDBURL IS NOT NULL AND RCDBURL IS NULL").fetchall()
    conn.close()

    candidates = []
    for d in dr:
        d_words = _words(d["ParkLocation"])
        best = None
        for r in rc:
            score = fuzz.WRatio(d["ParkName"], r["ParkName"])
            if score < threshold:
                continue
            shared = len(d_words & _words(r["ParkLocation"]))
            if best is None or (shared, score) > (best["shared"], best["score"]):
                best = {"keep_id": r["ParkID"], "keep_name": r["ParkName"], "keep_loc": r["ParkLocation"],
                        "drop_id": d["ParkID"], "drop_name": d["ParkName"], "drop_loc": d["ParkLocation"],
                        "score": score, "shared": shared}
        if best:
            candidates.append(best)
    return sorted(candidates, key=lambda c: (-c["shared"], -c["score"]))


def merge_parks(keep_id, drop_id):
    """Fold the drop_id park into keep_id: move its coasters and dark rides across,
    copy over any URL/operator the keeper is missing, then delete the duplicate."""
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        drop = conn.execute("SELECT RCDBURL, DRDBURL, Operator, ParkOpened, ParkClosed "
                            "FROM Park WHERE ParkID = ?", (drop_id,)).fetchone()
        conn.execute("UPDATE Coaster SET CoasterParkID = ? WHERE CoasterParkID = ?", (keep_id, drop_id))
        conn.execute("UPDATE DarkRide SET DarkRideParkID = ? WHERE DarkRideParkID = ?", (keep_id, drop_id))
        # Delete first, otherwise the UNIQUE URL columns would clash
        conn.execute("DELETE FROM Park WHERE ParkID = ?", (drop_id,))
        conn.execute("""UPDATE Park SET
                            RCDBURL    = COALESCE(RCDBURL, ?),
                            DRDBURL    = COALESCE(DRDBURL, ?),
                            Operator   = COALESCE(Operator, ?),
                            ParkOpened = COALESCE(ParkOpened, ?),
                            ParkClosed = COALESCE(ParkClosed, ?)
                        WHERE ParkID = ?""", (*drop, keep_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ride_counts(park_id):
    conn = sqlite3.connect(db)
    coasters = conn.execute("SELECT COUNT(*) FROM Coaster WHERE CoasterParkID = ?", (park_id,)).fetchone()[0]
    darkrides = conn.execute("SELECT COUNT(*) FROM DarkRide WHERE DarkRideParkID = ?", (park_id,)).fetchone()[0]
    conn.close()
    return coasters, darkrides


def main():
    candidates = find_candidates()
    print(f"{len(candidates)} possible duplicates\n")
    merged = 0
    for n, c in enumerate(candidates, 1):
        kc, kd = _ride_counts(c["keep_id"])
        dc, dd = _ride_counts(c["drop_id"])
        print(f"[{n}/{len(candidates)}] name score {c['score']:.0f}, shared location words {c['shared']}")
        print(f"  RCDB: {c['keep_name']} ({c['keep_loc']}) - {kc} coasters, {kd} dark rides")
        print(f"  DRDB: {c['drop_name']} ({c['drop_loc']}) - {dc} coasters, {dd} dark rides")
        while True:
            answer = input("  Merge these into one park? [y/n/q] ").strip().lower()
            if answer in ("y", "n", "q",""):
                break
        if answer == "q":
            break
        if answer == "":
            merge_parks(c["keep_id"], c["drop_id"])
            merged += 1
            print(f"  Merged: {kc + dc} coasters, {kd + dd} dark rides now on '{c['keep_name']}'")
        print()
    print(f"Merged {merged} parks")


if __name__ == "__main__":
    main()