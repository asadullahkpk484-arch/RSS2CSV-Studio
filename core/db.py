import hashlib
import os
import secrets
from dotenv import load_dotenv
import pymysql

load_dotenv()


def get_connection(use_db: bool = True):
  return pymysql.connect(
      host=os.getenv("DB_HOST"),
      port=int(os.getenv("DB_PORT", 4000)),
      user=os.getenv("DB_USER"),
      password=os.getenv("DB_PASSWORD"),
      database=os.getenv("DB_NAME", "rss2csv_db") if use_db else None,
      charset="utf8mb4",
      cursorclass=pymysql.cursors.DictCursor,
      ssl={"ssl": {}},
      autocommit=True,
  )


def init_mysql_db():
  db_name = os.getenv("DB_NAME", "rss2csv_db")
  conn = get_connection(use_db=False)
  with conn.cursor() as cur:
    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db_name}`")
  conn.close()

  conn = get_connection(use_db=True)
  with conn.cursor() as cur:
    cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INT AUTO_INCREMENT PRIMARY KEY,
                full_name VARCHAR(120) NOT NULL,
                email VARCHAR(180) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)
    cur.execute("""
            CREATE TABLE IF NOT EXISTS scrape_history (
                id INT AUTO_INCREMENT PRIMARY KEY,
                user_email VARCHAR(180) NOT NULL,
                domain VARCHAR(180) NOT NULL,
                source_type VARCHAR(60) NOT NULL,
                articles_count INT NOT NULL,
                time_taken FLOAT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_user_email (user_email)
            )
            """)
  conn.close()


def _hash_password(password: str, salt: str | None = None) -> str:
  if not salt:
    salt = secrets.token_hex(16)
  pwd_hash = hashlib.pbkdf2_hmac(
      "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
  ).hex()
  return f"{salt}${pwd_hash}"


def _verify_password(password: str, stored_hash: str) -> bool:
  try:
    salt, _ = stored_hash.split("$", 1)
    return secrets.compare_digest(_hash_password(password, salt), stored_hash)
  except Exception:
    return False


def register_user(
    full_name: str, email: str, password: str
) -> tuple[bool, str]:
  full_name = full_name.strip()
  email = email.strip().lower()
  if not full_name or not email or len(password) < 4:
    return (
        False,
        "Please enter full name, valid email, and password (min 4 chars).",
    )

  conn = get_connection()
  try:
    with conn.cursor() as cur:
      cur.execute("SELECT id FROM users WHERE email = %s", (email,))
      if cur.fetchone():
        return False, "An account with this email already exists."
      cur.execute(
          "INSERT INTO users (full_name, email, password_hash) VALUES (%s, %s,"
          " %s)",
          (full_name, email, _hash_password(password)),
      )
    return True, "Account created successfully! Please login."
  finally:
    conn.close()


def login_user(email: str, password: str) -> tuple[bool, dict | str]:
  email = email.strip().lower()
  conn = get_connection()
  try:
    with conn.cursor() as cur:
      cur.execute(
          "SELECT id, full_name, email, password_hash FROM users WHERE email ="
          " %s",
          (email,),
      )
      row = cur.fetchone()
    if not row or not _verify_password(password, row["password_hash"]):
      return False, "Invalid email or password."
    return True, {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
    }
  finally:
    conn.close()


def save_scrape_history(
    user_email: str,
    domain: str,
    source_type: str,
    articles_count: int,
    time_taken: float,
):
  if not user_email:
    return
  conn = get_connection()
  try:
    with conn.cursor() as cur:
      cur.execute(
          """
                INSERT INTO scrape_history (user_email, domain, source_type, articles_count, time_taken)
                VALUES (%s, %s, %s, %s, %s)
                """,
          (user_email, domain, source_type, articles_count, time_taken),
      )
      cur.execute(
          """
                DELETE FROM scrape_history
                WHERE user_email = %s AND id NOT IN (
                    SELECT id FROM (
                        SELECT id FROM scrape_history
                        WHERE user_email = %s
                        ORDER BY id DESC LIMIT 50
                    ) AS recent_rows
                )
                """,
          (user_email, user_email),
      )
  finally:
    conn.close()


def get_user_history(user_email: str) -> list[dict]:
  if not user_email:
    return []
  conn = get_connection()
  try:
    with conn.cursor() as cur:
      cur.execute(
          """
                SELECT id, domain, source_type, articles_count, time_taken,
                       DATE_FORMAT(created_at, '%%Y-%%m-%%d %%H:%%i') AS scraped_at
                FROM scrape_history
                WHERE user_email = %s
                ORDER BY id DESC LIMIT 50
                """,
          (user_email,),
      )
      return list(cur.fetchall())
  finally:
    conn.close()


def delete_history_item(history_id: int, user_email: str) -> bool:
  user_email = (user_email or "").strip().lower()
  if not user_email:
    return False
  conn = get_connection()
  try:
    with conn.cursor() as cur:
      affected = cur.execute(
          "DELETE FROM scrape_history WHERE id = %s AND"
          " LOWER(TRIM(user_email)) = %s",
          (int(history_id), user_email),
      )
    return affected > 0
  finally:
    conn.close()

import time

def cleanup_old_exports(exports_dir: str = "exports", max_age_seconds: int = 3600):
  if not os.path.isdir(exports_dir):
    return
  cutoff = time.time() - max_age_seconds
  for name in os.listdir(exports_dir):
    if not name.endswith(".csv"):
      continue
    path = os.path.join(exports_dir, name)
    try:
      if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
        os.remove(path)
    except OSError:
      pass

