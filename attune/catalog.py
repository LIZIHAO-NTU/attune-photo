"""本地照片目录（SQLite）。

一条记录 = 一次「拍摄」(shot)：同一文件夹下同名的 JPG / RAW / XMP 视为同一张照片。
原图只读；这里只保存路径、EXIF 摘要、特征和标签。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np

_FILE_COLUMNS = {f"{kind}_{field}": "INTEGER" for kind in ("jpg", "raw", "xmp")
                 for field in ("size", "mtime_ns")}
_FILE_COLUMNS["xmp_path"] = "TEXT"

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS shots (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE,            -- 文件夹 + 文件名主干（Windows 沿用小写键）
    source TEXT,                -- 'card' 原片 / 'final' 成片 / 'import' 普通导入
    tag TEXT,                   -- 来源分组：存储卡备份名、成片事件文件夹名、项目名
    folder TEXT, stem TEXT,
    jpg TEXT, raw TEXT,         -- 对应文件路径（可能为空）
    xmp INTEGER DEFAULT 0, acr INTEGER DEFAULT 0, rating INTEGER,
    size INTEGER, mtime INTEGER,
    {', '.join(f'{name} {kind}' for name, kind in _FILE_COLUMNS.items())},
    shot_time TEXT, subsec TEXT, model TEXT, serial TEXT, lens TEXT,
    focal REAL, fnum REAL, exposure REAL, iso INTEGER,
    width INTEGER, height INTEGER
);
CREATE INDEX IF NOT EXISTS shots_time ON shots(shot_time);
CREATE TABLE IF NOT EXISTS features (
    id INTEGER PRIMARY KEY REFERENCES shots(id),
    version TEXT,
    prior REAL,                 -- 已停用（以前存第三方美学分），只为兼容旧目录保留，一律写空
    emb BLOB,                   -- float16 图像特征
    tech TEXT                   -- JSON：技术指标
);
CREATE TABLE IF NOT EXISTS pairs (
    final_id INTEGER, card_id INTEGER, method TEXT, cos REAL,
    PRIMARY KEY (final_id, card_id)
);
"""


def file_stamp(row, kind: str):
    path = row["xmp_path" if kind == "xmp" else kind]
    return (path, row[f"{kind}_size"], row[f"{kind}_mtime_ns"]) if path else None


def id_scope(column: str, ids):
    # 一个参数就能传完整批次，避免碰到 SQLite 的参数上限。
    return f"{column} IN (SELECT value FROM json_each(?))", (json.dumps(list(ids)),)


class Catalog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        # 允许多个进程同时读写（例如后台提取特征时前台做评测），写锁最多等 3 分钟
        self.db = sqlite3.connect(str(self.path), timeout=180, check_same_thread=False)
        import threading
        self.lock = threading.RLock()   # 界面服务器多线程共用一个连接时串行访问
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if _FILE_COLUMNS.keys() - self._shot_columns():
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                columns = self._shot_columns()
                for name, kind in _FILE_COLUMNS.items():
                    if name not in columns:
                        self.db.execute(f"ALTER TABLE shots ADD COLUMN {name} {kind}")
        self.db.execute("PRAGMA journal_mode=WAL")

    def _shot_columns(self):
        return {r["name"] for r in self.db.execute("PRAGMA table_info(shots)")}

    def close(self):
        self.db.commit()
        self.db.close()

    # ---- shots ----
    def upsert_shot(self, rec: dict, retag: bool = False) -> int:
        """已经在目录里的照片：更新文件信息，但默认保留第一次登记的来源（原片 / 成片 / 导入）和标签，
        这样「导入」一个以前当作原片扫描过的文件夹，不会把它从历史选片数据里弄丢。"""
        cols = list(rec)
        sets = []
        for c in cols:
            if c == "key":
                continue
            if c in ("source", "tag") and not retag:
                # 只有「导入」登记的可以被升级成原片 / 成片（迁移向导）；原片、成片不会被改掉
                sets.append(f"{c}=CASE WHEN shots.source='import' AND excluded.source!='import' "
                            f"THEN excluded.{c} ELSE shots.{c} END")
            else:
                sets.append(f"{c}=excluded.{c}")
        q = (f"INSERT INTO shots ({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
             f"ON CONFLICT(key) DO UPDATE SET {','.join(sets)}")
        self.db.execute(q, [rec[c] for c in cols])
        return self.db.execute("SELECT id FROM shots WHERE key=?", (rec["key"],)).fetchone()[0]

    def known(self) -> dict[str, sqlite3.Row]:
        return {r["key"]: r for r in self.db.execute(
            f"SELECT id,key,jpg,raw,acr,rating,size,mtime,shot_time,{','.join(_FILE_COLUMNS)} FROM shots")}

    def shots(self, where: str = "1", args=()) -> list[sqlite3.Row]:
        return self.db.execute(f"SELECT * FROM shots WHERE {where} ORDER BY shot_time, subsec, stem", args).fetchall()

    # ---- features ----
    def missing_features(self, version: str, where: str = "1", args=()) -> list[sqlite3.Row]:
        return self.db.execute(
            f"SELECT s.* FROM shots s LEFT JOIN features f ON f.id=s.id AND f.version=? "
            f"WHERE f.id IS NULL AND ({where}) ORDER BY s.id", (version, *args)).fetchall()

    def put_features(self, sid: int, version: str, emb: np.ndarray, tech_json: str):
        self.db.execute("INSERT OR REPLACE INTO features (id,version,emb,tech) VALUES (?,?,?,?)",
                        (sid, version, emb.astype("float16").tobytes(), tech_json))

    def features(self, ids: list[int]) -> tuple[np.ndarray, list[str]]:
        """返回 (emb[n,d] 已 L2 归一化, tech_json[n])，顺序与 ids 一致。"""
        if not ids:
            return np.empty((0, 0), dtype=np.float32), []
        rows = {}
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            q = f"SELECT id,emb,tech FROM features WHERE id IN ({','.join('?' * len(part))})"
            rows.update({r["id"]: r for r in self.db.execute(q, part)})
        vec = [np.frombuffer(rows[i]["emb"], "float16").astype("float32") for i in ids]
        d = max(map(len, vec))                # 读不出来的照片没有特征，按全 0 算
        E = np.stack([v if len(v) == d else np.zeros(d, "float32") for v in vec])
        E /= np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-6)
        return E, [rows[i]["tech"] for i in ids]

    def commit(self):
        self.db.commit()
