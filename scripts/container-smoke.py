"""Verify an offline image with real HTTP, readonly containment and restart-safe state."""

import argparse
import json
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

_HTTP = r"""
import errno, os, re
from pathlib import Path
import httpx
assert os.getuid() == 1000 and "TRADIER_API_KEY" not in os.environ
assert os.environ["PORT"] == "18080"
with httpx.Client(base_url="http://127.0.0.1:18080", trust_env=False) as client:
    assert client.get("/healthz").json() == {"status": "ok"}
    for path in ("/", "/scanner", "/settings", "/diagnostics"):
        assert client.get(path).status_code == 303
    login = client.get("/login")
    token = re.search(r'name="csrf" value="([^"]+)"', login.text)[1]
    client.headers["Cookie"] = login.headers["set-cookie"].split(";")[0]
    result = client.post("/login", data={"csrf": token, "password": "synthetic-container-password"})
    assert result.status_code == 303
    assert "Secure" in result.headers["set-cookie"] and "HttpOnly" in result.headers["set-cookie"]
    client.headers["Cookie"] = result.headers["set-cookie"].split(";")[0]
    page = client.get("/")
    assert "not configured" in page.text
    diagnostics = client.get("/diagnostics")
    assert "disabled" in diagnostics.text and "paused" in diagnostics.text
    if create:
        token = re.search(r'name="csrf" value="([^"]+)"', page.text)[1]
        result = client.post("/positions", data={
            "csrf": token, "symbol": "SPY", "contract": "SPY270319C00098000",
            "side": "call", "strike": "98", "expiry": "2027-03-19",
            "quantity": "1", "entry_cost": "10", "enabled": "true",
        })
        assert result.status_code == 303
    assert "SPY270319C00098000" in client.get("/").text
    assert client.get("/readyz").status_code == 200
try:
    Path("/app/swings-forbidden-write").write_text("synthetic")
except OSError as error:
    assert error.errno in {errno.EROFS, errno.EACCES}
else:
    raise AssertionError("Container root unexpectedly writable")
Path("/tmp/swings-smoke").write_text("synthetic")
assert not Path("/app/tests").exists() and not Path("/app/.env").exists()
assert not Path("/app/.git").exists() and not Path("/app/.copilot-tracking").exists()
servers = 0
for command_file in Path("/proc").glob("[0-9]*/cmdline"):
    try:
        command = command_file.read_bytes().replace(b"\0", b" ")
    except FileNotFoundError:
        continue
    servers += b"/app/.venv/bin/swings serve" in command
assert servers == 1
"""


def _docker(*arguments: str, stdin: str | None = None) -> str:
    try:
        result = subprocess.run(
            ["docker", *arguments],
            input=stdin,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as error:
        error.add_note(error.stderr.strip() or "Docker returned no failure detail")
        raise
    return result.stdout.strip()


def _ready(name: str) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if json.loads(_docker("inspect", name))[0]["State"]["Running"] is not True:
            raise RuntimeError("Offline smoke container stopped during startup")
        try:
            _docker(
                "exec",
                name,
                "python",
                "-c",
                "import urllib.request; urllib.request.urlopen("
                "'http://127.0.0.1:18080/healthz',timeout=2).close()",
            )
            return
        except subprocess.CalledProcessError:
            time.sleep(1)
    raise RuntimeError("Offline smoke container did not become responsive")


def main() -> None:
    """Create and remove only this run's labeled disposable container/volume."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", required=True)
    args = parser.parse_args()
    name = "swings-smoke-" + uuid.uuid4().hex[:12]
    volume = name + "-data"
    metadata = json.loads(_docker("image", "inspect", args.image))[0]
    assert metadata["Config"]["User"] == "1000:1000"
    assert metadata["Config"]["Entrypoint"] == ["swings"]
    assert metadata["Config"]["Cmd"] == ["serve"]
    assert "/healthz" in str(metadata["Config"]["Healthcheck"])
    password_hash = _docker(
        "run",
        "--rm",
        "-i",
        "--network",
        "none",
        "--entrypoint",
        "python",
        args.image,
        "-",
        stdin="from argon2 import PasswordHasher\n"
        "print(PasswordHasher().hash('synthetic-container-password'))\n",
    )
    _docker("volume", "create", "--label", "swings.smoke=" + name, volume)
    created = False
    try:
        with tempfile.TemporaryDirectory(prefix=name) as temporary:
            env = Path(temporary) / "smoke.env"
            env.write_text(
                f"SWINGS_PASSWORD_HASH={password_hash}\n"
                "SWINGS_SESSION_SECRET=synthetic-container-session-secret-long-enough\n"
                "SWINGS_ENV=staging\nPORT=18080\n"
                "SWINGS_POLLING_ENABLED=false\nSWINGS_NOTIFICATIONS_ENABLED=false\n",
            )
            env.chmod(0o600)
            _docker(
                "run",
                "--rm",
                "--network",
                "none",
                "--user",
                "0:0",
                "--mount",
                f"type=volume,source={volume},target=/data",
                "--entrypoint",
                "chown",
                args.image,
                "1000:1000",
                "/data",
            )
            _docker(
                "run",
                "-d",
                "--name",
                name,
                "--label",
                "swings.smoke=" + name,
                "--network",
                "none",
                "--read-only",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--tmpfs",
                "/tmp:rw,noexec,nosuid,size=64m",
                "--mount",
                f"type=volume,source={volume},target=/data",
                "--env-file",
                str(env),
                args.image,
            )
            created = True
            _ready(name)
            _docker("exec", "-i", name, "python", "-", stdin="create = True\n" + _HTTP)
            _docker(
                "exec",
                name,
                "swings",
                "backup",
                "--database",
                "/data/swings.db",
                "--output",
                "/data/synthetic-snapshot.db",
            )
            _docker("restart", name)
            _ready(name)
            _docker("exec", "-i", name, "python", "-", stdin="create = False\n" + _HTTP)
            _docker(
                "exec",
                name,
                "swings",
                "restore",
                "--snapshot",
                "/data/synthetic-snapshot.db",
                "--output",
                "/data/synthetic-restored.db",
            )
            _docker(
                "exec",
                "-i",
                name,
                "python",
                "-",
                stdin="import sqlite3\n"
                "with sqlite3.connect('/data/synthetic-restored.db') as database:\n"
                "    assert database.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'\n"
                "    rows = database.execute('SELECT count(*) FROM positions').fetchone()[0]\n"
                "    assert rows == 1\n",
            )
            print(
                "Offline container: uid1000, readonly root, no token/network, private login, "
                "PORT override, persistence/restart and snapshot/restore passed."
            )
    finally:
        if created:
            _docker("rm", "--force", name)
        _docker("volume", "rm", volume)


if __name__ == "__main__":
    main()
