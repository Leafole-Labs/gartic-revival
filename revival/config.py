import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "revival" / "static"
ENV_FILE = ROOT / ".env"


def load_env_file(path=None):
    path = Path(path or ENV_FILE)
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def private_path(path):
    resolved = Path(path).resolve()
    if any(resolved.is_relative_to(p.resolve()) for p in (STATIC, ROOT / "Web archive")):
        raise ValueError("Destino protegido")
    return resolved


@dataclass(frozen=True)
class Settings:
    db: Path
    origin: str = "http://127.0.0.1:8080"
    host: str = "127.0.0.1"
    port: int = 8080
    production: bool = False
    mailbox: Path | None = None
    trusted_proxy: str | None = None
    email_enabled: bool = False
    smtp_server: str | None = None
    smtp_port: int | None = None
    smtp_login: str | None = None
    smtp_password: str | None = None

    def __post_init__(self):
        url = urlsplit(self.origin)
        scheme = "https" if self.production else "http"
        if (url.scheme != scheme or not url.hostname or ":" in url.hostname or url.username is not None
                or url.port == 0
                or self.origin != f"{scheme}://{url.netloc}" or not 1 <= self.port <= 65535):
            raise ValueError("Origem ou porta inválida")
        if not self.production:
            if self.host not in ("127.0.0.1", "localhost", "0.0.0.0"):
                raise ValueError("Desenvolvimento requer loopback ou 0.0.0.0")
            if self.host != "0.0.0.0" and url.hostname not in ("127.0.0.1", "localhost"):
                raise ValueError("Desenvolvimento requer loopback")
        db = private_path(self.db)
        folder = private_path(self.mailbox or db.parent / "mailbox")
        if db.is_dir() or folder.is_file() or db == folder:
            raise ValueError("Conflito de caminhos de dados")
        if self.trusted_proxy is not None:
            try:
                proxy = str(ipaddress.ip_address(self.trusted_proxy.strip()))
            except ValueError as exc:
                raise ValueError("Proxy confiável inválido") from exc
            object.__setattr__(self, "trusted_proxy", proxy)
        if self.email_enabled:
            if (not isinstance(self.smtp_server, str) or not self.smtp_server.strip()
                    or not isinstance(self.smtp_login, str) or not self.smtp_login.strip()
                    or not isinstance(self.smtp_password, str) or not self.smtp_password
                    or type(self.smtp_port) is not int or not 1 <= self.smtp_port <= 65535):
                raise ValueError("Configuração de e-mail SMTP inválida")
            object.__setattr__(self, "smtp_server", self.smtp_server.strip())
            object.__setattr__(self, "smtp_login", self.smtp_login.strip())
        else:
            object.__setattr__(self, "smtp_server", None)
            object.__setattr__(self, "smtp_port", None)
            object.__setattr__(self, "smtp_login", None)
            object.__setattr__(self, "smtp_password", None)
        object.__setattr__(self, "db", db)
        object.__setattr__(self, "mailbox", folder)

    @classmethod
    def load(cls):
        load_env_file()
        env = os.getenv("REVIVAL_ENV", "development")
        if env not in ("development", "production"):
            raise ValueError("REVIVAL_ENV inválido")
        port = int(os.getenv("REVIVAL_PORT", "8080"))
        host = os.getenv("REVIVAL_HOST", "0.0.0.0")
        origin_host = "127.0.0.1" if host == "0.0.0.0" else host
        mailbox = os.getenv("REVIVAL_MAILBOX")
        trusted_proxy = os.getenv("REVIVAL_TRUSTED_PROXY") or None
        email_enabled = os.getenv("GARTIC_EMAIL", "NO").strip().upper() == "YES"
        smtp_server = smtp_login = smtp_password = None
        smtp_port = None
        if email_enabled:
            smtp_server = os.getenv("GARTIC_EMAIL_SMTP_SERVER", "").strip() or None
            smtp_login = os.getenv("GARTIC_EMAIL_SMTP_LOGIN", "").strip() or None
            smtp_password = os.getenv("GARTIC_EMAIL_SMTP_PASSWORD") or None
            raw_port = os.getenv("GARTIC_EMAIL_SMTP_PORT", "587").strip()
            try:
                smtp_port = int(raw_port)
            except ValueError as exc:
                raise ValueError("Configuração de e-mail SMTP inválida") from exc
        return cls((ROOT / os.getenv("REVIVAL_DB", "data/revival.sqlite3")).resolve(),
                   os.getenv("REVIVAL_ORIGIN", f"http://{origin_host}:{port}"),
                   host, port, env == "production", ROOT / mailbox if mailbox else None,
                   trusted_proxy, email_enabled, smtp_server, smtp_port, smtp_login, smtp_password)
