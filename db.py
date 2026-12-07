"""Database layer. SQLite by default; MySQL when DB_ENGINE=mysql."""
import os
import sqlite3
from pathlib import Path

from flask import current_app, g
from werkzeug.security import generate_password_hash

BASE = Path(__file__).parent


class Database:
    def __init__(self, config):
        self.mysql = config["DB_ENGINE"] == "mysql"
        if self.mysql:
            import pymysql
            self.conn = pymysql.connect(
                host=os.getenv("MYSQL_HOST", "localhost"),
                port=int(os.getenv("MYSQL_PORT", "3306")),
                user=os.getenv("MYSQL_USER", "root"),
                password=os.getenv("MYSQL_PASSWORD", ""),
                database=os.getenv("MYSQL_DATABASE", "room_reservation"),
                cursorclass=pymysql.cursors.DictCursor)
        else:
            self.conn = sqlite3.connect(config["SQLITE_PATH"], timeout=10)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")

    def execute(self, sql, args=()):
        cur = self.conn.cursor()
        cur.execute(sql.replace("?", "%s") if self.mysql else sql, args)
        return cur

    def all(self, sql, args=()):
        return list(self.execute(sql, args).fetchall())

    def one(self, sql, args=()):
        return self.execute(sql, args).fetchone()

    def lock_room(self, room_id):
        """Serialise booking writes so two requests cannot both pass the conflict check."""
        self.conn.commit()
        if self.mysql:
            self.execute("SELECT room_id FROM room WHERE room_id=? FOR UPDATE", (room_id,))
        else:
            self.conn.execute("BEGIN IMMEDIATE")

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def get_db():
    if "db" not in g:
        g.db = Database(current_app.config)
    return g.db


def close_db(_error=None):
    database = g.pop("db", None)
    if database:
        database.close()


def init_db(demo=True):
    database = get_db()
    pk = ("INTEGER PRIMARY KEY AUTO_INCREMENT" if database.mysql
          else "INTEGER PRIMARY KEY AUTOINCREMENT")
    for statement in (BASE / "schema.sql").read_text().replace("{PK}", pk).split(";"):
        if statement.strip():
            database.execute(statement)

    if not database.one("SELECT rule_key FROM booking_rule LIMIT 1"):
        for key, value in (("max_days_ahead", 60), ("max_hours", 4)):
            database.execute("INSERT INTO booking_rule VALUES (?,?)", (key, value))

    if demo and not database.one("SELECT user_id FROM user LIMIT 1"):
        seed(database)
    database.commit()


def seed(database):
    for name in ("Computer Science", "Electronics"):
        database.execute("INSERT INTO department (name) VALUES (?)", (name,))
    for name, email, password, role, dept in (
            ("System Admin", "admin@example.com", "Admin@123", "admin", None),
            ("Dr. HOD", "hod@example.com", "Hod@123", "hod", 1),
            ("ABC", "faculty@example.com", "User@123", "user", 1),
            ("Student One", "student@example.com", "User@123", "user", 2)):
        database.execute(
            "INSERT INTO user (name,email,password_hash,role,department_id) VALUES (?,?,?,?,?)",
            (name, email, generate_password_hash(password), role, dept))
    for room in (
            ("Seminar Hall 1", "Main Block", 1, 100, "Seminar Hall", "Projector, AC, Mic"),
            ("Classroom 101", "Main Block", 1, 60, "Classroom", "Projector"),
            ("Computer Lab 1", "Tech Block", 2, 40, "Lab", "Projector, AC, Lab Equipment"),
            ("Meeting Room A", "Admin Block", 0, 12, "Meeting Room", "AC, Whiteboard")):
        database.execute(
            "INSERT INTO room (room_name,building,floor,capacity,room_type,facilities) "
            "VALUES (?,?,?,?,?,?)", room)
    for hour in range(9, 17):
        database.execute("INSERT INTO timeslot (start_time,end_time) VALUES (?,?)",
                         (f"{hour:02d}:00", f"{hour + 1:02d}:00"))
