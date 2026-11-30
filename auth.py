import os
import datetime as dt

import bcrypt
import jwt
import psycopg
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from db import DB  # .env load ചെയ്യുന്നത് ഇവിടെയാണ്

SECRET = os.environ["JWT_SECRET"]   # secret ഇല്ലെങ്കിൽ ഉടനെ fail ചെയ്യും
ALGORITHM = "HS256"
TOKEN_MINUTES = 30

oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/token")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


def authenticate(username: str, password: str):
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("SELECT password_hash, role FROM users WHERE username = %s", (username,))
        row = cur.fetchone()
    if not row or not verify_password(password, row[0]):
        return None
    return {"username": username, "role": row[1]}


def create_token(user: dict) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": user["username"],
        "role": user["role"],
        "iat": now,
        "exp": now + dt.timedelta(minutes=TOKEN_MINUTES),
    }
    return jwt.encode(payload, SECRET, algorithm=ALGORITHM)


def current_user(token: str = Depends(oauth2)) -> dict:
    try:
        payload = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token",
                            headers={"WWW-Authenticate": "Bearer"})
    return {"username": payload["sub"], "role": payload["role"]}


def require_role(*roles: str):
    def checker(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, f"Requires role: {', '.join(roles)}")
        return user
    return checker