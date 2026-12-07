"""Room Reservation System - Flask application."""
import csv
import io
import os
import secrets
import smtplib
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from functools import wraps
from pathlib import Path

from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from db import close_db, get_db, init_db

BASE = Path(__file__).parent
ROOM_STATUSES = ("Active", "Inactive")
ROLES = ("user", "hod", "admin")


def load_secret():
    if os.getenv("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = BASE / ".secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text()


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def send_email(to, message):
    """Email is optional: it is sent only when SMTP_HOST is set."""
    host = os.getenv("SMTP_HOST")
    if not host:
        return
    mail = EmailMessage()
    mail["Subject"] = "Room Reservation System"
    mail["From"] = os.getenv("SMTP_FROM", "noreply@example.com")
    mail["To"] = to
    mail.set_content(message)
    try:
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=10) as smtp:
            smtp.starttls()
            if os.getenv("SMTP_USER"):
                smtp.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(mail)
    except (OSError, smtplib.SMTPException) as error:
        print("Email not sent:", error)


def notify(user_id, message):
    db = get_db()
    db.execute("INSERT INTO notification (user_id,message,sent_at) VALUES (?,?,?)",
               (user_id, message, now()))
    user = db.one("SELECT email FROM user WHERE user_id=?", (user_id,))
    g.setdefault("emails", []).append((user["email"], message))


def rules():
    return {r["rule_key"]: r["rule_value"] for r in get_db().all("SELECT * FROM booking_rule")}


def validate_period(day, start, end):
    """Return an error message, or None if the requested period is allowed."""
    try:
        begins = datetime.strptime(f"{day} {start}", "%Y-%m-%d %H:%M")
        ends = datetime.strptime(f"{day} {end}", "%Y-%m-%d %H:%M")
    except ValueError:
        return "Choose a valid date and time."
    slots = get_db().all("SELECT start_time,end_time FROM timeslot")
    if start not in {s["start_time"] for s in slots} or end not in {s["end_time"] for s in slots}:
        return "Times must match the configured time slots."
    if ends <= begins:
        return "End time must be after start time."
    if begins < datetime.now():
        return "The date and time cannot be in the past."
    limit = rules()
    if begins.date() > date.today() + timedelta(days=limit["max_days_ahead"]):
        return f"Bookings are allowed only {limit['max_days_ahead']} days ahead."
    if ends - begins > timedelta(hours=limit["max_hours"]):
        return f"A booking cannot be longer than {limit['max_hours']} hours."
    return None


def has_conflict(room_id, day, start, end, exclude_id=0):
    """Overlap: start_new < end_existing AND end_new > start_existing (Approved only)."""
    return get_db().one(
        "SELECT 1 FROM reservation WHERE room_id=? AND date=? AND status='Approved' "
        "AND ? < end_time AND ? > start_time AND reservation_id<>?",
        (room_id, day, start, end, exclude_id)) is not None


def release_expired():
    """Auto-release requests that were not approved before their start time."""
    db = get_db()
    stamp = datetime.now()
    rows = db.all("SELECT * FROM reservation WHERE status='Pending' AND "
                  "(date < ? OR (date = ? AND start_time <= ?))",
                  (stamp.date().isoformat(), stamp.date().isoformat(), stamp.strftime("%H:%M")))
    for row in rows:
        db.execute("UPDATE reservation SET status='Expired' WHERE reservation_id=?",
                   (row["reservation_id"],))
        notify(row["user_id"], f"Request #{row['reservation_id']} expired without approval.")
    if rows:
        db.commit()


def roles_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.user:
                return redirect(url_for("login"))
            if roles and g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def whole_number(value, minimum):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if minimum <= number <= 100000 else None


RESERVATION_SQL = (
    "SELECT r.*, u.name AS requester, m.room_name, m.capacity, a.remarks "
    "FROM reservation r JOIN user u ON u.user_id=r.user_id "
    "JOIN room m ON m.room_id=r.room_id "
    "LEFT JOIN approval a ON a.reservation_id=r.reservation_id ")


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        DB_ENGINE=os.getenv("DB_ENGINE", "sqlite"),
        SQLITE_PATH=os.getenv("SQLITE_PATH", str(BASE / "reservation.db")),
        SECRET_KEY=load_secret(),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("HTTPS_ONLY") == "1",
        DEMO_DATA=os.getenv("DEMO_DATA", "1") == "1")
    app.config.update(test_config or {})
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db(app.config["DEMO_DATA"])

    @app.before_request
    def prepare():
        if request.endpoint == "static":
            return
        if request.method == "POST":
            token = session.get("csrf")
            if not token or not secrets.compare_digest(
                    token.encode(), request.form.get("csrf", "").encode()):
                abort(400, "Invalid or expired form. Reload the page and try again.")
        g.user = None
        if "user_id" in session:
            g.user = get_db().one("SELECT * FROM user WHERE user_id=? AND active=1",
                                  (session["user_id"],))
        release_expired()

    @app.after_request
    def deliver_emails(response):
        for to, message in g.pop("emails", []):
            send_email(to, message)
        return response

    @app.context_processor
    def helpers():
        def csrf_token():
            session.setdefault("csrf", secrets.token_hex(16))
            return session["csrf"]
        unread = 0
        if g.get("user"):
            unread = get_db().one("SELECT COUNT(*) AS n FROM notification "
                                  "WHERE user_id=? AND is_read=0", (g.user["user_id"],))["n"]
        return {"csrf_token": csrf_token, "unread": unread}

    @app.template_filter("dmy")
    def dmy(value):
        return datetime.strptime(value, "%Y-%m-%d").strftime("%d-%m-%Y")

    @app.template_filter("clock")
    def clock(value):
        return datetime.strptime(value, "%H:%M").strftime("%I:%M %p")

    # ---------- Authentication ----------
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = get_db().one("SELECT * FROM user WHERE email=? AND active=1",
                                (request.form.get("email", "").strip().lower(),))
            if user and check_password_hash(user["password_hash"],
                                            request.form.get("password", "")):
                session.clear()
                session["user_id"] = user["user_id"]
                return redirect(url_for("dashboard"))
            flash("Invalid email or password.", "danger")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ---------- User ----------
    @app.route("/")
    @roles_required()
    def dashboard():
        rows = get_db().all(RESERVATION_SQL + "WHERE r.user_id=? ORDER BY r.date DESC, "
                            "r.start_time DESC", (g.user["user_id"],))
        return render_template("dashboard.html", rows=rows, today=date.today().isoformat())

    def search_context(args):
        db = get_db()
        context = {"slots": db.all("SELECT * FROM timeslot ORDER BY start_time"),
                   "args": args, "rooms": None, "today": date.today().isoformat()}
        if args.get("date"):
            error = validate_period(args["date"], args.get("start", ""), args.get("end", ""))
            if error:
                flash(error, "danger")
                return context
            capacity = whole_number(args.get("capacity") or 0, 0) or 0
            wanted = [f.strip().lower() for f in args.get("facilities", "").split(",") if f.strip()]
            rooms = db.all("SELECT * FROM room WHERE status='Active' AND capacity>=? "
                           "ORDER BY capacity", (capacity,))
            context["rooms"] = [
                room for room in rooms
                if all(w in [f.strip().lower() for f in room["facilities"].split(",")]
                       for w in wanted)
                and not has_conflict(room["room_id"], args["date"], args["start"], args["end"],
                                     whole_number(args.get("edit"), 1) or 0)]
        return context

    @app.route("/search")
    @roles_required()
    def search():
        return render_template("search.html", **search_context(request.args))

    @app.route("/availability")
    @roles_required()
    def availability():
        day = request.args.get("date") or date.today().isoformat()
        db = get_db()
        booked = {}
        for row in db.all("SELECT * FROM reservation WHERE date=? AND status='Approved'", (day,)):
            booked.setdefault(row["room_id"], []).append(row)
        slots = db.all("SELECT * FROM timeslot ORDER BY start_time")
        grid = [(room, [any(s["start_time"] < b["end_time"] and s["end_time"] > b["start_time"]
                            for b in booked.get(room["room_id"], [])) for s in slots])
                for room in db.all("SELECT * FROM room WHERE status='Active' ORDER BY room_name")]
        return render_template("availability.html", day=day, slots=slots, grid=grid)

    def save_request(existing=None):
        form, db = request.form, get_db()
        day, start, end = form.get("date", ""), form.get("start", ""), form.get("end", "")
        room_id = whole_number(form.get("room_id"), 1)
        purpose = form.get("purpose", "").strip()[:255]
        own_id = existing["reservation_id"] if existing else 0
        db.lock_room(room_id)
        error = validate_period(day, start, end)
        room = db.one("SELECT * FROM room WHERE room_id=? AND status='Active'", (room_id,))
        if not error and not room:
            error = "That room is not available."
        if not error and not purpose:
            error = "Enter the purpose of the booking."
        if not error and has_conflict(room_id, day, start, end, own_id):
            error = "Conflict: the room is already booked for that time."
        if error:
            db.rollback()
            flash(error, "danger")
            return False
        if existing:
            db.execute("DELETE FROM approval WHERE reservation_id=?", (own_id,))
            db.execute("UPDATE reservation SET room_id=?,date=?,start_time=?,end_time=?,"
                       "purpose=?,status='Pending' WHERE reservation_id=?",
                       (room_id, day, start, end, purpose, own_id))
        else:
            db.execute("INSERT INTO reservation (user_id,room_id,date,start_time,end_time,"
                       "purpose,created_at) VALUES (?,?,?,?,?,?,?)",
                       (g.user["user_id"], room_id, day, start, end, purpose, now()))
        for approver in db.all("SELECT user_id FROM user WHERE role='hod' AND active=1"):
            notify(approver["user_id"],
                   f"{g.user['name']} requested {room['room_name']} on {day}, {start}-{end}.")
        db.commit()
        flash("Request saved as Pending.", "success")
        return True

    @app.post("/reserve")
    @roles_required()
    def reserve():
        if save_request():
            return redirect(url_for("dashboard"))
        return redirect(url_for("search"))

    def own_reservation(reservation_id):
        row = get_db().one("SELECT * FROM reservation WHERE reservation_id=? AND user_id=?",
                           (reservation_id, g.user["user_id"]))
        if not row:
            abort(404)
        upcoming = f"{row['date']} {row['start_time']}" > datetime.now().strftime("%Y-%m-%d %H:%M")
        if row["status"] not in ("Pending", "Approved") or not upcoming:
            abort(400, "This reservation can no longer be changed.")
        return row

    @app.route("/reservation/<int:reservation_id>/edit", methods=["GET", "POST"])
    @roles_required()
    def edit(reservation_id):
        row = own_reservation(reservation_id)
        if request.method == "POST" and save_request(row):
            return redirect(url_for("dashboard"))
        db = get_db()
        return render_template(
            "edit.html", row=row, today=date.today().isoformat(),
            rooms=db.all("SELECT * FROM room WHERE status='Active' ORDER BY room_name"),
            slots=db.all("SELECT * FROM timeslot ORDER BY start_time"))

    @app.post("/reservation/<int:reservation_id>/cancel")
    @roles_required()
    def cancel(reservation_id):
        own_reservation(reservation_id)
        db = get_db()
        db.execute("UPDATE reservation SET status='Cancelled' WHERE reservation_id=?",
                   (reservation_id,))
        notify(g.user["user_id"], f"Reservation #{reservation_id} was cancelled.")
        db.commit()
        flash("Reservation cancelled. The room is available again.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/notifications")
    @roles_required()
    def notifications():
        db = get_db()
        rows = db.all("SELECT * FROM notification WHERE user_id=? "
                      "ORDER BY notification_id DESC LIMIT 100", (g.user["user_id"],))
        db.execute("UPDATE notification SET is_read=1 WHERE user_id=?", (g.user["user_id"],))
        db.commit()
        return render_template("notifications.html", rows=rows)

    # ---------- Approver ----------
    @app.route("/approvals")
    @roles_required("hod")
    def approvals():
        rows = get_db().all(RESERVATION_SQL + "WHERE r.status='Pending' "
                            "ORDER BY r.date, r.start_time")
        return render_template("approvals.html", rows=rows)

    @app.post("/approvals/<int:reservation_id>")
    @roles_required("hod")
    def decide(reservation_id):
        db = get_db()
        decision = request.form.get("decision")
        if decision not in ("Approved", "Rejected"):
            abort(400)
        row = db.one("SELECT * FROM reservation WHERE reservation_id=?", (reservation_id,))
        if not row:
            abort(404)
        db.lock_room(row["room_id"])
        row = db.one("SELECT * FROM reservation WHERE reservation_id=?", (reservation_id,))
        error = None
        if row["status"] != "Pending":
            error = "This request is no longer pending."
        elif decision == "Approved" and has_conflict(
                row["room_id"], row["date"], row["start_time"], row["end_time"], reservation_id):
            error = "Conflict: another booking is already approved for this time."
        elif decision == "Approved" and not db.one(
                "SELECT 1 FROM room WHERE room_id=? AND status='Active'", (row["room_id"],)):
            error = "The room is inactive."
        if error:
            db.rollback()
            flash(error, "danger")
        else:
            remarks = request.form.get("remarks", "").strip()[:255]
            db.execute("UPDATE reservation SET status=? WHERE reservation_id=?",
                       (decision, reservation_id))
            db.execute("INSERT INTO approval (reservation_id,approver_id,decision,remarks,"
                       "decided_at) VALUES (?,?,?,?,?)",
                       (reservation_id, g.user["user_id"], decision, remarks, now()))
            notify(row["user_id"], f"Reservation #{reservation_id} was {decision.lower()}."
                   + (f" Remarks: {remarks}" if remarks else ""))
            db.commit()
            flash(f"Request {decision.lower()}.", "success")
        return redirect(url_for("approvals"))

    # ---------- Reports ----------
    def report_period():
        start = request.args.get("from") or date.today().replace(day=1).isoformat()
        end = request.args.get("to") or (date.today() + timedelta(days=30)).isoformat()
        return start, end

    @app.route("/reports")
    @roles_required("hod", "admin")
    def reports():
        db, (start, end) = get_db(), report_period()
        utilization = []
        for room in db.all("SELECT * FROM room ORDER BY room_name"):
            booked = db.all("SELECT start_time,end_time FROM reservation WHERE room_id=? "
                            "AND status='Approved' AND date BETWEEN ? AND ?",
                            (room["room_id"], start, end))
            hours = sum((datetime.strptime(b["end_time"], "%H:%M")
                         - datetime.strptime(b["start_time"], "%H:%M")).seconds
                        for b in booked) / 3600
            utilization.append((room["room_name"], len(booked), hours))
        statuses = db.all("SELECT status, COUNT(*) AS n FROM reservation "
                          "WHERE date BETWEEN ? AND ? GROUP BY status", (start, end))
        return render_template("reports.html", utilization=utilization, statuses=statuses,
                               start=start, end=end,
                               most=max([u[2] for u in utilization] + [1]))

    @app.route("/reports/bookings.csv")
    @roles_required("hod", "admin")
    def report_csv():
        def safe(value):  # stop spreadsheet programs treating text as a formula
            text = str(value)
            return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text
        out = io.StringIO()
        writer = csv.writer(out)
        fields = ("reservation_id", "requester", "room_name", "date", "start_time",
                  "end_time", "purpose", "status")
        writer.writerow(fields)
        for row in get_db().all(RESERVATION_SQL + "WHERE r.date BETWEEN ? AND ? "
                                "ORDER BY r.date, r.start_time", report_period()):
            writer.writerow([safe(row[f]) for f in fields])
        return Response(out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=bookings.csv"})

    # ---------- Administrator ----------
    def save(sql, args, message):
        db = get_db()
        try:
            db.execute(sql, args)
            db.commit()
            flash(message, "success")
        except Exception as error:  # duplicate names or emails raise IntegrityError
            if type(error).__name__ != "IntegrityError":
                raise
            db.rollback()
            flash("Not saved: that name or email already exists, or a value is invalid.", "danger")

    @app.route("/admin/rooms", methods=["GET", "POST"])
    @roles_required("admin")
    def rooms():
        if request.method == "POST":
            f = request.form
            values = [f.get("room_name", "").strip(), f.get("building", "").strip(),
                      whole_number(f.get("floor"), -5), whole_number(f.get("capacity"), 1),
                      f.get("room_type", "").strip(), f.get("facilities", "").strip(),
                      f.get("status")]
            if (not values[0] or not values[1] or values[2] is None or values[3] is None
                    or not values[4] or values[6] not in ROOM_STATUSES):
                flash("Fill in all room fields with valid values.", "danger")
            elif f.get("room_id"):
                save("UPDATE room SET room_name=?,building=?,floor=?,capacity=?,room_type=?,"
                     "facilities=?,status=? WHERE room_id=?", values + [f["room_id"]],
                     "Room updated.")
            else:
                save("INSERT INTO room (room_name,building,floor,capacity,room_type,facilities,"
                     "status) VALUES (?,?,?,?,?,?,?)", values, "Room added.")
            return redirect(url_for("rooms"))
        return render_template("rooms.html", statuses=ROOM_STATUSES,
                               rooms=get_db().all("SELECT * FROM room ORDER BY room_name"))

    @app.route("/admin/users", methods=["GET", "POST"])
    @roles_required("admin")
    def users():
        db = get_db()
        if request.method == "POST":
            f = request.form
            user_id = whole_number(f.get("user_id"), 1)
            name, email = f.get("name", "").strip(), f.get("email", "").strip().lower()
            role, password = f.get("role"), f.get("password", "")
            dept = whole_number(f.get("department_id"), 1)
            active = 1 if f.get("active") else 0
            if not name or "@" not in email or role not in ROLES:
                flash("Enter a name, a valid email and a role.", "danger")
            elif (password and len(password) < 6) or (not user_id and not password):
                flash("Password must be at least 6 characters.", "danger")
            elif user_id == g.user["user_id"] and (role != "admin" or not active):
                flash("You cannot remove your own administrator access.", "danger")
            elif user_id:
                save("UPDATE user SET name=?,email=?,role=?,department_id=?,active=? "
                     "WHERE user_id=?", (name, email, role, dept, active, user_id),
                     "User updated.")
                if password:
                    save("UPDATE user SET password_hash=? WHERE user_id=?",
                         (generate_password_hash(password), user_id), "Password changed.")
            else:
                save("INSERT INTO user (name,email,password_hash,role,department_id,active) "
                     "VALUES (?,?,?,?,?,?)",
                     (name, email, generate_password_hash(password), role, dept, active),
                     "User added.")
            return redirect(url_for("users"))
        return render_template(
            "users.html", roles=ROLES,
            users=db.all("SELECT * FROM user ORDER BY name"),
            departments=db.all("SELECT * FROM department ORDER BY name"))

    @app.route("/admin/departments", methods=["GET", "POST"])
    @roles_required("admin")
    def departments():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            department_id = whole_number(request.form.get("department_id"), 1)
            if not name:
                flash("Enter a department name.", "danger")
            elif department_id:
                save("UPDATE department SET name=? WHERE department_id=?",
                     (name, department_id), "Department updated.")
            else:
                save("INSERT INTO department (name) VALUES (?)", (name,), "Department added.")
            return redirect(url_for("departments"))
        return render_template("departments.html", departments=get_db().all(
            "SELECT * FROM department ORDER BY name"))

    @app.route("/admin/rules", methods=["GET", "POST"])
    @roles_required("admin")
    def booking_rules():
        db = get_db()
        if request.method == "POST":
            f = request.form
            if f.get("action") == "rules":
                days = whole_number(f.get("max_days_ahead"), 1)
                hours = whole_number(f.get("max_hours"), 1)
                if days is None or days > 3650 or hours is None or hours > 24:
                    flash("Use 1-3650 days and 1-24 hours.", "danger")
                else:
                    for key, value in (("max_days_ahead", days), ("max_hours", hours)):
                        save("UPDATE booking_rule SET rule_value=? WHERE rule_key=?",
                             (value, key), f"Saved {key.replace('_', ' ')}.")
            elif f.get("action") == "add":
                try:
                    start = datetime.strptime(f.get("start", ""), "%H:%M")
                    end = datetime.strptime(f.get("end", ""), "%H:%M")
                except ValueError:
                    start = end = None
                if not start or end <= start:
                    flash("End time must be after start time.", "danger")
                else:
                    values = (start.strftime("%H:%M"), end.strftime("%H:%M"))
                    if db.one("SELECT 1 FROM timeslot WHERE ? < end_time AND ? > start_time",
                              values):
                        flash("That slot overlaps an existing slot.", "danger")
                    else:
                        save("INSERT INTO timeslot (start_time,end_time) VALUES (?,?)",
                             values, "Time slot added.")
            elif f.get("action") == "delete":
                save("DELETE FROM timeslot WHERE slot_id=?",
                     (whole_number(f.get("slot_id"), 1),), "Time slot removed.")
            return redirect(url_for("booking_rules"))
        return render_template("rules.html", rules=rules(),
                               slots=db.all("SELECT * FROM timeslot ORDER BY start_time"))

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def error_page(error):
        g.setdefault("user", None)
        return render_template("error.html", error=error), error.code

    return app


if __name__ == "__main__":
    create_app().run(debug=os.getenv("FLASK_DEBUG") == "1")
