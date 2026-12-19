#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import Flask, jsonify, request, send_file
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

from flow_engine import FLOW_ENGINE_JS

BASE_DIR = Path(__file__).resolve().parent
COOKIES_STORE_PATH = BASE_DIR / "stored_cookies.json"
EVIDENCE_ROOT = BASE_DIR / "jobs"
FACEBOOK_HOME_URL = "https://www.facebook.com/"

APP_TITLE = "FBMASSREPORTV3 API"
APP_DEVELOPER = "Developed By CHDS Nico Adajar"

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "5000"))

MAX_CONCURRENT_BROWSERS = max(1, int(os.environ.get("MAX_CONCURRENT_BROWSERS", "6")))
DEFAULT_MAX_LOOPS = max(0, int(os.environ.get("DEFAULT_MAX_LOOPS", "0")))
JOB_COOLDOWN_SECONDS = max(0, int(os.environ.get("JOB_COOLDOWN_SECONDS", "0")))
MAX_ACTIVE_JOBS = max(1, int(os.environ.get("MAX_ACTIVE_JOBS", "4")))
WAIT_TIMEOUT_SECONDS = max(5, int(os.environ.get("WAIT_TIMEOUT_SECONDS", "600")))


class C:
    RESET = "\033[0m"; BOLD = "\033[1m"; DIM = "\033[2m"
    RED = "\033[91m"; GREEN = "\033[92m"; YELLOW = "\033[93m"; CYAN = "\033[96m"


def _log(msg: str, level: str = "info", label: str | None = None) -> None:
    ts = time.strftime("%H:%M:%S")
    lvl = level.upper()
    color = {"ERROR": C.RED, "DEAD": C.RED, "WARN": C.YELLOW, "OK": C.GREEN}.get(lvl, C.CYAN)
    prefix = f"{C.BOLD}[{label}]{C.RESET} " if label else ""
    print(f"{C.DIM}[{ts}]{C.RESET} {color}[{lvl:<7}]{C.RESET} {prefix}{msg}", flush=True)


def _atomic_write_json(path: Path, payload: Any, lock: threading.Lock) -> None:
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
        try:
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Browser discovery (permission-safe)
# --------------------------------------------------------------------------- #
def _safe_exists(p: Path) -> bool:
    try:
        p.stat()
        return True
    except (OSError, ValueError):
        return False


def _safe_glob(root: Path, pattern: str) -> list[Path]:
    try:
        return sorted(root.glob(pattern), reverse=True)
    except (OSError, ValueError):
        return []


def is_snap_stub(path_str: str) -> bool:
    p = Path(path_str)
    if not _safe_exists(p):
        return False
    try:
        if p.is_symlink() and "snap" in os.readlink(p).lower():
            return True
        if p.stat().st_size < 32768:
            content = p.read_bytes().decode("utf-8", errors="ignore").lower()
            if "chromium snap" in content or "snapd" in content:
                return True
    except (OSError, ValueError):
        return False
    return False


def find_browser_executable() -> str | None:
    for env_key in ("CHROMIUM_PATH", "PLAYWRIGHT_CHROMIUM_EXECUTABLE"):
        env_path = os.environ.get(env_key, "").strip()
        if env_path and _safe_exists(Path(env_path)) and not is_snap_stub(env_path):
            return env_path

    for cand in (
        "/usr/bin/chromium", "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
        "/data/data/com.termux/files/usr/bin/chromium", "chromium", "google-chrome",
    ):
        try:
            resolved = cand if "/" in cand else shutil.which(cand)
        except OSError:
            resolved = None
        if resolved and _safe_exists(Path(resolved)) and not is_snap_stub(resolved):
            return resolved

    roots: list[Path] = []
    env_browsers = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if env_browsers and env_browsers != "0":
        roots.append(Path(env_browsers))
    try:
        home_cache = Path.home() / ".cache" / "ms-playwright"
    except (OSError, RuntimeError):
        home_cache = None
    for root in (home_cache, Path("/root/.cache/ms-playwright")):
        if root and root not in roots:
            roots.append(root)

    for root in roots:
        if not _safe_exists(root):
            continue
        for pattern in (
            "chromium-*/chrome-linux*/chrome",
            "chromium-*/chrome-linux*/headless_shell",
            "chromium_headless_shell-*/chrome-linux*/headless_shell",
        ):
            for binary in _safe_glob(root, pattern):
                try:
                    if binary.is_file() and os.access(binary, os.X_OK):
                        return str(binary)
                except OSError:
                    continue
    return None


# --------------------------------------------------------------------------- #
# Accounts
# --------------------------------------------------------------------------- #
@dataclass
class CookieAccount:
    account_id: str
    label: str
    cookies: list[dict[str, Any]]
    status: str = "Stored"
    is_dead: bool = False
    reports: int = 0
    loops: int = 0

    def public(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "label": self.label,
            "status": self.status,
            "is_dead": self.is_dead,
            "reports": self.reports,
            "loops": self.loops,
        }


def _sanitize_cookies(cookies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for item in cookies:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        cookie: dict[str, Any] = {
            "name": name,
            "value": str(item.get("value") or "").strip(),
            "domain": str(item.get("domain") or ".facebook.com").strip() or ".facebook.com",
            "path": str(item.get("path") or "/").strip() or "/",
        }
        if isinstance(item.get("httpOnly"), bool):
            cookie["httpOnly"] = item["httpOnly"]
        if isinstance(item.get("secure"), bool):
            cookie["secure"] = item["secure"]
        same_site = str(item.get("sameSite") or "").strip().lower()
        if same_site in ("strict", "lax", "none"):
            cookie["sameSite"] = same_site.capitalize()
        exp = item.get("expires")
        if isinstance(exp, (int, float)) and exp > 0:
            cookie["expires"] = float(exp)
        cleaned.append(cookie)
    return cleaned


def parse_cookies_input(raw_text: str) -> list[dict[str, Any]]:
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Cookie input is empty.")
    if text.startswith("["):
        data = json.loads(text)
        if not isinstance(data, list) or not data:
            raise ValueError("JSON cookie list must be non-empty.")
        normalized = _sanitize_cookies(data)
        if not normalized:
            raise ValueError("No valid cookies found in JSON.")
        return normalized
    parsed: list[dict[str, Any]] = []
    for seg in text.replace("\n", ";").split(";"):
        part = seg.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        if name.strip():
            parsed.append({"name": name.strip(), "value": value.strip(),
                           "domain": ".facebook.com", "path": "/"})
    if not parsed:
        raise ValueError("Could not parse key=value cookies.")
    return parsed


def normalize_target_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("Target URL is required.")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if not urlparse(url).netloc:
        raise ValueError("Invalid Target URL.")
    return url


class AccountStore:
    def __init__(self, path: Path = COOKIES_STORE_PATH) -> None:
        self.path = path
        self.accounts: list[CookieAccount] = []
        self._counter = 0
        self.lock = threading.Lock()
        self._io_lock = threading.Lock()
        self.load()

    def _next_id(self) -> str:
        self._counter += 1
        return f"acc_{self._counter}"

    def load(self) -> None:
        with self.lock:
            self.accounts.clear()
            self._counter = 0
            if not _safe_exists(self.path):
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return
            if not isinstance(raw, list):
                return
            for item in raw:
                if not isinstance(item, dict):
                    continue
                acc_id = str(item.get("account_id") or self._next_id())
                tail = acc_id.rsplit("_", 1)[-1]
                if tail.isdigit():
                    self._counter = max(self._counter, int(tail))
                self.accounts.append(CookieAccount(
                    account_id=acc_id,
                    label=str(item.get("label") or acc_id),
                    cookies=_sanitize_cookies(list(item.get("cookies") or [])),
                    status=str(item.get("status") or "Stored"),
                    is_dead=bool(item.get("is_dead", False)),
                    reports=max(0, int(item.get("reports", 0) or 0)),
                    loops=max(0, int(item.get("loops", 0) or 0)),
                ))

    def save(self) -> None:
        with self.lock:
            payload = [{"account_id": a.account_id, "label": a.label, "cookies": a.cookies,
                        "status": a.status, "is_dead": a.is_dead,
                        "reports": a.reports, "loops": a.loops} for a in self.accounts]
        _atomic_write_json(self.path, payload, self._io_lock)

    def add(self, raw_cookie: str, label: str = "") -> CookieAccount:
        cookies = parse_cookies_input(raw_cookie)
        with self.lock:
            acc_id = self._next_id()
            c_user = next((c["value"] for c in cookies if c["name"] == "c_user"), "")
            final_label = (label or "").strip() or (f"FB ({c_user})" if c_user else f"Account #{self._counter}")
            acc = CookieAccount(account_id=acc_id, label=final_label, cookies=cookies)
            self.accounts.append(acc)
        self.save()
        return acc

    def remove(self, account_id: str) -> bool:
        with self.lock:
            before = len(self.accounts)
            self.accounts = [a for a in self.accounts if a.account_id != account_id]
            removed = before - len(self.accounts)
        if removed:
            self.save()
        return bool(removed)

    def update_status(self, account_id: str, status: str) -> None:
        with self.lock:
            for acc in self.accounts:
                if acc.account_id == account_id:
                    acc.status = status
                    break
        self.save()

    def bump(self, account_id: str, reports: int = 0, loops: int = 0) -> None:
        with self.lock:
            for acc in self.accounts:
                if acc.account_id == account_id:
                    acc.reports += reports
                    acc.loops += loops
                    break
        self.save()

    def snapshot(self) -> list[CookieAccount]:
        with self.lock:
            return list(self.accounts)


# --------------------------------------------------------------------------- #
# Worker
# --------------------------------------------------------------------------- #
@dataclass
class AccountWorker:
    account_id: str
    label: str
    cookies: list[dict[str, Any]]
    events: queue.Queue
    evidence_dir: Path
    target_mode: str
    target_url: str
    max_loops: int
    browser_semaphore: threading.BoundedSemaphore
    executable_path: str | None = None
    mode: str = "attack"
    stop_event: threading.Event = field(default_factory=threading.Event)
    dead_evidence_lock: threading.Lock = field(default_factory=threading.Lock)
    dead_evidence_sent: threading.Event = field(default_factory=threading.Event)
    _dead_owner: bool = field(default=False, init=False, repr=False)
    _dead_reason: str = field(default="", init=False, repr=False)
    _sem_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _sem_acquired: bool = field(default=False, init=False, repr=False)
    thread: threading.Thread = field(init=False)

    def __post_init__(self) -> None:
        self.thread = threading.Thread(target=self._run, name=f"pw-{self.account_id}", daemon=True)
        self.thread.start()

    def _emit(self, payload: dict[str, Any]) -> None:
        self.events.put({**payload, "account_id": self.account_id})

    def cancel(self) -> None:
        self.stop_event.set()

    def _acquire_slot(self, timeout: float = 180.0) -> bool:
        if self.browser_semaphore.acquire(timeout=timeout):
            with self._sem_lock:
                self._sem_acquired = True
            return True
        return False

    def _release_slot(self) -> None:
        with self._sem_lock:
            if self._sem_acquired:
                self._sem_acquired = False
                try:
                    self.browser_semaphore.release()
                except Exception:
                    pass

    def _shot(self, pg: Page | None, tag: str) -> Path | None:
        if pg is None:
            return None
        try:
            if pg.is_closed():
                return None
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            out = self.evidence_dir / f"{self.account_id}_{int(time.time() * 1000)}_{tag}.png"
            pg.screenshot(path=str(out), full_page=False, timeout=15000)
            return out if out.exists() else None
        except Exception:
            return None

    def _detect_login_state(self, context: BrowserContext, page: Page) -> tuple[bool, str]:
        url_low = (page.url or "").lower()
        try:
            body_txt = (page.inner_text("body") or "").lower()
        except Exception:
            body_txt = ""
        try:
            ctx_cookies = context.cookies([FACEBOOK_HOME_URL])
            has_c_user = any(str(c.get("name")) == "c_user" and str(c.get("value")).strip() for c in ctx_cookies)
        except Exception:
            has_c_user = any(str(c.get("name")) == "c_user" for c in self.cookies)
        try:
            has_login_form = page.locator("input[name='email'], input[name='pass']").count() > 0
        except Exception:
            has_login_form = False

        if "checkpoint" in url_low:
            return False, "Checkpoint / Security Lock"
        if "/login" in url_low or "login.php" in url_low or "/recover" in url_low:
            return False, "Redirected to Login"
        if not has_c_user:
            return False, "Missing c_user Cookie"
        if has_login_form or "log in or sign up" in body_txt or "create new account" in body_txt:
            return False, "Login Form Detected"
        return True, "Logged In"

    def _run(self) -> None:
        if not self._acquire_slot():
            self._emit({"type": "log", "level": "warn", "message": "Worker queue timeout (server busy)."})
            return

        browser: Browser | None = None
        context: BrowserContext | None = None
        page: Page | None = None

        try:
            with sync_playwright() as p:
                launch: dict[str, Any] = {
                    "headless": True,
                    "args": ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage",
                             "--disable-gpu", "--disable-blink-features=AutomationControlled",
                             "--renderer-process-limit=1"],
                }
                if self.executable_path and _safe_exists(Path(self.executable_path)) and not is_snap_stub(self.executable_path):
                    launch["executable_path"] = self.executable_path
                try:
                    browser = p.chromium.launch(**launch)
                except Exception as exc:
                    if "executable_path" not in launch:
                        raise
                    _log(f"Custom browser failed ({self.account_id}): {exc}", "warn")
                    launch.pop("executable_path", None)
                    browser = p.chromium.launch(**launch)

                context = browser.new_context(viewport={"width": 1280, "height": 820})
                if self.cookies:
                    try:
                        context.add_cookies(_sanitize_cookies(self.cookies))
                    except Exception as exc:
                        _log(f"Cookie warning ({self.account_id}): {exc}", "warn")
                page = context.new_page()
                page.set_default_timeout(20000)

                if self.mode == "login":
                    logged_in, reason = False, "Unknown"
                    try:
                        page.goto(FACEBOOK_HOME_URL, wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(1200)
                        logged_in, reason = self._detect_login_state(context, page)
                    except Exception as exc:
                        reason = f"Navigation Error: {exc}"
                    shot = self._shot(page, "login_check")
                    self._emit({"type": "login_result", "logged_in": logged_in, "reason": reason,
                                "screenshot": shot.name if shot else None,
                                "url": page.url if page and not page.is_closed() else FACEBOOK_HOME_URL})
                    return

                def on_event(_src: Any, ev: dict[str, Any]) -> None:
                    if not isinstance(ev, dict) or self.stop_event.is_set():
                        return
                    etype = ev.get("type")
                    if etype in ("progress", "loop_limit_reached"):
                        self._emit(ev)
                        if etype == "loop_limit_reached":
                            self.stop_event.set()
                    elif etype == "dead":
                        if self.dead_evidence_sent.is_set():
                            self.stop_event.set()
                            return
                        if not self.dead_evidence_lock.acquire(blocking=False):
                            self.stop_event.set()
                            return
                        try:
                            if self.dead_evidence_sent.is_set():
                                self.stop_event.set()
                                return
                            self.dead_evidence_sent.set()
                            self._dead_owner = True
                            self._dead_reason = str(ev.get("reason") or "content isn't available")
                            self._emit({"type": "dead", "reason": self._dead_reason})
                        finally:
                            self.dead_evidence_lock.release()
                            self.stop_event.set()

                page.expose_binding("__chdsPyEvent", on_event)
                try:
                    page.goto(self.target_url, wait_until="domcontentloaded", timeout=35000)
                except Exception:
                    if self.stop_event.is_set():
                        return
                    page.goto(self.target_url, wait_until="commit", timeout=35000)
                if self.stop_event.is_set():
                    return

                page.evaluate(
                    """([mode, maxLoops]) => {
                        window.__CHDS_CONFIG__ = {
                            targetMode: mode, speedMode: 'turbo',
                            initialReports: 0, initialLoops: 0,
                            maxLoops: maxLoops, autoStart: true
                        };
                    }""",
                    [self.target_mode, self.max_loops],
                )
                page.evaluate(FLOW_ENGINE_JS)

                while not self.stop_event.is_set() and not self.dead_evidence_sent.is_set():
                    try:
                        page.wait_for_timeout(250)
                    except Exception:
                        break

                if self._dead_owner and page and not page.is_closed():
                    shot1 = self._shot(page, "shot_1")
                    if shot1:
                        self._emit({"type": "evidence", "path": shot1.name, "tag": "shot_1",
                                    "reason": self._dead_reason})
                    try:
                        if not page.is_closed():
                            page.reload(wait_until="domcontentloaded", timeout=25000)
                            page.wait_for_timeout(1200)
                    except Exception:
                        pass
                    shot2 = self._shot(page, "shot_2")
                    if shot2:
                        self._emit({"type": "evidence", "path": shot2.name, "tag": "shot_2",
                                    "reason": self._dead_reason})
        except Exception as exc:
            self._emit({"type": "log", "level": "error", "message": str(exc)})
        finally:
            for obj in (context, browser):
                try:
                    if obj is not None:
                        obj.close()
                except Exception:
                    pass
            self._release_slot()


# --------------------------------------------------------------------------- #
# Jobs
# --------------------------------------------------------------------------- #
@dataclass
class ReportJob:
    job_id: str
    target_mode: str
    target_url: str
    max_loops: int
    status: str = "running"
    loops_done: int = 0
    reports_done: int = 0
    deleted_found: int = 0
    last_flow: str = "Initializing"
    created_at: float = field(default_factory=time.time)
    started_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    workers: list[AccountWorker] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    dead_evidence_lock: threading.Lock = field(default_factory=threading.Lock)
    dead_evidence_sent: threading.Event = field(default_factory=threading.Event)

    @property
    def elapsed(self) -> int:
        end = self.finished_at or time.monotonic()
        return int(max(0, end - self.started_at))

    def public(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "target_url": self.target_url,
            "target_mode": self.target_mode,
            "max_loops": self.max_loops,
            "loops_done": self.loops_done,
            "reports_done": self.reports_done,
            "deleted_found": self.deleted_found,
            "last_flow": self.last_flow,
            "elapsed_seconds": self.elapsed,
            "active_workers": sum(1 for w in self.workers if w.thread.is_alive()),
            "total_workers": len(self.workers),
            "evidence": self.evidence,
            "errors": self.errors,
        }


@dataclass
class LoginCheck:
    check_id: str
    status: str = "running"
    results: list[dict[str, Any]] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return {"check_id": self.check_id, "status": self.status, "results": self.results}


class JobManager:
    def __init__(self, store: AccountStore, exe_path: str | None) -> None:
        self.store = store
        self.exe_path = exe_path
        self.shutdown_event = threading.Event()
        self.browser_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_BROWSERS)
        self.jobs: dict[str, ReportJob] = {}
        self.checks: dict[str, LoginCheck] = {}
        self.lock = threading.Lock()
        self._last_end_ts = 0.0

    def cooldown_remaining(self) -> int:
        if JOB_COOLDOWN_SECONDS <= 0:
            return 0
        return max(0, int(JOB_COOLDOWN_SECONDS - (time.time() - self._last_end_ts)))

    def start(self, target_mode: str, raw_url: str, max_loops: int) -> tuple[ReportJob | None, str]:
        if target_mode not in ("profile", "page"):
            return None, "target_mode must be 'profile' or 'page'."
        try:
            url = normalize_target_url(raw_url)
        except ValueError as exc:
            return None, str(exc)

        accounts = self.store.snapshot()
        if not accounts:
            return None, "No FB accounts configured. POST /api/accounts first."

        rem = self.cooldown_remaining()
        if rem > 0:
            return None, f"Cooldown active, wait {rem}s."

        with self.lock:
            running = sum(1 for j in self.jobs.values() if j.status == "running")
            if running >= MAX_ACTIVE_JOBS:
                return None, f"Too many active jobs ({running}/{MAX_ACTIVE_JOBS})."
            job_id = f"job_{uuid.uuid4().hex[:12]}"
            job = ReportJob(job_id=job_id, target_mode=target_mode, target_url=url,
                            max_loops=max(0, max_loops))
            self.jobs[job_id] = job

        threading.Thread(target=self._run_job, args=(job, accounts),
                         name=f"job-{job_id}", daemon=True).start()
        return job, ""

    def _run_job(self, job: ReportJob, accounts: list[CookieAccount]) -> None:
        evidence_dir = EVIDENCE_ROOT / job.job_id
        evidence_dir.mkdir(parents=True, exist_ok=True)
        events: queue.Queue = queue.Queue()
        dead_recorded = False

        job.workers = [
            AccountWorker(
                account_id=acc.account_id, label=acc.label, cookies=list(acc.cookies),
                events=events, evidence_dir=evidence_dir, target_mode=job.target_mode,
                target_url=job.target_url, max_loops=job.max_loops,
                browser_semaphore=self.browser_semaphore, executable_path=self.exe_path,
                dead_evidence_lock=job.dead_evidence_lock,
                dead_evidence_sent=job.dead_evidence_sent,
            )
            for acc in accounts
        ]

        try:
            while not self.shutdown_event.is_set():
                drained = False
                while True:
                    try:
                        ev = events.get_nowait()
                    except queue.Empty:
                        break
                    drained = True
                    etype = ev.get("type")
                    if etype == "progress":
                        flow = str(ev.get("flow") or "")
                        if flow == "LOOP_DONE":
                            job.loops_done += 1
                            self.store.bump(str(ev.get("account_id")), loops=1)
                            job.last_flow = f"Loop #{job.loops_done} completed"
                        elif flow and flow != "ENGINE_START":
                            job.reports_done += 1
                            self.store.bump(str(ev.get("account_id")), reports=1)
                            job.last_flow = f"Sent: {flow}"
                    elif etype == "loop_limit_reached":
                        job.status = "completed"
                        job.last_flow = f"Reached {job.max_loops}-loop limit"
                        job.cancel_event.set()
                    elif etype == "dead":
                        if not dead_recorded:
                            dead_recorded = True
                            job.deleted_found += 1
                            job.status = "deleted"
                            job.last_flow = f"Deleted ({ev.get('reason', 'unavailable')})"
                        job.dead_evidence_sent.set()
                        job.cancel_event.set()
                        for w in job.workers:
                            w.cancel()
                    elif etype == "evidence":
                        job.evidence.append({
                            "file": ev.get("path"),
                            "tag": ev.get("tag"),
                            "reason": ev.get("reason"),
                            "account_id": ev.get("account_id"),
                            "url": f"/api/jobs/{job.job_id}/evidence/{ev.get('path')}",
                        })
                    elif etype == "log" and ev.get("level") == "error":
                        job.errors.append(str(ev.get("message") or "")[:200])
                        job.last_flow = f"Error: {str(ev.get('message') or '')[:80]}"

                if job.cancel_event.is_set():
                    break
                if all(not w.thread.is_alive() for w in job.workers):
                    if job.status == "running":
                        job.status = "completed"
                        job.last_flow = "Completed"
                    break
                time.sleep(0.3)

            if job.cancel_event.is_set() and job.status == "running":
                job.status = "cancelled"
                job.last_flow = "Cancelled"
        finally:
            for w in job.workers:
                w.cancel()
            for w in job.workers:
                w.thread.join(timeout=35.0)
            job.finished_at = time.monotonic()
            self._last_end_ts = time.time()

    def cancel(self, job_id: str) -> tuple[bool, str]:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                return False, "Job not found."
            if job.status != "running":
                return False, f"Job is already {job.status}."
            job.status = "cancelled"
            job.last_flow = "Cancelled"
            job.cancel_event.set()
            workers = list(job.workers)
        for w in workers:
            w.cancel()
        return True, "Cancelled."

    def start_login_check(self) -> tuple[LoginCheck | None, str]:
        accounts = self.store.snapshot()
        if not accounts:
            return None, "No stored accounts."
        check = LoginCheck(check_id=f"chk_{uuid.uuid4().hex[:10]}")
        with self.lock:
            self.checks[check.check_id] = check
        threading.Thread(target=self._run_login_check, args=(check, accounts), daemon=True).start()
        return check, ""

    def _run_login_check(self, check: LoginCheck, accounts: list[CookieAccount]) -> None:
        evidence_dir = EVIDENCE_ROOT / check.check_id
        evidence_dir.mkdir(parents=True, exist_ok=True)
        events: queue.Queue = queue.Queue()
        workers = [
            AccountWorker(
                account_id=acc.account_id, label=acc.label, cookies=list(acc.cookies),
                events=events, evidence_dir=evidence_dir, target_mode="page",
                target_url=FACEBOOK_HOME_URL, max_loops=1,
                browser_semaphore=self.browser_semaphore, executable_path=self.exe_path,
                mode="login",
            )
            for acc in accounts
        ]
        for w in workers:
            w.thread.join(timeout=70.0)

        seen: dict[str, dict[str, Any]] = {}
        while True:
            try:
                ev = events.get_nowait()
            except queue.Empty:
                break
            if ev.get("type") == "login_result":
                seen[str(ev.get("account_id"))] = ev

        for acc in accounts:
            ev = seen.get(acc.account_id)
            if ev:
                ok = bool(ev.get("logged_in"))
                reason = str(ev.get("reason") or ("Logged In" if ok else "Not Logged In"))
                shot = ev.get("screenshot")
            else:
                ok, reason, shot = False, "Timeout / No Response", None
            self.store.update_status(acc.account_id, "Logged In" if ok else f"Expired/Invalid ({reason})")
            check.results.append({
                "account_id": acc.account_id,
                "logged_in": ok,
                "reason": reason,
                "screenshot": f"/api/login-check/{check.check_id}/evidence/{shot}" if shot else None,
            })
        check.status = "done"

    def shutdown(self) -> None:
        self.shutdown_event.set()
        with self.lock:
            ids = [j.job_id for j in self.jobs.values() if j.status == "running"]
        for job_id in ids:
            self.cancel(job_id)


# --------------------------------------------------------------------------- #
# Flask app
# --------------------------------------------------------------------------- #
app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

try:
    _EXE_PATH = find_browser_executable()
except Exception as exc:  # noqa: BLE001
    _log(f"Browser discovery failed: {exc}", "warn")
    _EXE_PATH = None

store = AccountStore(COOKIES_STORE_PATH)
manager = JobManager(store, _EXE_PATH)


def body() -> dict[str, Any]:
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data
    return request.form.to_dict()


@app.errorhandler(404)
def _404(_e):
    return jsonify({"ok": False, "error": "Not found"}), 404


@app.errorhandler(405)
def _405(_e):
    return jsonify({"ok": False, "error": "Method not allowed"}), 405


@app.errorhandler(500)
def _500(e):
    return jsonify({"ok": False, "error": f"Internal error: {e}"}), 500


@app.get("/")
def index():
    return jsonify({
        "ok": True,
        "app": APP_TITLE,
        "developer": APP_DEVELOPER,
        "usage": ["/report/page/<link>", "/report/profile/<link>"],
        "params": {"loops": "integer, 0 = unlimited", "timeout": "seconds to wait"},
        "examples": [
            "/report/page/facebook.com/somepage?loops=3",
            "/report/profile/facebook.com/profile.php?id=100012345678",
        ],
    })


@app.get("/api/health")
def health():
    return jsonify({
        "ok": True,
        "app": APP_TITLE,
        "developer": APP_DEVELOPER,
        "browser_path": _EXE_PATH,
        "accounts": len(store.snapshot()),
        "active_jobs": sum(1 for j in manager.jobs.values() if j.status == "running"),
        "max_concurrent_browsers": MAX_CONCURRENT_BROWSERS,
        "cooldown_remaining": manager.cooldown_remaining(),
    })


# ------------------------- blocking report routes -------------------------- #
@app.get("/report/<mode>/<path:target>")
def report_blocking(mode: str, target: str):
    mode = mode.strip().lower()
    if mode in ("profile", "profiles", "user"):
        mode = "profile"
    elif mode in ("page", "pages"):
        mode = "page"
    else:
        return jsonify({"ok": False, "error": "Use /report/profile/<link> or /report/page/<link>"}), 400

    try:
        loops = int(request.args.get("loops", DEFAULT_MAX_LOOPS))
    except ValueError:
        return jsonify({"ok": False, "error": "loops must be an integer"}), 400

    try:
        timeout = min(max(5, int(request.args.get("timeout", WAIT_TIMEOUT_SECONDS))), 3600)
    except ValueError:
        timeout = WAIT_TIMEOUT_SECONDS

    job, err = manager.start(mode, target, loops)
    if not job:
        return jsonify({"ok": False, "error": err}), 400

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and job.status == "running":
        time.sleep(0.5)

    if job.status == "running":
        return jsonify({
            "ok": True,
            "pending": True,
            "job_id": job.job_id,
            "job": job.public(),
            "poll": f"/api/jobs/{job.job_id}",
        }), 202

    return jsonify({"ok": True, "job_id": job.job_id, "result": job.public()})


# ------------------------------- accounts ---------------------------------- #
@app.get("/api/accounts")
def list_accounts():
    return jsonify({"ok": True, "accounts": [a.public() for a in store.snapshot()]})


@app.post("/api/accounts")
def add_account():
    data = body()
    raw = str(data.get("cookie") or data.get("cookies") or "").strip()
    if not raw:
        return jsonify({"ok": False, "error": "Field 'cookie' is required (JSON array or c_user=..;xs=..)."}), 400
    try:
        acc = store.add(raw, str(data.get("label") or ""))
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "account": acc.public()}), 201


@app.delete("/api/accounts/<account_id>")
def delete_account(account_id: str):
    if not store.remove(account_id):
        return jsonify({"ok": False, "error": "Account not found."}), 404
    return jsonify({"ok": True, "removed": account_id})


@app.post("/api/login-check")
def login_check():
    check, err = manager.start_login_check()
    if not check:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "check_id": check.check_id}), 202


@app.get("/api/login-check/<check_id>")
def login_check_status(check_id: str):
    check = manager.checks.get(check_id)
    if not check:
        return jsonify({"ok": False, "error": "Check not found."}), 404
    return jsonify({"ok": True, **check.public()})


@app.get("/api/login-check/<check_id>/evidence/<filename>")
def login_check_evidence(check_id: str, filename: str):
    path = EVIDENCE_ROOT / check_id / filename
    if not path.is_file():
        return jsonify({"ok": False, "error": "File not found."}), 404
    return send_file(path)


# --------------------------------- jobs ------------------------------------ #
@app.post("/api/jobs")
def create_job():
    data = body()
    mode = str(data.get("target_mode") or data.get("mode") or "").strip().lower()
    url = str(data.get("url") or data.get("target_url") or "").strip()
    try:
        max_loops = int(data.get("max_loops") if data.get("max_loops") is not None else DEFAULT_MAX_LOOPS)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "max_loops must be an integer."}), 400

    job, err = manager.start(mode, url, max_loops)
    if not job:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "job": job.public()}), 202


@app.get("/api/jobs")
def list_jobs():
    with manager.lock:
        jobs = [j.public() for j in manager.jobs.values()]
    jobs.sort(key=lambda j: j["elapsed_seconds"])
    return jsonify({"ok": True, "jobs": jobs})


@app.get("/api/jobs/<job_id>")
def job_status(job_id: str):
    job = manager.jobs.get(job_id)
    if not job:
        return jsonify({"ok": False, "error": "Job not found."}), 404
    return jsonify({"ok": True, "job": job.public()})


@app.post("/api/jobs/<job_id>/cancel")
def cancel_job(job_id: str):
    ok, msg = manager.cancel(job_id)
    return jsonify({"ok": ok, "message": msg}), (200 if ok else 400)


@app.get("/api/jobs/<job_id>/evidence/<filename>")
def job_evidence(job_id: str, filename: str):
    path = EVIDENCE_ROOT / job_id / filename
    if not path.is_file():
        return jsonify({"ok": False, "error": "File not found."}), 404
    return send_file(path)


@app.delete("/api/jobs/<job_id>")
def delete_job(job_id: str):
    job = manager.jobs.get(job_id)
    if not job:
        return jsonify({"ok": False, "error": "Job not found."}), 404
    if job.status == "running":
        return jsonify({"ok": False, "error": "Cancel the job before deleting."}), 400
    with manager.lock:
        manager.jobs.pop(job_id, None)
    shutil.rmtree(EVIDENCE_ROOT / job_id, ignore_errors=True)
    return jsonify({"ok": True, "removed": job_id})


def main() -> int:
    def _on_signal(_s, _f):
        _log("Shutting down...", "warn")
        manager.shutdown()

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    _log(f"{APP_TITLE} | browser={_EXE_PATH or 'playwright default'} | "
         f"browsers={MAX_CONCURRENT_BROWSERS} | accounts={len(store.snapshot())}", "ok")
    app.run(host=HOST, port=PORT, threaded=True, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
