import argparse
import getpass
import sys

import psycopg
from auth import hash_password
from db import DB

p = argparse.ArgumentParser(description="Create or update an API user")
p.add_argument("username")
p.add_argument("--role", required=True, choices=["analyst", "ops_manager"])
a = p.parse_args()

password = getpass.getpass("Password (min 8 chars): ")
if len(password) < 8:
    sys.exit("Password too short")

with psycopg.connect(DB) as conn, conn.cursor() as cur:
    cur.execute("""
        INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)
        ON CONFLICT (username) DO UPDATE
        SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role
    """, (a.username, hash_password(password), a.role))

print(f"User '{a.username}' saved with role '{a.role}'")