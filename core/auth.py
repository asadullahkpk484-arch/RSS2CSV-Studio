from datetime import datetime
import hashlib
import os
import sqlite3

DB_PATH = os.path.join("database", "users.db")

def get_connection():
    os.makedirs("database", exist_ok=True)
    return sqlite3.connect(DB_PATH, check_same_thread=False)

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS scrape_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_email TEXT NOT NULL,
            domain TEXT NOT NULL,
            source_type TEXT NOT NULL,
            articles_count INTEGER NOT NULL,
            time_taken REAL NOT NULL,
            scraped_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()

def register_user(full_name: str, email: str, password: str) -> tuple[bool, str]:
    init_db()
    email = email.strip().lower()
    if not full_name.strip() or not email or len(password) < 4:
        return (
            False,
            "Please fill all fields (password must be at least 4 characters).",
        )

    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO users (full_name, email, password_hash, created_at) VALUES"
            " (?, ?, ?, ?)",
            (
                full_name.strip(),
                email,
                hash_password(password),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()
        return True, "Account created successfully! Please log in."
    except sqlite3.IntegrityError:
        return False, "This email is already registered."
    finally:
        conn.close()

def login_user(email: str, password: str) -> tuple[bool, dict | str]:
    init_db()
    email = email.strip().lower()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT full_name, email, password_hash FROM users WHERE email = ?",
        (email,),
    )
    row = cursor.fetchone()
    conn.close()

    if row and row[2] == hash_password(password):
        return True, {"full_name": row[0], "email": row[1]}
    return False, "Invalid email or password."

def save_scrape_history(
    user_email: str,
    domain: str,
    source_type: str,
    articles_count: int,
    time_taken: float,
):
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO scrape_history (user_email, domain, source_type,"
        " articles_count, time_taken, scraped_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            user_email,
            domain,
            source_type,
            articles_count,
            round(time_taken, 2),
            datetime.now().strftime("%b %d, %I:%M %p"),
        ),
    )
    conn.commit()
    conn.close()

def get_user_history(user_email: str, limit: int = 8) -> list[dict]:
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT domain, source_type, articles_count, time_taken, scraped_at FROM"
        " scrape_history WHERE user_email = ? ORDER BY id DESC LIMIT ?",
        (user_email, limit),
    )
    rows = cursor.fetchall()
    conn.close()
    return [
        {
            "domain": r[0],
            "source_type": r[1],
            "articles_count": r[2],
            "time_taken": r[3],
            "scraped_at": r[4],
        }
        for r in rows
    ]
def get_user_history(user_email: str, limit: int = 8) -> list[dict]:
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT domain, source_type, articles_count, time_taken, scraped_at FROM"
        " scrape_history WHERE user_email = ? ORDER BY id DESC LIMIT ?",
        (user_email, limit),
    )
    rows = cursor.fetchall()
    conn.close()
    return [
        {
            "domain": r[0],
            "source_type": r[1],
            "articles_count": r[2],
            "time_taken": r[3],
            "scraped_at": r[4],
        }
        for r in rows
    ]
