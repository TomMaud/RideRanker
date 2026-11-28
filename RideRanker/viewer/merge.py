import sqlite3
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]

MAIN_DB = BASE_DIR / "PostsDatabase.db"
PARK_DB = BASE_DIR / "ParkDatabase.db"
BACKUP_DB = BASE_DIR / "PostsDatabase_backup.db"

BASE_TABLES = [
    "Park",
    "Coaster",
    "DarkRide",
    "CoasterRidden",
    "DarkRideRidden",
]


def merge_databases():
    if not MAIN_DB.exists():
        raise FileNotFoundError(MAIN_DB)

    if not PARK_DB.exists():
        raise FileNotFoundError(PARK_DB)

    # Back up the main database safely.
    with sqlite3.connect(MAIN_DB) as source:
        with sqlite3.connect(BACKUP_DB) as backup:
            source.backup(backup)

    print(f"Backup created: {BACKUP_DB}")

    conn = sqlite3.connect(MAIN_DB)

    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("ATTACH DATABASE ? AS parkdb", (str(PARK_DB),))

        # Check that the destination doesn't already contain these tables.
        for table in BASE_TABLES:
            exists = conn.execute("""
                SELECT name
                FROM main.sqlite_master
                WHERE type = 'table' AND name = ?
            """, (table,)).fetchone()

            if exists:
                raise RuntimeError(
                    f"{table} already exists in PostsDatabase.db. "
                    "Stopping to avoid overwriting data."
                )

        conn.execute("BEGIN")

        # Recreate the original table definitions.
        for table in BASE_TABLES:
            result = conn.execute("""
                SELECT sql
                FROM parkdb.sqlite_master
                WHERE type = 'table' AND name = ?
            """, (table,)).fetchone()

            if not result or not result[0]:
                raise RuntimeError(f"Could not find table definition for {table}")

            create_sql = result[0]

            # Change CREATE TABLE <original name> to CREATE TABLE main.<name>.
            create_sql = re.sub(
                r'^\s*CREATE TABLE\s+(?:IF NOT EXISTS\s+)?'
                r'(?:"[^"]+"|\[[^\]]+\]|`[^`]+`|\w+)',
                f'CREATE TABLE main."{table}"',
                create_sql,
                count=1,
                flags=re.IGNORECASE
            )

            conn.execute(create_sql)

        # Copy the records.
        for table in BASE_TABLES:
            conn.execute(
                f'INSERT INTO main."{table}" '
                f'SELECT * FROM parkdb."{table}"'
            )

            count = conn.execute(
                f'SELECT COUNT(*) FROM main."{table}"'
            ).fetchone()[0]

            print(f"Copied {table}: {count} records")

        conn.commit()
        print("\nDatabase merge completed successfully.")

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    merge_databases()