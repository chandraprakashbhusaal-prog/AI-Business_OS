
import getpass
import re

from werkzeug.security import generate_password_hash

from database import get_connection


def main():

    print("\nAI BUSINESS OS — SUPER ADMIN SETUP\n")

    full_name = input("Super Admin full name: ").strip()
    email = input("Super Admin email: ").strip().lower()

    if not full_name:
        print("Error: Full name is required.")
        return

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        print("Error: Enter a valid email address.")
        return

    password = getpass.getpass("Create password (minimum 12 characters): ")
    confirm_password = getpass.getpass("Confirm password: ")

    if len(password) < 12:
        print("Error: Password must contain at least 12 characters.")
        return

    if password != confirm_password:
        print("Error: Passwords do not match.")
        return

    try:

        password_hash = generate_password_hash(password)

        with get_connection() as connection:

            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT id
                    FROM users
                    WHERE role = 'super_admin'
                    LIMIT 1
                """)

                if cursor.fetchone():
                    print("Error: A Super Admin account already exists.")
                    return

                cursor.execute("""
                    SELECT id
                    FROM users
                    WHERE email = %s
                """, (email,))

                if cursor.fetchone():
                    print("Error: This email already belongs to an account.")
                    return

                cursor.execute("""
                    INSERT INTO users (
                        full_name,
                        email,
                        password_hash,
                        email_verified_at,
                        role,
                        account_status,
                        tenant_id,
                        approved_at
                    )
                    VALUES (
                        %s, %s, %s, NOW(),
                        'super_admin',
                        'active',
                        NULL,
                        NOW()
                    )
                    RETURNING id
                """, (
                    full_name,
                    email,
                    password_hash
                ))

                admin_id = cursor.fetchone()[0]

        print("\nSuper Admin account created successfully.")
        print(f"Account ID: {admin_id}")
        print(f"Email: {email}")
        print("Role: super_admin")

    except Exception as error:

        print(f"\nSuper Admin setup failed: {error}")


if __name__ == "__main__":
    main()
