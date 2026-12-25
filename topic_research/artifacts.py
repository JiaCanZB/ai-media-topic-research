"""仅解释本地已脱敏的、绑定项目和修订的 Markdown 契约。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 1
CONTEXT = "ai-media-topic-evidence/v1"
CONTRACT = "ai-media-topic-handoff/v1"
LIMIT = 2_000_000
FENCE = chr(96) * 3
MARK = "\n" + FENCE + "json\n"
END = "\n" + FENCE + "\n"
PLATFORMS = frozenset({"douyin", "kuaishou", "xiaohongshu", "x", "facebook", "tiktok"})
ROLES = {"owned": "authorized_export", "benchmark": "public_observation"}


class ContractError(ValueError):
    """错误仅使用固定原因，不回显原始文件内容、未知字段或磁盘路径。"""


def check(ok: bool, reason: str) -> None:
    if not ok:
        raise ContractError(reason)


def matches(value, pattern: str) -> bool:
    return type(value) is str and re.fullmatch(pattern, value) is not None


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
                      allow_nan=False).encode("utf-8")


def parse_json(raw: bytes):
    def unique(items):
        value = dict(items)
        check(len(value) == len(items), "duplicate_json_key")
        return value

    def invalid(_):
        raise ContractError("invalid_json_number")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ContractError("invalid_json") from exc


def read(path: Path) -> bytes:
    # 不跟随外部软链接，不读取设备、管道或目录，也不把路径写进产物。
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        check(stat.S_ISREG(os.fstat(f.fileno()).st_mode), "not_regular_file")
        raw = f.read(LIMIT + 1)
    check(len(raw) <= LIMIT, "file_too_large")
    return raw


def shape(obj, required: str, optional: str = "") -> None:
    names = set(required.split())
    check(type(obj) is dict and names <= obj.keys() <= names | set(optional.split()), "invalid_fields")


def text_time(value) -> datetime:
    check(matches(value, r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"), "noncanonical_utc")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00").astimezone(timezone.utc)
    except ValueError as exc:
        raise ContractError("invalid_utc") from exc


def file_ref(name: str, raw: bytes) -> dict:
    return {"file": name, "sha256": digest(raw)}


def reference(obj, name: str) -> None:
    shape(obj, "file sha256")
    check(obj["file"] == name and matches(obj["sha256"], r"[a-f0-9]{64}"), "invalid_reference")


def envelope(raw: bytes, kind: str) -> dict:
    try:
        txt = raw.decode("utf-8")
    except UnicodeError as exc:
        raise ContractError("invalid_markdown") from exc
    check(txt.count(MARK) == 1 and txt.endswith(END), "invalid_markdown")
    doc = parse_json(txt.split(MARK, 1)[1][:-len(END)].encode("utf-8"))
    shape(doc, "schema kind project revision data")
    check(type(doc["schema"]) is int and doc["schema"] == SCHEMA and doc["kind"] == kind and
          matches(doc["project"], r"[A-Za-z0-9_-]{1,64}") and matches(doc["revision"], r"[a-f0-9]{64}")
          and type(doc["data"]) is dict, "unexpected_envelope")
    return doc


def load_handoff(path: Path) -> tuple[dict, dict, dict, dict]:
    check(path.name == "02-transfer.md", "unexpected_transfer_filename")
    t_raw = read(path)
    t = envelope(t_raw, "02-transfer")
    td = t["data"]
    shape(td, "status snapshot mode steps")
    reference(td["snapshot"], "01-snapshot.md")
    check(td["status"] == "ready_for_ops" and td["mode"] in ("import", "sample") and
          td["steps"] == ["collection.saved", "snapshot.read_verified", "L2.transfer.prepared"],
          "collector_transfer_not_ready")
    s_raw = read(path.with_name("01-snapshot.md"))
    s = envelope(s_raw, "01-snapshot")
    s_ref = file_ref("01-snapshot.md", s_raw)
    check(s_ref == td["snapshot"] and (s["project"], s["revision"]) == (t["project"], t["revision"]),
          "snapshot_revision_or_digest_mismatch")
    data = s["data"]
    check(data.get("mode") == td["mode"] and data.get("privacy") == "project_aliases_v1", "alias_protection_required")
    check(type(data.get("records")) is list and len(data["records"]) <= 1200 and type(data.get("isolated")) is list,
          "collector_records_unusable")
    return t, s, file_ref("02-transfer.md", t_raw), s_ref


def render_md(kind: str, project: str, revision: str, data: dict, body: str) -> bytes:
    return (f"# {kind}\n\n{body}" + MARK).encode() + canonical(
        {"schema": SCHEMA, "kind": kind, "project": project, "revision": revision, "data": data}
    ) + END.encode()


def write_once(directory: Path, name: str, raw: bytes) -> dict:
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / name
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
        temporary = Path(f.name)
        f.write(raw)
    try:
        try:
            os.link(temporary, path)
        except FileExistsError:
            check(read(path) == raw, "existing_output_conflict")
    finally:
        temporary.unlink(missing_ok=True)
    # 回读，发布指针前确认磁盘字节是已校验版本。
    check(read(path) == raw, "output_readback_mismatch")
    return file_ref(name, raw)
