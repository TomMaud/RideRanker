import hashlib
import random
import threading

from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import close_old_connections
from django.db.models import Count, IntegerField, Q
from django.db.models.functions import Cast
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render, get_object_or_404
from django.template.loader import render_to_string
from django.utils.functional import cached_property
from django.views.decorators.http import require_POST, require_GET

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import get_user_model
from django.db import transaction, IntegrityError
from django.shortcuts import redirect

import json

from django.contrib.auth.decorators import login_required
from django.db import connection, transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import render, redirect

from .models import UserAccount

from .models import UserAccount
from . import Tracker

from .ParkSearch import search_parks,search_coasters,search_dark_rides, get_park_rides

from datetime import datetime, timezone as dt_timezone
from urllib.parse import urlparse

from .Ridesupdater import carryoutupdate

PAGE_SIZE = 24
COUNT_CACHE_SECONDS = 300


def about(request):   return render(request, "viewer/about.html")


def contact(request): return render(request, "viewer/contact.html")

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

class CachedCountPaginator(Paginator):
  """Paginator that caches COUNT(*) per filter combination.

  COUNT(*) over a few hundred thousand rows is expensive and was being run on
  every infinite-scroll request. The count is cached for a few minutes.
  """

  def __init__(self, *args, count_key='', **kwargs):
    super().__init__(*args, **kwargs)
    self._count_key = count_key

  @cached_property
  def count(self):
    return cache.get_or_set(
        f'count:{self._count_key}',
        lambda: self.object_list.count(),
        COUNT_CACHE_SECONDS,
    )


def _count_key(prefix, *parts):
  raw = '|'.join(str(p) for p in parts)
  return f'{prefix}:{hashlib.md5(raw.encode()).hexdigest()}'

# --------------------------------------------------------------------------
# Views
# --------------------------------------------------------------------------

def index(request):
  return render(request, 'viewer/index.html')



@login_required
def rideranking(request):
    # Find the legacy AccountID associated with this Django user.
    try:
        account_id = request.user.tracker_account.account_id
    except UserAccount.DoesNotExist:
        return HttpResponseForbidden(
            "Your account is not linked to a ride-tracking account."
        )

    if request.method == "POST":
        # Read the ranked items submitted by the form.
        try:
            submitted_items = json.loads(
                request.POST.get("ranked_items", "[]")
            )
        except (json.JSONDecodeError, TypeError):
            return HttpResponseBadRequest("Invalid ranking data.")

        if not isinstance(submitted_items, list):
            return HttpResponseBadRequest("Invalid ranking data.")

        # Only allow coasters and dark rides.
        # Parks and any other item types are discarded.
        valid_items = []

        for item in submitted_items:
            if not isinstance(item, dict):
                continue

            item_type = item.get("type")
            item_id = item.get("id")

            if item_type not in ("coaster", "dark_ride"):
                continue

            if not isinstance(item_id, str) or not item_id:
                continue

            valid_items.append({
                "id": item_id,
                "type": item_type
            })

        # Remove duplicate entries.
        seen = set()
        unique_items = []

        for item in valid_items:
            key = (item["type"], item["id"])

            if key not in seen:
                seen.add(key)
                unique_items.append(item)

        # Check that every submitted ride exists in the database.
        coaster_ids = [
            item["id"] for item in unique_items
            if item["type"] == "coaster"
        ]

        dark_ride_ids = [
            item["id"] for item in unique_items
            if item["type"] == "dark_ride"
        ]

        with connection.cursor() as cursor:
            existing_coasters = set()
            existing_dark_rides = set()

            if coaster_ids:
                placeholders = ",".join(["%s"] * len(coaster_ids))

                cursor.execute(
                    f"""
                    SELECT "CoasterURL"
                    FROM "Coaster"
                    WHERE "CoasterURL" IN ({placeholders})
                    """,
                    coaster_ids
                )

                existing_coasters = {
                    row[0] for row in cursor.fetchall()
                }

            if dark_ride_ids:
                placeholders = ",".join(["%s"] * len(dark_ride_ids))

                cursor.execute(
                    f"""
                    SELECT "DarkRideURL"
                    FROM "DarkRide"
                    WHERE "DarkRideURL" IN ({placeholders})
                    """,
                    dark_ride_ids
                )

                existing_dark_rides = {
                    row[0] for row in cursor.fetchall()
                }

        # Keep only IDs confirmed to exist.
        unique_items = [
            item for item in unique_items
            if (
                item["type"] == "coaster"
                and item["id"] in existing_coasters
            ) or (
                item["type"] == "dark_ride"
                and item["id"] in existing_dark_rides
            )
        ]

        # Save both tables together so their placement values
        # represent one continuous ranking.
        with transaction.atomic():
            with connection.cursor() as cursor:

                cursor.execute(
                    '''DELETE FROM "CoasterRidden" WHERE "AccountID" = %s''',
                    [account_id]
                )

                cursor.execute(
                    '''DELETE FROM "DarkRideRidden" WHERE "AccountID" = %s''',
                    [account_id]
                )

                for placement, item in enumerate(unique_items, start=1):

                    if item["type"] == "coaster":
                        cursor.execute(
                            """
                            INSERT INTO "CoasterRidden"
                                ("AccountID", "CoasterURL", "Placement")
                            VALUES (%s, %s, %s)
                            """,
                            [account_id, item["id"], placement]
                        )

                    elif item["type"] == "dark_ride":
                        cursor.execute(
                            """
                            INSERT INTO "DarkRideRidden"
                                ("AccountID", "DarkRideURL", "Placement")
                            VALUES (%s, %s, %s)
                            """,
                            [account_id, item["id"], placement]
                        )

        return redirect(request.path)

    # GET: Load the user's saved rankings.
    ranked_items = []

    with connection.cursor() as cursor:

        cursor.execute(
            """
            SELECT
                c."CoasterURL",
                c."CoasterName",
                c."CoasterType",
                c."CoasterStatus",
                p."ParkName",
                r."Placement"
            FROM "CoasterRidden" r
            JOIN "Coaster" c
                ON c."CoasterURL" = r."CoasterURL"
            LEFT JOIN "Park" p
                ON p."ParkID" = c."CoasterParkID"
            WHERE r."AccountID" = %s
            """,
            [account_id]
        )

        for row in cursor.fetchall():
            ranked_items.append({
                "id": row[0],
                "name": row[1],
                "detail": row[2],
                "status": row[3],
                "park": row[4] or "",
                "type": "coaster",
                "placement": row[5]
            })

        cursor.execute(
            """
            SELECT
                d."DarkRideURL",
                d."DarkRideName",
                d."DarkRideType",
                d."DarkRideStatus",
                p."ParkName",
                r."Placement"
            FROM "DarkRideRidden" r
            JOIN "DarkRide" d
                ON d."DarkRideURL" = r."DarkRideURL"
            LEFT JOIN "Park" p
                ON p."ParkID" = d."DarkRideParkID"
            WHERE r."AccountID" = %s
            """,
            [account_id]
        )

        for row in cursor.fetchall():
            ranked_items.append({
                "id": row[0],
                "name": row[1],
                "detail": row[2],
                "status": row[3],
                "park": row[4] or "",
                "type": "dark_ride",
                "placement": row[5]
            })

    # Merge the two tables into one ordered ranking.
    ranked_items.sort(
        key=lambda item: (
            item["placement"]
            if item["placement"] is not None
            else 999999
        )
    )

    return render(
        request,
        "viewer/RideRanking.html",
        {
            "ranked_items": ranked_items
        }
    )


@require_GET
def database_search(request):
    term = request.GET.get("q", "").strip()

    if len(term) < 2:
        return JsonResponse({"results": []})

    results = []

    # Search parks
    for park in search_parks(term, limit=10):
        results.append({
            "type": "park",
            "id": str(park["ParkID"]),
            "name": park["ParkName"],
            "detail": park["ParkLocation"] or "Theme Park",
            "status": park["ParkStatus"] or ""
        })

    # Search roller coasters
    for coaster in search_coasters(term, limit=10):
        results.append({
            "type": "coaster",
            "id": str(coaster["CoasterURL"]),
            "name": coaster["CoasterName"],
            "park": coaster["ParkName"] or "",
            "detail": "Coaster",
            "status": coaster["CoasterStatus"] or ""
        })

    # Search dark rides
    for ride in search_dark_rides(term, limit=10):
        results.append({
            "type": "dark_ride",
            "id": str(ride["DarkRideURL"]),
            "name": ride["DarkRideName"],
            "park": ride["ParkName"] or "",
            "detail": "Dark Ride",
            "status": ride["DarkRideStatus"] or ""
        })

    return JsonResponse({"results": results})

@require_GET
def park_rides(request, park_id):
    """Return all rides belonging to a specific park."""

    try:
        rides = get_park_rides(park_id)

        return JsonResponse(rides)

    except Exception as e:
        return JsonResponse(
            {"error": str(e)},
            status=500
        )

User = get_user_model()


def register(request):
    if request.user.is_authenticated:
        return redirect('index')

    if request.method == 'POST':
        form = UserCreationForm(request.POST)

        if form.is_valid():
            username = form.cleaned_data['username']
            password = form.cleaned_data['password1']

            try:
                with transaction.atomic():
                    # Create the Django account.
                    user = form.save()

                    # Create the corresponding legacy tracker account.
                    account_id = Tracker.createAccounts(
                        username,
                        password
                    )

                    if account_id is None:
                        raise IntegrityError(
                            'A tracker account with this username already exists.'
                        )

                    # Link the Django account to the existing tracker tables.
                    UserAccount.objects.create(
                        user=user,
                        account_id=account_id
                    )

                login(
                    request,
                    user,
                    backend='django.contrib.auth.backends.ModelBackend'
                )

                messages.success(request, 'Your account has been created.')
                return redirect('index')

            except IntegrityError:
                messages.error(
                    request,
                    'An account with that username already exists.'
                )

    else:
        form = UserCreationForm()

    return render(
        request,
        'viewer/register.html',
        {'form': form}
    )

import logging

logger = logging.getLogger(__name__)


def update(request):
    carryoutupdate()
    return redirect('index')


def login_view(request):
    logger.info("LOGIN VIEW: entered, method=%s", request.method)

    if request.user.is_authenticated:
        logger.info("LOGIN VIEW: already authenticated")
        return redirect('index')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        logger.info("LOGIN VIEW: attempting authentication")

        from django.contrib.auth import authenticate

        try:
            user = authenticate(
                request,
                username=username,
                password=password
            )
            logger.info(
                "LOGIN VIEW: authentication completed, user_found=%s",
                user is not None
            )
        except Exception:
            logger.exception("LOGIN VIEW: AUTHENTICATION FAILED")
            raise

        if user is not None:
            try:
                login(request, user)
                logger.info("LOGIN VIEW: session login completed")
            except Exception:
                logger.exception("LOGIN VIEW: SESSION LOGIN FAILED")
                raise

            return redirect('index')

        messages.error(request, 'Invalid username or password.')

    return render(request, 'viewer/login.html')

def logout_view(request):
    if request.method == 'POST':
        logout(request)

    return redirect('index')


def _top_rides(cursor, account_id, ride_table, ridden_table, url_col, name_col, park_col, limit=5):
    allowed = {
        ("Coaster", "CoasterRidden", "CoasterURL", "CoasterName", "CoasterParkID"),
        ("DarkRide", "DarkRideRidden", "DarkRideURL", "DarkRideName", "DarkRideParkID"),
    }
    if (ride_table, ridden_table, url_col, name_col, park_col) not in allowed:
        raise ValueError("Invalid ride table configuration")
    sql = f'''SELECT x."{name_col}", p."ParkName"
        FROM "{ridden_table}" r
        JOIN "{ride_table}" x ON x."{url_col}" = r."{url_col}"
        LEFT JOIN "Park" p ON p."ParkID" = x."{park_col}"
        WHERE r."AccountID" = %s
        ORDER BY r."Placement" IS NULL, r."Placement"
        LIMIT %s'''
    cursor.execute(sql, [account_id, limit])
    top = [{"name": name, "park": park or ""} for name, park in cursor.fetchall()]
    cursor.execute(f'SELECT COUNT(*) FROM "{ridden_table}" WHERE "AccountID" = %s', [account_id])
    return top, cursor.fetchone()[0]


def _visited_parks(cursor, account_id):
    cursor.execute('''
        SELECT DISTINCT p."ParkID", p."ParkName", p."ParkLocation"
        FROM (
            SELECT c."CoasterParkID" AS "ParkID"
            FROM "CoasterRidden" r
            JOIN "Coaster" c ON c."CoasterURL" = r."CoasterURL"
            WHERE r."AccountID" = %s
            UNION
            SELECT d."DarkRideParkID" AS "ParkID"
            FROM "DarkRideRidden" r
            JOIN "DarkRide" d ON d."DarkRideURL" = r."DarkRideURL"
            WHERE r."AccountID" = %s
        ) visited
        JOIN "Park" p ON p."ParkID" = visited."ParkID"
        ORDER BY p."ParkName"
    ''', [account_id, account_id])
    return [{"id": row[0], "name": row[1], "location": row[2] or ""}
            for row in cursor.fetchall()]

@login_required
def account(request, account_name=None):
    if account_name is None:
        account_name = request.user.username

    try:
        account_link = UserAccount.objects.select_related("user").get(
            user__username=account_name
        )
    except UserAccount.DoesNotExist:
        messages.error(request, "That tracker account could not be found.")
        return redirect("index")
    if request.method == "POST":
        if account_link.user_id != request.user.id:
            return HttpResponseForbidden()
        account_link.bio = request.POST.get("bio", "").strip()[:500]
        account_link.save(update_fields=["bio"])
        return redirect(request.path)

    with connection.cursor() as cursor:
        top_coasters, coaster_count = _top_rides(
            cursor, account_link.account_id,
            "Coaster", "CoasterRidden", "CoasterURL", "CoasterName", "CoasterParkID",
        )
        top_dark_rides, dark_ride_count = _top_rides(
            cursor, account_link.account_id,
            "DarkRide", "DarkRideRidden", "DarkRideURL", "DarkRideName", "DarkRideParkID",
        )
        visited_parks = _visited_parks(cursor, account_link.account_id)


    return render(
        request,
        "viewer/account.html",
        {
            "account_user": account_link.user,
            "is_own_account": account_link.user_id == request.user.id,
            "top_coasters": top_coasters,
            "top_dark_rides": top_dark_rides,
            "coaster_count": coaster_count,
            "dark_ride_count": dark_ride_count,
            "bio": account_link.bio,
            "visited_parks": visited_parks,
            "visited_park_count": len(visited_parks),
        },
    )
