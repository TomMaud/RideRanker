from django.db import connection

def check_database():
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT
                current_database(),
                current_schema(),
                current_setting('search_path'),
                current_user
        """)
        print("DATABASE DIAGNOSTIC:", cursor.fetchone())

        cursor.execute("""
            SELECT
                to_regclass('public."Posts"'),
                to_regclass('"Posts"')
        """)
        print("POSTS TABLE DIAGNOSTIC:", cursor.fetchone())