"""SQLite 保留任务及逐步证据；每次操作独立连接，支持后台线程与 HTTP 并行读取。"""

import json
from pathlib import Path
import sqlite3
import threading
from datetime import datetime, timezone
from uuid import uuid4
from urllib.parse import urlsplit


def now():
    return datetime.now(timezone.utc).isoformat()


def site_identity(url):
    """归一化同站点地址；保留非默认端口，不猜测子域名之间的关系。"""
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return "", None
        host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
        port = parsed.port
        if port == (443 if parsed.scheme == "https" else 80):
            port = None
        return host, port
    except (UnicodeError, ValueError):
        return "", None


class Store:
    def __init__(self, root: Path):
        self.root = root
        self._ready = False
        self._lock = threading.Lock()

    def connect(self):
        with self._lock:
            if not self._ready:
                self.root.mkdir(parents=True, exist_ok=True)
                with sqlite3.connect(self.root / "agent.db") as db:
                    db.executescript("""
                    CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, data TEXT);
                    CREATE TABLE IF NOT EXISTS adapters (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                    """)
                    # 服务重启后明确标记中断，不伪装成仍在运行或悄悄重新调用模型。
                    for id_, raw in db.execute("SELECT id, data FROM runs").fetchall():
                        data = json.loads(raw)
                        if data["status"] in ("queued", "running"):
                            data.update(status="interrupted", error="服务已重启，请新建接入任务。", updated_at=now())
                            db.execute("UPDATE runs SET data=? WHERE id=?", (json.dumps(data, ensure_ascii=False), id_))
                self._ready = True
        db = sqlite3.connect(self.root / "agent.db", timeout=10)
        return db

    def create_run(self, payload):
        data = {"id": uuid4().hex, **payload, "status": "queued", "created_at": now(), "updated_at": now(), "error": None, "adapter_id": None}
        with self.connect() as db:
            db.execute("INSERT INTO runs VALUES (?, ?)", (data["id"], json.dumps(data, ensure_ascii=False)))
        return data

    def update_run(self, id_, **changes):
        # 在同一写事务内读取/合并，避免取消状态被后台线程的旧记录覆盖。
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM runs WHERE id=?", (id_,)).fetchone()
            data = json.loads(row[0])
            data.update(changes, updated_at=now())
            db.execute("UPDATE runs SET data=? WHERE id=?", (json.dumps(data, ensure_ascii=False), id_))
        return data

    def event(self, id_, kind, message, data=None):
        event = {"kind": kind, "message": message, "data": data, "at": now()}
        with self.connect() as db:
            db.execute("INSERT INTO events(run_id,data) VALUES (?,?)", (id_, json.dumps(event, ensure_ascii=False)))

    def get_run(self, id_):
        with self.connect() as db:
            row = db.execute("SELECT data FROM runs WHERE id=?", (id_,)).fetchone()
            if not row:
                raise KeyError(id_)
            data = json.loads(row[0])
            data["events"] = [json.loads(r[0]) for r in db.execute("SELECT data FROM events WHERE run_id=? ORDER BY seq", (id_,))]
        return data

    def list_runs(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT data FROM runs ORDER BY rowid DESC LIMIT 50")]

    def save_adapter(self, id_, data):
        with self.connect() as db:
            db.execute("INSERT INTO adapters VALUES (?,?)", (id_, json.dumps(data, ensure_ascii=False)))

    def adapters(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT data FROM adapters ORDER BY rowid DESC")]

    def adapter(self, id_):
        with self.connect() as db:
            row = db.execute("SELECT data FROM adapters WHERE id=?", (id_,)).fetchone()
        if not row:
            raise KeyError(id_)
        return json.loads(row[0])

    @staticmethod
    def _adapter_keys(adapter):
        urls = (adapter.get("source_site_url", ""), adapter["spec"]["base_url"])
        return {key for url in urls if (key := site_identity(url))[0]}

    def site_keys(self, site_url, adapters=None):
        """来源页和内容站只在保存的规则证实关联后成为同站点别名。"""
        key = site_identity(site_url)
        if not key[0]:
            return set()
        keys = {key}
        adapters = self.adapters() if adapters is None else adapters
        while True:
            previous = len(keys)
            for adapter in adapters:
                aliases = self._adapter_keys(adapter)
                if aliases & keys:
                    keys.update(aliases)
            if len(keys) == previous:
                return keys

    def same_site(self, first, second):
        key = site_identity(second)
        return bool(key[0] and key in self.site_keys(first))

    def find_adapter(self, site_url):
        adapters = self.adapters()
        keys = self.site_keys(site_url, adapters)
        # 列表按新版本在前排列，不能因最新版失效而回退到旧 ready 规则。
        for adapter in adapters:
            if self._adapter_keys(adapter) & keys:
                return adapter
        return None

    def stale(self, id_, reason):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            data = json.loads(db.execute("SELECT data FROM adapters WHERE id=?", (id_,)).fetchone()[0])
            data.update(status="stale", last_error=reason, failed_at=now())
            db.execute("UPDATE adapters SET data=? WHERE id=?", (json.dumps(data, ensure_ascii=False), id_))
