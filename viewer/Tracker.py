import time
import requests
import random
from bs4 import BeautifulSoup, SoupStrainer
import lxml
import threading
import re

from werkzeug.security import generate_password_hash, check_password_hash
from django.db import connection, IntegrityError, transaction

def createAccounts(username, password):
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO "Account" ("Username", "PasswordHash")
                VALUES (%s, %s)
                RETURNING "AccountID"
                """,
                [username, generate_password_hash(password)]
            )
            return cursor.fetchone()[0]

    except IntegrityError:
        return None


def deleteAccount(account_id):
    with connection.cursor() as cursor:
        cursor.execute(
            'DELETE FROM "Account" WHERE "AccountID" = %s',
            [account_id]
        )


def _shift_rankings(account_id, from_placement, delta):
    """
    Shift rankings across both ride types for one account.
    Uses the current Django database transaction.
    """

    for table in ("CoasterRidden", "DarkRideRidden"):
        with connection.cursor() as cursor:
            cursor.execute(
                f'''
                UPDATE "{table}"
                SET "Placement" = "Placement" + %s
                WHERE "AccountID" = %s
                  AND "Placement" >= %s
                ''',
                [delta, account_id, from_placement]
            )


def _mark(account_id, table, column, url, placement):
    # These identifiers are internal constants, never user input.
    allowed = {
        ("CoasterRidden", "CoasterURL"),
        ("DarkRideRidden", "DarkRideURL"),
    }

    if (table, column) not in allowed:
        raise ValueError("Invalid ranking table or column")

    try:
        with transaction.atomic():

            if placement is not None:
                _shift_rankings(account_id, placement, +1)

            with connection.cursor() as cursor:
                cursor.execute(
                    f'''
                    INSERT INTO "{table}"
                        ("AccountID", "{column}", "Placement")
                    VALUES (%s, %s, %s)
                    ''',
                    [account_id, url, placement]
                )

        return True

    except IntegrityError:
        return False


def _remove(account_id, table, column, url):
    allowed = {
        ("CoasterRidden", "CoasterURL"),
        ("DarkRideRidden", "DarkRideURL"),
    }

    if (table, column) not in allowed:
        raise ValueError("Invalid ranking table or column")

    with transaction.atomic():

        with connection.cursor() as cursor:
            cursor.execute(
                f'''
                DELETE FROM "{table}"
                WHERE "AccountID" = %s
                  AND "{column}" = %s
                RETURNING "Placement"
                ''',
                [account_id, url]
            )

            deleted = cursor.fetchone()

        if deleted is None:
            return False

        placement = deleted[0]

        if placement is not None:
            _shift_rankings(account_id, placement + 1, -1)

        return True


def markriddencoaster(account_id, coaster_url, rating=None):
    return _mark(
        account_id,
        "CoasterRidden",
        "CoasterURL",
        coaster_url,
        rating
    )


def removeriddencoaster(account_id, coaster_url):
    return _remove(
        account_id,
        "CoasterRidden",
        "CoasterURL",
        coaster_url
    )


def markriddenDarkride(account_id, ride_url, rating=None):
    return _mark(
        account_id,
        "DarkRideRidden",
        "DarkRideURL",
        ride_url,
        rating
    )


def removeriddenDarkride(account_id, ride_url):
    return _remove(
        account_id,
        "DarkRideRidden",
        "DarkRideURL",
        ride_url
    )


def updateDarkRiderating(account_id, ride_url, Placement):
    with connection.cursor() as cursor:
        cursor.execute(
            '''
            UPDATE "DarkRideRidden"
            SET "Placement" = %s
            WHERE "AccountID" = %s
              AND "DarkRideURL" = %s
            ''',
            [Placement, account_id, ride_url]
        )


def updateCoasterrating(account_id, ride_url, Placement):
    with connection.cursor() as cursor:
        cursor.execute(
            '''
            UPDATE "CoasterRidden"
            SET "Placement" = %s
            WHERE "AccountID" = %s
              AND "CoasterURL" = %s
            ''',
            [Placement, account_id, ride_url]
        )


def getUsersRankings(account_id):
    rankings = []

    with connection.cursor() as cursor:

        cursor.execute(
            '''
            SELECT c."CoasterName", cr."Placement"
            FROM "CoasterRidden" cr
            JOIN "Coaster" c
              ON c."CoasterURL" = cr."CoasterURL"
            WHERE cr."AccountID" = %s
              AND cr."Placement" IS NOT NULL
            ''',
            [account_id]
        )

        for name, rank in cursor.fetchall():
            rankings.append({
                "Name": name,
                "Rank": rank
            })

        cursor.execute(
            '''
            SELECT d."DarkRideName", dr."Placement"
            FROM "DarkRideRidden" dr
            JOIN "DarkRide" d
              ON d."DarkRideURL" = dr."DarkRideURL"
            WHERE dr."AccountID" = %s
              AND dr."Placement" IS NOT NULL
            ''',
            [account_id]
        )

        for name, rank in cursor.fetchall():
            rankings.append({
                "Name": name,
                "Rank": rank
            })

    rankings.sort(key=lambda x: x["Rank"])

    return rankings
