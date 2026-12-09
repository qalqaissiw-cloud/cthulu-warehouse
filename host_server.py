"""Background uvicorn host for LAN warehouse mode (HTTPS + PQ-capable groups)."""

from __future__ import annotations

import socket
import ssl
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

DEFAULT_PORT = 8787

_server = None
_thread: threading.Thread | None = None
_port = DEFAULT_PORT
_https = True
_pq_ready = False


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _tls_dir() -> Path:
    from db_store import data_dir

    path = data_dir() / "tls"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cert_paths() -> tuple[Path, Path]:
    d = _tls_dir()
    return d / "lan-cert.pem", d / "lan-key.pem"


def _san_ips() -> list[str]:
    ips = {"127.0.0.1"}
    try:
        ips.add(lan_ip())
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not str(ip).startswith("127."):
                ips.add(str(ip))
    except Exception:
        pass
    return sorted(ips, key=lambda x: (x != "127.0.0.1", x))


def ensure_tls_files(*, force: bool = False) -> tuple[Path, Path]:
    """Create a LAN self-signed cert with IP SANs if missing (or force refresh)."""
    cert, key = _cert_paths()
    if cert.exists() and key.exists() and not force:
        try:
            ip = lan_ip()
            probe = subprocess.run(
                ["openssl", "x509", "-in", str(cert), "-noout", "-text"],
                capture_output=True,
                text=True,
                check=False,
            )
            if ip and ip != "127.0.0.1" and ip not in (probe.stdout or ""):
                force = True
            else:
                return cert, key
        except Exception:
            return cert, key
    if not force and cert.exists() and key.exists():
        return cert, key

    san = ",".join(
        ["DNS:localhost", "DNS:*.local"] + [f"IP:{ip}" for ip in _san_ips()]
    )
    cfg = _tls_dir() / "openssl-san.cnf"
    cfg.write_text(
        "\n".join(
            [
                "[req]",
                "default_bits = 2048",
                "prompt = no",
                "default_md = sha256",
                "distinguished_name = dn",
                "x509_extensions = v3_req",
                "[dn]",
                "CN = CUTHULU LAN",
                "O = CUTHULU Warehouse",
                "[v3_req]",
                "basicConstraints = CA:FALSE",
                "keyUsage = digitalSignature, keyEncipherment",
                "extendedKeyUsage = serverAuth",
                f"subjectAltName = {san}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "825",
            "-config",
            str(cfg),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        key.chmod(0o600)
        cert.chmod(0o644)
    except OSError:
        pass
    return cert, key


def openssl_supports_pq() -> bool:
    """True when linked OpenSSL can do hybrid PQ key agreement (3.5+)."""
    try:
        ver = ssl.OPENSSL_VERSION_INFO
        if ver[:2] >= (3, 5):
            return True
    except Exception:
        pass
    try:
        out = subprocess.run(
            ["openssl", "list", "-public-key-methods"],
            capture_output=True,
            text=True,
            check=False,
        )
        blob = (out.stdout or "") + (out.stderr or "")
        return "ML-KEM" in blob or "X25519MLKEM768" in blob
    except Exception:
        return False


def build_ssl_context() -> ssl.SSLContext:
    """TLS server context. OpenSSL 3.5+ defaults negotiate X25519MLKEM768 when clients offer it."""
    global _pq_ready
    cert, key = ensure_tls_files()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(cert), str(key))
    _pq_ready = openssl_supports_pq()
    return ctx


def is_running() -> bool:
    return _thread is not None and _thread.is_alive()


def status() -> dict[str, Any]:
    ip = lan_ip()
    scheme = "https" if _https else "http"
    return {
        "running": is_running(),
        "port": _port,
        "https": _https,
        "url": f"{scheme}://{ip}:{_port}",
        "local_url": f"{scheme}://127.0.0.1:{_port}",
        "ip": ip,
        "pq_ready": _pq_ready or openssl_supports_pq(),
        "pq_groups": "X25519MLKEM768 when client + OpenSSL 3.5+ support it",
        "cert": str(_cert_paths()[0]),
    }


def start(port: int = DEFAULT_PORT) -> dict[str, Any]:
    global _server, _thread, _port, _https, _pq_ready
    if is_running():
        return status()
    _port = port
    import uvicorn
    from server.main import create_app

    app = create_app()
    cert, key = ensure_tls_files()
    _https = True
    _pq_ready = openssl_supports_pq()

    def pq_factory(
        _config: Any, default_factory: Callable[[], ssl.SSLContext]
    ) -> ssl.SSLContext:
        try:
            return build_ssl_context()
        except Exception:
            ctx = default_factory()
            return ctx

    config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=port,
        log_level="warning",
        ssl_certfile=str(cert),
        ssl_keyfile=str(key),
        ssl_context_factory=pq_factory,
    )
    _server = uvicorn.Server(config)

    def run() -> None:
        _server.run()

    _thread = threading.Thread(target=run, name="cthulu-lan-server", daemon=True)
    _thread.start()
    return status()


def stop() -> None:
    global _server, _thread
    if _server is not None:
        _server.should_exit = True
    _server = None
    _thread = None
