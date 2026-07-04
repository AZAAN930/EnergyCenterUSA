import hashlib
import os
import uuid
from typing import Dict, Optional

# In-memory session store mapping tokens to user info
# Formatted as: { "token": { "id": int, "username": str, "role": str } }
SESSIONS: Dict[str, dict] = {}

def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Hash password using SHA-256 with a salt."""
    if salt is None:
        salt = os.urandom(16).hex()
    hashed = hashlib.sha256((password + salt).encode("utf-8")).hexdigest()
    return f"{salt}:{hashed}"

def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password matches the stored hash."""
    try:
        salt, _ = stored_hash.split(":", 1)
        return hash_password(password, salt) == stored_hash
    except ValueError:
        return False

def create_session(user_id: int, username: str, role: str) -> str:
    """Create a new session and return the session token."""
    token = str(uuid.uuid4())
    SESSIONS[token] = {
        "id": user_id,
        "username": username,
        "role": role
    }
    return token

def get_session(token: str) -> Optional[dict]:
    """Retrieve session details for a token."""
    return SESSIONS.get(token)

def delete_session(token: str) -> bool:
    """Delete session details for a token."""
    if token in SESSIONS:
        del SESSIONS[token]
        return True
    return False
