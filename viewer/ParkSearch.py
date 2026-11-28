"""PostgreSQL-backed park and ride search helpers.

The old implementation depended on SQLite FTS5 virtual tables. This version
searches the existing Park, Coaster and DarkRide tables directly in Neon.
"""
from django.db import connection


def _terms(term):
    if not isinstance(term, str):
        return []
    return [part.strip() for part in term.split() if part.strip()]


def search_parks(term, limit=20):
    return _search_parks(term, limit)


def _search_parks(term, limit):
    terms = _terms(term)
    if not terms: return []
    where = " AND ".join(['LOWER(p."ParkName") LIKE LOWER(%s)'] * len(terms))
    params = [f"%{w}%" for w in terms]
    params.extend([term, f"{term}%", max(1, min(int(limit), 100))])
    with connection.cursor() as cursor:
        cursor.execute(f'''SELECT p."ParkID", p."ParkName", p."ParkLocation", p."ParkStatus", p."RCDBURL", p."DRDBURL"
                          FROM "Park" p WHERE {where}
                          ORDER BY CASE WHEN LOWER(p."ParkName") = LOWER(%s) THEN 0
                                        WHEN LOWER(p."ParkName") LIKE LOWER(%s) THEN 1 ELSE 2 END,
                                   p."ParkName" LIMIT %s''', params)
        cols=[c[0] for c in cursor.description]
        return [dict(zip(cols,r)) for r in cursor.fetchall()]


def search_coasters(term, limit=20):
    terms=_terms(term)
    if not terms: return []
    where=' AND '.join(['LOWER(c."CoasterName") LIKE LOWER(%s)']*len(terms))
    params=[f"%{w}%" for w in terms]
    params.extend([term, f"{term}%", max(1,min(int(limit),100))])
    with connection.cursor() as cursor:
        cursor.execute(f'''SELECT c."CoasterURL", c."CoasterName", c."CoasterOpened", c."CoasterClosed",
                                 c."CoasterDesign", c."CoasterType", c."CoasterStatus", p."ParkID", p."ParkName"
                          FROM "Coaster" c JOIN "Park" p ON p."ParkID"=c."CoasterParkID"
                          WHERE {where}
                          ORDER BY CASE WHEN LOWER(c."CoasterName")=LOWER(%s) THEN 0
                                        WHEN LOWER(c."CoasterName") LIKE LOWER(%s) THEN 1 ELSE 2 END,
                                   c."CoasterName" LIMIT %s''',params)
        cols=[c[0] for c in cursor.description]
        return [dict(zip(cols,r)) for r in cursor.fetchall()]


def search_dark_rides(term, limit=20):
    terms=_terms(term)
    if not terms: return []
    where=' AND '.join(['LOWER(d."DarkRideName") LIKE LOWER(%s)']*len(terms))
    params=[f"%{w}%" for w in terms]
    params.extend([term, f"{term}%", max(1,min(int(limit),100))])
    with connection.cursor() as cursor:
        cursor.execute(f'''SELECT d."DarkRideURL", d."DarkRideName", d."DarkRideType", d."DarkRideOpened",
                                 d."DarkRideClosed", d."DarkRideStatus", p."ParkID", p."ParkName"
                          FROM "DarkRide" d JOIN "Park" p ON p."ParkID"=d."DarkRideParkID"
                          WHERE {where}
                          ORDER BY CASE WHEN LOWER(d."DarkRideName")=LOWER(%s) THEN 0
                                        WHEN LOWER(d."DarkRideName") LIKE LOWER(%s) THEN 1 ELSE 2 END,
                                   d."DarkRideName" LIMIT %s''',params)
        cols=[c[0] for c in cursor.description]
        return [dict(zip(cols,r)) for r in cursor.fetchall()]


def get_park_rides(park_id):
    with connection.cursor() as cursor:
        cursor.execute('''SELECT "CoasterURL", "CoasterName", "CoasterOpened", "CoasterClosed",
                                 "CoasterDesign", "CoasterType", "CoasterStatus"
                          FROM "Coaster" WHERE "CoasterParkID"=%s ORDER BY "CoasterName"''',[park_id])
        coasters=[dict(zip([c[0] for c in cursor.description],r)) for r in cursor.fetchall()]
        cursor.execute('''SELECT "DarkRideURL", "DarkRideName", "DarkRideType", "DarkRideOpened",
                                 "DarkRideClosed", "DarkRideStatus"
                          FROM "DarkRide" WHERE "DarkRideParkID"=%s ORDER BY "DarkRideName"''',[park_id])
        dark_rides=[dict(zip([c[0] for c in cursor.description],r)) for r in cursor.fetchall()]
    return {"coasters":coasters,"dark_rides":dark_rides}


def get_top_darkrides():
    with connection.cursor() as cursor:
        cursor.execute('''SELECT "DarkRideURL", COUNT("DarkRideURL") AS ct FROM "DarkRideRidden"
                          GROUP BY "DarkRideURL" ORDER BY ct DESC LIMIT 5''')
        return cursor.fetchall()


def get_top_coasters():
    with connection.cursor() as cursor:
        cursor.execute('''SELECT "CoasterURL", COUNT("CoasterURL") AS ct FROM "CoasterRidden"
                          GROUP BY "CoasterURL" ORDER BY ct DESC LIMIT 5''')
        return cursor.fetchall()


def get_top_users():
    with connection.cursor() as cursor:
        cursor.execute('''SELECT "AccountID", COUNT(*) AS ct FROM "CoasterRidden"
                          GROUP BY "AccountID" ORDER BY ct DESC''')
        coasters=cursor.fetchall()
        cursor.execute('''SELECT "AccountID", COUNT(*) AS ct FROM "DarkRideRidden"
                          GROUP BY "AccountID" ORDER BY ct DESC''')
        dark_rides=cursor.fetchall()
    return {"coasters":coasters,"dark_rides":dark_rides}
