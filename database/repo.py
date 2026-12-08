"""计划、任务、记录、会话及知识库文档的 MySQL 数据访问。"""
import json
from datetime import date, datetime

from pymysql.cursors import DictCursor


TASK_COLUMNS = "id, title, due_date, status, created_at, completed_at"
DOCUMENT_COLUMNS = "id, filename, size, status, chunk_count, error, created_at"


def _format_time(value: datetime | None) -> str:
    return value.isoformat(timespec="seconds") if value else ""


def _plan_dict(row: dict) -> dict:
    row["stages"] = json.loads(row["stages"]) or []
    row["created_at"] = _format_time(row["created_at"])
    return row


def _task_dict(row: dict) -> dict:
    row["due_date"] = row["due_date"] or ""
    row["created_at"] = _format_time(row["created_at"])
    row["completed_at"] = _format_time(row["completed_at"])
    return row


# ---------- 学习记录 ----------


def add_record(db: DictCursor, kind: str, entry: str) -> None:
    db.execute(
        "INSERT INTO learning_records (kind, entry, seconds, created_at) VALUES (%s, %s, 0, %s)",
        (kind, entry, datetime.now()),
    )


def list_records(db: DictCursor, limit: int = 10) -> list[dict]:
    limit = min(max(limit, 1), 100)
    db.execute(
        "SELECT id, created_at AS time, kind, entry FROM learning_records "
        "ORDER BY created_at DESC, id DESC LIMIT %s",
        (limit,),
    )
    return [{**row, "time": _format_time(row["time"])} for row in db.fetchall()]


def delete_record(db: DictCursor, record_id: int) -> bool:
    return db.execute("DELETE FROM learning_records WHERE id = %s", (record_id,)) > 0


# ---------- 学习计划 ----------


def create_plan(db: DictCursor, topic: str, days: int, stages: list[dict]) -> dict:
    db.execute(
        "INSERT INTO study_plans (topic, days, stages, status, created_at) "
        "VALUES (%s, %s, %s, 'active', %s)",
        (topic, days, json.dumps(stages, ensure_ascii=False), datetime.now()),
    )
    plan_id = db.lastrowid
    add_record(db, "plan_created", f"创建计划 #{plan_id}：{topic}（{days}天）")
    return get_plan(db, plan_id)


def list_plans(db: DictCursor) -> list[dict]:
    db.execute("SELECT * FROM study_plans ORDER BY created_at DESC")
    return [_plan_dict(row) for row in db.fetchall()]


def get_plan(db: DictCursor, plan_id: int) -> dict | None:
    db.execute("SELECT * FROM study_plans WHERE id = %s", (plan_id,))
    row = db.fetchone()
    return _plan_dict(row) if row else None


def latest_plan(db: DictCursor) -> dict | None:
    db.execute("SELECT * FROM study_plans ORDER BY created_at DESC LIMIT 1")
    row = db.fetchone()
    return _plan_dict(row) if row else None


def delete_plan(db: DictCursor, plan_id: int) -> bool:
    db.execute("SELECT topic FROM study_plans WHERE id = %s FOR UPDATE", (plan_id,))
    row = db.fetchone()
    if row is None:
        return False
    db.execute("DELETE FROM study_plans WHERE id = %s", (plan_id,))
    add_record(db, "plan_deleted", f"删除计划 #{plan_id}：{row['topic']}")
    return True


# ---------- 学习任务 ----------


def _validate_due_date(value: str | None) -> str:
    """空日期表示不设截止时间，其余必须为真实的 YYYY-MM-DD 日期。"""
    if value is None or value == "":
        return ""
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError:
        raise ValueError("截止日期必须为有效的 YYYY-MM-DD 日期，或留空") from None
    return value


def create_task(db: DictCursor, title: str, due_date: str | None = "") -> dict:
    due_date = _validate_due_date(due_date)
    db.execute(
        "INSERT INTO study_tasks (title, due_date, status, created_at) "
        "VALUES (%s, %s, 'pending', %s)",
        (title, due_date, datetime.now()),
    )
    task_id = db.lastrowid
    add_record(db, "task_created", f"创建任务 #{task_id}：{title}")
    return get_task(db, task_id)


def list_tasks(db: DictCursor, status: str | None = None) -> list[dict]:
    if status in ("pending", "completed"):
        db.execute(
            f"SELECT {TASK_COLUMNS} FROM study_tasks WHERE status = %s ORDER BY created_at DESC",
            (status,),
        )
    else:
        db.execute(f"SELECT {TASK_COLUMNS} FROM study_tasks ORDER BY created_at DESC")
    return [_task_dict(row) for row in db.fetchall()]


def get_task(db: DictCursor, task_id: int) -> dict | None:
    db.execute(f"SELECT {TASK_COLUMNS} FROM study_tasks WHERE id = %s", (task_id,))
    row = db.fetchone()
    return _task_dict(row) if row else None


def update_task(db: DictCursor, task_id: int, fields: dict) -> dict | None:
    """部分更新；状态切到 completed 时补 completed_at 并记一条学习记录。"""
    db.execute(f"SELECT {TASK_COLUMNS} FROM study_tasks WHERE id = %s FOR UPDATE", (task_id,))
    row = db.fetchone()
    if row is None:
        return None

    due_date = _validate_due_date(fields["due_date"]) if "due_date" in fields else row["due_date"]
    title = fields.get("title") or row["title"]
    status = row["status"]
    completed_at = row["completed_at"]
    new_status = fields.get("status")
    if new_status in ("pending", "completed") and new_status != status:
        status = new_status
        completed_at = datetime.now() if status == "completed" else None
        if completed_at:
            add_record(db, "task_completed", f"完成任务 #{task_id}：{title}")

    db.execute(
        "UPDATE study_tasks SET title = %s, due_date = %s, status = %s, completed_at = %s "
        "WHERE id = %s",
        (title, due_date, status, completed_at, task_id),
    )
    row.update(title=title, due_date=due_date, status=status, completed_at=completed_at)
    return _task_dict(row)


def delete_task(db: DictCursor, task_id: int) -> bool:
    db.execute("SELECT title FROM study_tasks WHERE id = %s FOR UPDATE", (task_id,))
    row = db.fetchone()
    if row is None:
        return False
    db.execute("DELETE FROM study_tasks WHERE id = %s", (task_id,))
    add_record(db, "task_deleted", f"删除任务 #{task_id}：{row['title']}")
    return True


def tasks_of_today(db: DictCursor) -> list[dict]:
    """今日任务：截止日期为今天，或创建日期为今天。"""
    today = date.today().isoformat()
    db.execute(
        f"SELECT {TASK_COLUMNS} FROM study_tasks "
        "WHERE due_date = %s OR DATE(created_at) = %s ORDER BY created_at DESC",
        (today, today),
    )
    return [_task_dict(row) for row in db.fetchall()]


# ---------- 统计 ----------


def get_statistics(db: DictCursor) -> dict:
    db.execute(
        "SELECT (SELECT COUNT(DISTINCT DATE(created_at)) FROM learning_records) AS study_days, "
        "(SELECT COUNT(*) FROM study_tasks) AS tasks_total, "
        "(SELECT COUNT(*) FROM study_tasks WHERE status = 'completed') AS tasks_completed, "
        "(SELECT COUNT(*) FROM study_plans) AS plans_total"
    )
    stats = db.fetchone()
    total = stats["tasks_total"]
    completed = stats["tasks_completed"]
    stats["completion_rate"] = f"{completed / total * 100:.0f}%" if total else "0%"
    return stats


# ---------- 会话历史 ----------


def record_chat_turn(db: DictCursor, session_id: int | None, user_text: str, reply_text: str) -> int:
    """保存一轮对话，会话不存在时按首条消息生成标题。"""
    session = None
    if session_id:
        db.execute("SELECT title FROM chat_sessions WHERE id = %s FOR UPDATE", (session_id,))
        session = db.fetchone()

    now = datetime.now()
    text = user_text.strip()
    if session is None:
        title = text[:30] + ("…" if len(text) > 30 else "")
        db.execute(
            "INSERT INTO chat_sessions (title, created_at, updated_at) VALUES (%s, %s, %s)",
            (title, now, now),
        )
        session_id = db.lastrowid
    else:
        db.execute(
            "UPDATE chat_sessions SET title = %s, updated_at = %s WHERE id = %s",
            (session["title"] or text[:30], now, session_id),
        )

    db.executemany(
        "INSERT INTO chat_messages (session_id, role, content, created_at) VALUES (%s, %s, %s, %s)",
        [(session_id, "user", user_text, now), (session_id, "assistant", reply_text, now)],
    )
    return session_id


def list_chat_sessions(db: DictCursor, limit: int = 20) -> list[dict]:
    db.execute(
        "SELECT id, title, updated_at FROM chat_sessions ORDER BY updated_at DESC, id DESC LIMIT %s",
        (limit,),
    )
    return [
        {**row, "title": row["title"] or "(未命名会话)", "updated_at": _format_time(row["updated_at"])}
        for row in db.fetchall()
    ]


def get_chat_messages(db: DictCursor, session_id: int) -> list[dict] | None:
    """会话消息列表，会话不存在返回 None。"""
    db.execute("SELECT id FROM chat_sessions WHERE id = %s", (session_id,))
    if db.fetchone() is None:
        return None
    db.execute(
        "SELECT id, role, content, created_at FROM chat_messages WHERE session_id = %s ORDER BY id",
        (session_id,),
    )
    return [{**row, "created_at": _format_time(row["created_at"])} for row in db.fetchall()]


def delete_chat_session(db: DictCursor, session_id: int) -> bool:
    """删除会话，由外键级联删除消息。"""
    return db.execute("DELETE FROM chat_sessions WHERE id = %s", (session_id,)) > 0


# ---------- 知识库文档 ----------


def _doc_dict(row: dict) -> dict:
    row["created_at"] = _format_time(row["created_at"])
    if "chunks" in row:
        row["chunks"] = json.loads(row["chunks"]) or []
    return row


def create_document(db: DictCursor, filename: str, filepath: str, size: int) -> dict:
    db.execute(
        "INSERT INTO knowledge_documents "
        "(filename, filepath, size, status, chunk_count, chunks, error, created_at) "
        "VALUES (%s, %s, %s, 'processing', 0, '[]', '', %s)",
        (filename, filepath, size, datetime.now()),
    )
    return get_document(db, db.lastrowid)


def list_documents(db: DictCursor) -> list[dict]:
    """列出文档元数据，避免加载文档分片。"""
    db.execute(f"SELECT {DOCUMENT_COLUMNS} FROM knowledge_documents ORDER BY created_at DESC")
    return [_doc_dict(row) for row in db.fetchall()]


def get_document(db: DictCursor, doc_id: int, include_chunks: bool = False) -> dict | None:
    columns = f"{DOCUMENT_COLUMNS}, chunks" if include_chunks else DOCUMENT_COLUMNS
    db.execute(f"SELECT {columns} FROM knowledge_documents WHERE id = %s", (doc_id,))
    row = db.fetchone()
    return _doc_dict(row) if row else None


def update_document(
    db: DictCursor,
    doc_id: int,
    status: str | None = None,
    chunk_count: int | None = None,
    chunks: list | None = None,
    error: str | None = None,
) -> None:
    """更新已提供的字段。"""
    fields = {
        "status": status,
        "chunk_count": chunk_count,
        "chunks": json.dumps(chunks, ensure_ascii=False) if chunks is not None else None,
        "error": error,
    }
    updates = {column: value for column, value in fields.items() if value is not None}
    if updates:
        assignments = ", ".join(f"{column} = %s" for column in updates)
        db.execute(f"UPDATE knowledge_documents SET {assignments} WHERE id = %s", (*updates.values(), doc_id))


def delete_document(db: DictCursor, doc_id: int) -> str | None:
    """删除文档记录并返回路径，供调用方清理文件。"""
    db.execute("SELECT filepath FROM knowledge_documents WHERE id = %s FOR UPDATE", (doc_id,))
    row = db.fetchone()
    if row is None:
        return None
    db.execute("DELETE FROM knowledge_documents WHERE id = %s", (doc_id,))
    return row["filepath"]
