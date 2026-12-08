"""本机 MySQL 数据库连接与事务管理。"""
import os
import socket
import subprocess
from collections.abc import Iterator
from configparser import ConfigParser
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep

import pymysql
from dotenv import load_dotenv
from pymysql.cursors import DictCursor

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


def _mysql_endpoint() -> tuple[str, int]:
    return os.getenv("MYSQL_HOST", "127.0.0.1"), int(os.getenv("MYSQL_PORT", "3306"))


def _start_local_mysql() -> None:
    config_path = PROJECT_ROOT / ".mysql" / "my.ini"
    if os.name != "nt" or not config_path.is_file():
        return

    config = ConfigParser(interpolation=None)
    config.read(config_path, encoding="utf-8")
    settings = config["mysqld"]
    endpoint = _mysql_endpoint()
    if endpoint != (settings["bind-address"], settings.getint("port")):
        return

    def port_is_open() -> bool:
        try:
            with socket.create_connection(endpoint, timeout=0.5):
                return True
        except OSError:
            return False

    if port_is_open():
        return

    executable = Path(settings["basedir"].strip('"')) / "bin" / "mysqld.exe"
    subprocess.Popen(
        [str(executable), f"--defaults-file={config_path}"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    deadline = monotonic() + 20
    while monotonic() < deadline:
        if port_is_open():
            return
        sleep(0.3)
    raise RuntimeError("StudyMate 本地 MySQL 启动超时，请查看 .mysql/mysql.err")


def init_db() -> None:
    """按需建表并预置默认用户。"""
    _start_local_mysql()
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with session_scope() as db:
        for statement in schema.split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute(
            "INSERT INTO users (id, name, created_at) VALUES (1, %s, %s) "
            "ON DUPLICATE KEY UPDATE id = id",
            ("StudyMate 用户", datetime.now()),
        )


@contextmanager
def session_scope() -> Iterator[DictCursor]:
    """正常结束时提交事务，异常时回滚，最后关闭连接。"""
    host, port = _mysql_endpoint()
    connection = pymysql.connect(
        host=host,
        port=port,
        user=os.getenv("MYSQL_USER", "studymate_app"),
        password=os.getenv("MYSQL_PASSWORD"),
        database=os.getenv("MYSQL_DATABASE", "studymate"),
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
    )
    try:
        with connection.cursor() as db:
            yield db
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()
