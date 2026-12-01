"""MariaDB connection setup with an optional SSH-forwarded tunnel."""

import atexit
import os
import threading
from pathlib import Path

import mariadb
from dotenv import load_dotenv
from sshtunnel import SSHTunnelForwarder


ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(ENV_FILE, override=False)

_tunnel = None
_tunnel_lock = threading.Lock()


def _configured_value(*names, default=None):
    """Return the first non-empty setting, supporting the teacher's SSH names."""
    for name in names:
        if name is None:
            continue
        value = os.getenv(name, "").strip()
        if value:
            return value
    return default


def _as_port(name, default, allow_zero=False, alias=None):
    try:
        value = _configured_value(name, alias, default=str(default))
        port = int(value)
    except ValueError as error:
        raise RuntimeError(f"{name} must be an integer") from error
    minimum = 0 if allow_zero else 1
    if not minimum <= port <= 65535:
        raise RuntimeError(f"{name} must be between {minimum} and 65535")
    return port


def _ssh_tunnel_enabled():
    configured = os.getenv("SSH_TUNNEL_ENABLED")
    # Older .env files follow the teacher's SSH_HOST/SSH_USER example and do
    # not have an enable flag. Treat those explicit settings as tunnel mode.
    if configured is None or not configured.strip():
        return bool(_configured_value("SSH_HOST"))
    value = configured.strip().lower()
    if value not in {"true", "false"}:
        raise RuntimeError("SSH_TUNNEL_ENABLED must be true or false")
    return value == "true"


def _get_or_start_tunnel():
    """Start one process-wide tunnel and keep it alive for DB connections."""
    global _tunnel
    if _tunnel is not None and _tunnel.is_active:
        return _tunnel

    with _tunnel_lock:
        if _tunnel is not None and _tunnel.is_active:
            return _tunnel

        ssh_host = _configured_value("SSH_TUNNEL_HOST", "SSH_HOST", default="")
        ssh_user = _configured_value("SSH_TUNNEL_USER", "SSH_USER", default="")
        if not ssh_host or not ssh_user or "replace_with_" in ssh_host or "replace_with_" in ssh_user:
            raise RuntimeError("Set SSH_TUNNEL_HOST and SSH_TUNNEL_USER in backend/.env")

        ssh_password = _configured_value("SSH_TUNNEL_PASSWORD", "SSH_PASSWORD")
        ssh_key_file = _configured_value("SSH_TUNNEL_KEY_FILE")
        ssh_key_password = _configured_value("SSH_TUNNEL_KEY_PASSWORD")
        if not ssh_password and not ssh_key_file:
            raise RuntimeError("Set SSH_TUNNEL_PASSWORD or SSH_TUNNEL_KEY_FILE in backend/.env")

        if ssh_key_file:
            ssh_key_file = os.path.expanduser(ssh_key_file)

        remote_host = _configured_value(
            "SSH_TUNNEL_DB_HOST", "DB_REMOTE_HOST", default="127.0.0.1"
        )
        if not remote_host:
            raise RuntimeError("SSH_TUNNEL_DB_HOST cannot be empty")

        ssh_port = _as_port("SSH_TUNNEL_PORT", 22, alias="SSH_PORT")
        remote_port = _as_port(
            "SSH_TUNNEL_DB_PORT", 3306, alias="DB_REMOTE_PORT"
        )
        local_port = _as_port("SSH_TUNNEL_LOCAL_PORT", 3307, allow_zero=True)

        try:
            tunnel = SSHTunnelForwarder(
                (ssh_host, ssh_port),
                ssh_username=ssh_user,
                ssh_password=ssh_password,
                ssh_pkey=ssh_key_file,
                ssh_private_key_password=ssh_key_password,
                remote_bind_address=(remote_host, remote_port),
                local_bind_address=("127.0.0.1", local_port),
                allow_agent=False,
                set_keepalive=10,
            )
            tunnel.start()
        except Exception as error:
            raise RuntimeError(
                "Could not start the SSH tunnel. Check its host, port, username, "
                "authentication setting, and Turing network access."
            ) from error

        _tunnel = tunnel
        return _tunnel


def _close_tunnel():
    global _tunnel
    with _tunnel_lock:
        if _tunnel is not None:
            try:
                _tunnel.stop()
            finally:
                _tunnel = None


atexit.register(_close_tunnel)


def connect_db():
    """Connect to MariaDB directly or through the optional configured tunnel.

    Direct mode requires DB_HOST, DB_NAME, DB_USER, and DB_PASSWORD; DB_PORT
    defaults to 3306. With SSH_TUNNEL_ENABLED=true, database traffic uses the
    SSH_TUNNEL_* settings and DB_HOST/DB_PORT are ignored.
    """
    required = ("DB_NAME", "DB_USER", "DB_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if not _ssh_tunnel_enabled():
        if not os.getenv("DB_HOST"):
            missing.append("DB_HOST")
    if missing:
        raise RuntimeError("Missing database configuration: " + ", ".join(missing))

    if _ssh_tunnel_enabled():
        tunnel = _get_or_start_tunnel()
        host = "127.0.0.1"
        port = tunnel.local_bind_port
    else:
        host = os.environ["DB_HOST"]
        port = _as_port("DB_PORT", 3306)

    return mariadb.connect(
        host=host,
        port=port,
        database=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        connect_timeout=5,
    )
