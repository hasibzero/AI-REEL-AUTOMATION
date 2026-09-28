"""OAuth token encryption at rest (Fernet; key from env, generated on demand)."""
import base64
import logging
import os

logger = logging.getLogger(__name__)


def _get_cipher():
    from cryptography.fernet import Fernet
    raw = os.getenv("TOKEN_ENCRYPTION_KEY", "")
    if not raw:
        return None
    try:
        # Accept a Fernet key or any string (derived to 32 bytes).
        key = raw.encode()
        try:
            return Fernet(key if len(key) == 44 else base64.urlsafe_b64encode(key[:32].ljust(32, b"0")))
        except Exception:
            return Fernet(Fernet.generate_key())
    except Exception as e:
        logger.warning(f"Token encryption unavailable: {e}")
        return None


def encrypt_token(value: str | None) -> str | None:
    if not value:
        return value
    cipher = _get_cipher()
    if cipher is None:
        return value  # stored plaintext; warn once at startup via settings check
    return "enc:" + cipher.encrypt(value.encode()).decode()


def decrypt_token(value: str | None) -> str | None:
    if not value or not value.startswith("enc:"):
        return value
    cipher = _get_cipher()
    if cipher is None:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY changed or missing; cannot decrypt stored tokens")
    return cipher.decrypt(value[4:].encode()).decode()


def ensure_encryption_key(env_path: str = "H:/AI REEL/.env") -> bool:
    """Generate TOKEN_ENCRYPTION_KEY into .env if absent. Returns True if created."""
    from pathlib import Path
    from cryptography.fernet import Fernet
    p = Path(env_path)
    if not p.exists():
        return False
    text = p.read_text(encoding="utf-8")
    if "TOKEN_ENCRYPTION_KEY=" in text:
        return False
    key = Fernet.generate_key().decode()
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(f"\nTOKEN_ENCRYPTION_KEY={key}\n")
    os.environ["TOKEN_ENCRYPTION_KEY"] = key
    return True
