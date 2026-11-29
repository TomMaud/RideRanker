from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.contrib.auth.backends import ModelBackend
from werkzeug.security import check_password_hash

from .models import UserAccount


User = get_user_model()


class LegacyAccountBackend(ModelBackend):

    def authenticate(self, request, username=None, password=None, **kwargs):

        if not username or not password:
            return None

        # First, try normal Django authentication.
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            user = None

        if user:
            # Normal Django accounts use Django password hashes.
            if user.has_usable_password():
                if user.check_password(password) and self.user_can_authenticate(user):
                    return user

                # Do not fall back to the old password hash for Django users.
                return None

            # An existing legacy account may have an unusable Django password.
            try:
                mapping = UserAccount.objects.get(user=user)
            except UserAccount.DoesNotExist:
                return None

            account_id = mapping.account_id

        else:
            # No Django user exists yet. Look for a legacy account.
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT "AccountID", "PasswordHash"
                    FROM public."Account"
                    WHERE "Username" = %s
                    """,
                    [username]
                )
                legacy = cursor.fetchone()

            if not legacy:
                return None

            account_id, legacy_hash = legacy

            try:
                if not check_password_hash(legacy_hash, password):
                    return None
            except (ValueError, TypeError):
                return None

            # The legacy password is valid. Create its Django user and mapping.
            with transaction.atomic():
                user, created = User.objects.get_or_create(
                    username=username,
                    defaults={'is_active': True}
                )

                if not created and user.has_usable_password():
                    if user.check_password(password):
                        return user
                    return None

                user.set_unusable_password()
                user.save()

                UserAccount.objects.get_or_create(
                    user=user,
                    defaults={'account_id': account_id}
                )

                # Check the legacy hash again below before upgrading.
                account_id = UserAccount.objects.get(user=user).account_id

        # Retrieve and verify the original legacy password hash.
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT "PasswordHash"
                FROM public."Account"
                WHERE "AccountID" = %s
                """,
                [account_id]
            )
            result = cursor.fetchone()

        if not result:
            return None

        try:
            if not check_password_hash(result[0], password):
                return None
        except (ValueError, TypeError):
            return None

        # Upgrade the password to Django's secure password format.
        user.set_password(password)
        user.save(update_fields=['password'])

        return user