"""Second-PC helper: another computer on the same home network plays battles
for a training running here. Off by default on both sides.

On the helper PC ("Let another PC use this computer for battles"):
  * a small HTTP server on the local network (port 8770), started only while
    the switch is on; it answers addresses from private networks only
    (192.168.x, 10.x, 172.16-31.x, link-local) and only signed requests;
  * a pairing code (shown in its Settings, new each time it is switched on) is
    the shared key: every request is signed with HMAC-SHA256 over method, path,
    time and body; old or replayed requests are refused, and an address that
    sends 10 bad signatures is blocked for 10 minutes;
  * a job is "play k battles of team A vs team B with these bots in this
    format"; it plays them on its own local simulator, exactly as a training
    here would, and returns the simulator's battle logs.

On the main PC ("Use another PC for battles"): the address and code of the
helper. While a training runs, some of its jobs go to the helper; their logs
are recorded here like local battles (same parser, same database rows), so
statistics, resuming and reproducibility do not change. A helper must run the
same simulator version; if not, it is not used (results would not be
comparable). If it disappears, its jobs are simply played here again.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8770
MAX_SKEW_S = 120
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"         # no 0/O/1/I


# ------------------------------------------------------------------ signing
def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def _key(code: str) -> bytes:
    norm = "".join(c for c in (code or "").upper() if c in ALPHABET)
    return hashlib.sha256(("pokelab-helper:" + norm).encode()).digest()


def sign(code: str, method: str, path: str, ts: str, body: bytes, nonce: str = "") -> str:
    msg = "\n".join([method.upper(), path, ts, nonce, hashlib.sha256(body).hexdigest()]).encode()
    return hmac.new(_key(code), msg, hashlib.sha256).hexdigest()


def private_address(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_private or a.is_link_local or a.is_loopback


def local_addresses() -> list[str]:
    """This PC's addresses on the home network, for showing on the helper."""
    out = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.0.1", 9))                   # no packet is sent (UDP connect)
        out.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            out.add(info[4][0])
    except OSError:
        pass
    return sorted(a for a in out if private_address(a) and not a.startswith("127."))


def simulator_version() -> str:
    try:
        from .components import COMMIT_FILE, SHOWDOWN_COMMIT
        p = ROOT / "external" / "pokemon-showdown" / COMMIT_FILE
        return p.read_text("utf-8").strip() if p.exists() else SHOWDOWN_COMMIT
    except Exception:
        return "unknown"


# ------------------------------------------------------------------ helper side
class HelperServer:
    """The helper's job server (one per app, only while switched on)."""

    def __init__(self, code: str, cores: int, log=print):
        self.code, self.cores, self.log = code, max(1, cores), log
        self.httpd: ThreadingHTTPServer | None = None
        self.slots = threading.Semaphore(self.cores)
        self.bad: dict[str, list[float]] = {}
        self.seen: dict[str, float] = {}
        self.jobs_done = 0
        self.battles_done = 0
        self.busy = 0
        self.last_client: str | None = None
        self.lock = threading.Lock()
        self._runners: dict = {}

    # -- auth
    def _blocked(self, ip: str) -> bool:
        times = [t for t in self.bad.get(ip, []) if time.time() - t < 600]
        self.bad[ip] = times
        return len(times) >= 10

    def check(self, ip: str, method: str, path: str, headers, body: bytes) -> str | None:
        if not private_address(ip):
            return "only the local network may use this helper"
        if self._blocked(ip):
            return "too many wrong pairing codes: try again in 10 minutes"
        ts, sig = headers.get("X-PL-Time", ""), headers.get("X-PL-Sig", "")
        nonce = headers.get("X-PL-Nonce", "")
        try:
            fresh = abs(time.time() - float(ts)) <= MAX_SKEW_S
        except ValueError:
            fresh = False
        good = fresh and len(nonce) >= 16 and hmac.compare_digest(sig, sign(self.code, method, path, ts, body, nonce))
        with self.lock:
            for k in [k for k, t in self.seen.items() if time.time() - t > 2 * MAX_SKEW_S]:
                del self.seen[k]
            if good and sig in self.seen:
                good = False                             # replayed
            if good:
                self.seen[sig] = time.time()
        if not good:
            self.bad.setdefault(ip, []).append(time.time())
            return "wrong pairing code (or the clocks of the two PCs differ by over 2 minutes)"
        return None

    # -- jobs
    def _runner(self, fmt: str):
        from . import config as cfgmod
        from .runner import BatchRunner
        if fmt not in self._runners:
            cfg = cfgmod.load(None)
            cfg.set("battle_format", fmt)
            r = BatchRunner(cfg, log=lambda m: None, jobs_only=True)
            r.ensure_watcher()
            self._runners[fmt] = r
        return self._runners[fmt]

    def play(self, job: dict) -> dict:
        """Play the job here; return the simulator's battle logs."""
        from . import teams as teamlib
        from .cli import _server
        fmt = str(job["format"])
        k = max(1, min(int(job.get("k") or 2), 20))
        with self.slots:
            with self.lock:
                self.busy += 1
            try:
                from . import config as cfgmod
                cfg = cfgmod.load(None)
                cfg.set("battle_format", fmt)
                _server(cfg)                             # the shared local simulator (kept)
                r = self._runner(fmt)
                d = ROOT / "data" / "helper"
                d.mkdir(parents=True, exist_ok=True)
                tag = secrets.token_hex(4)
                mine = teamlib.team_from_text(job["my_export"], f"helper/{tag}-me", d / f"{tag}-me.txt")
                opp = teamlib.team_from_text(job["opp_export"], f"helper/{tag}-opp", d / f"{tag}-opp.txt")
                names: dict = {}
                orig = r._record

                def capture(matchup, shard, my_name, opp_name, me, opp_team, **kw):
                    names["me"], names["opp"] = my_name, opp_name
                    return 0
                r._record = capture                       # the main PC records, not us
                try:
                    _, err = r._play_pair(f"helper-{tag}", 0, k, mine=mine, opp_team=opp,
                                          run_id="helper", job_id=None,
                                          my_engine=job.get("my_engine"), opp_engine=job.get("opp_engine"))
                finally:
                    r._record = orig
                battles = []
                if names:
                    for _ in range(20):
                        r.watcher.scan()
                        got = r.watcher.battles_between(names["me"], names["opp"])
                        if len(got) >= k or err is not None:
                            break
                        time.sleep(0.5)
                    for b in r.watcher.battles_between(names["me"], names["opp"]):
                        try:
                            battles.append(json.loads(Path(b.path).read_text("utf-8")))
                        except (OSError, ValueError):
                            pass
                for f in (d / f"{tag}-me.txt", d / f"{tag}-opp.txt"):
                    f.unlink(missing_ok=True)
                with self.lock:
                    self.jobs_done += 1
                    self.battles_done += len(battles)
                return {"my_name": names.get("me"), "battles": battles,
                        "error": repr(err)[:300] if err is not None else None}
            finally:
                with self.lock:
                    self.busy -= 1

    def hello(self) -> dict:
        from .api import app_version
        return {"name": socket.gethostname(), "cores": self.cores, "version": app_version(),
                "simulator": simulator_version(), "busy": self.busy}

    def status(self) -> dict:
        return {"on": self.httpd is not None, "code": self.code, "addresses": local_addresses(),
                "port": PORT, "cores": self.cores, "jobs": self.jobs_done,
                "battles": self.battles_done, "busy": self.busy, "last_client": self.last_client}

    def start(self) -> None:
        helper = self

        class H(BaseHTTPRequestHandler):
            server_version = "PokeLabHelper"

            def log_message(self, *a):
                pass

            def _send(self, code: int, obj) -> None:
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def _handle(self, method: str):
                n = int(self.headers.get("Content-Length") or 0)
                if n > 2_000_000:
                    return self._send(413, {"error": "too large"})
                body = self.rfile.read(n) if n else b""
                ip = self.client_address[0]
                why = helper.check(ip, method, self.path, self.headers, body)
                if why:
                    return self._send(403, {"error": why})
                helper.last_client = ip
                try:
                    if method == "GET" and self.path == "/helper/hello":
                        return self._send(200, helper.hello())
                    if method == "POST" and self.path == "/helper/job":
                        return self._send(200, helper.play(json.loads(body or b"{}")))
                    return self._send(404, {"error": "unknown"})
                except Exception as e:  # noqa: BLE001
                    return self._send(500, {"error": f"{type(e).__name__}: {e}"})

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self.httpd = ThreadingHTTPServer(("0.0.0.0", PORT), H)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="helper").start()
        self.log(f"[helper] listening on the local network, port {PORT}")

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


# ------------------------------------------------------------------ main-PC side
class RemoteHelper:
    def __init__(self, host: str, code: str, port: int = PORT):
        self.host, self.code, self.port = host.strip(), code, int(port or PORT)
        self.down_until = 0.0
        self.info: dict = {}

    def _req(self, method: str, path: str, obj=None, timeout: float = 15):
        body = json.dumps(obj).encode() if obj is not None else b""
        ts, nonce = str(int(time.time())), secrets.token_hex(12)
        req = urllib.request.Request(f"http://{self.host}:{self.port}{path}", data=body or None,
                                     method=method, headers={
                                         "Content-Type": "application/json", "X-PL-Time": ts,
                                         "X-PL-Nonce": nonce,
                                         "X-PL-Sig": sign(self.code, method, path, ts, body, nonce)})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read()).get("error")
            except Exception:
                msg = None
            raise ConnectionError(msg or f"the helper answered {e.code}") from None
        except OSError as e:
            raise ConnectionError(f"{self.host} could not be reached: {e}") from None

    def hello(self) -> dict:
        self.info = self._req("GET", "/helper/hello", timeout=6)
        return self.info

    def usable(self) -> tuple[bool, str]:
        if time.time() < self.down_until:
            return False, "resting after an error"
        try:
            h = self.hello()
        except ConnectionError as e:
            self.down_until = time.time() + 60
            return False, str(e)
        if h.get("simulator") != simulator_version():
            return False, ("runs a different simulator version "
                           f"({str(h.get('simulator'))[:7]} vs {simulator_version()[:7]}): update both PCs")
        n = int(h.get("cores") or 1)
        return True, f"{h.get('name')} · {n} core{'' if n == 1 else 's'} for battles"

    def play(self, job: dict) -> dict:
        try:
            return self._req("POST", "/helper/job", job, timeout=60 + 120 * int(job.get("k") or 2))
        except ConnectionError:
            self.down_until = time.time() + 60
            raise


def configured() -> list[RemoteHelper]:
    from .api import app_settings
    return [RemoteHelper(h["host"], h["code"], h.get("port", PORT))
            for h in app_settings().get("helpers") or [] if h.get("host") and h.get("code")]


def available(log=lambda m: None) -> list[RemoteHelper]:
    """Helpers that answer and run the same simulator version."""
    out = []
    for h in configured():
        ok, why = h.usable()
        log(f"[helper] {h.host}: {'used, ' + why if ok else 'not used: ' + why}")
        if ok:
            out.append(h)
    return out
