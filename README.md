# Room Reservation System

Flask web application for booking classrooms, labs, seminar halls and meeting rooms.

## Run it (Windows / macOS / Linux)

Needs Python 3.10 or newer. Open this folder in VS Code, then in the terminal:

    python -m venv .venv
    .venv\Scripts\activate          (macOS/Linux: source .venv/bin/activate)
    pip install -r requirements.txt
    python app.py

Open http://127.0.0.1:5000 . The SQLite database and demo data are created on first run.
An internet connection is needed for Bootstrap styling (loaded from a CDN).

## Demo logins

| Role          | Email               | Password  |
|---------------|---------------------|-----------|
| Administrator | admin@example.com   | Admin@123 |
| HOD           | hod@example.com     | Hod@123   |
| Faculty       | faculty@example.com | User@123  |
| Student       | student@example.com | User@123  |

## Tests

    python -m unittest -v

Covers TC01-TC11 from the project document.

## Using MySQL instead of SQLite

1. `CREATE DATABASE room_reservation;`
2. `pip install PyMySQL cryptography`
3. Set `DB_ENGINE=mysql`, `MYSQL_USER`, `MYSQL_PASSWORD` (also `MYSQL_HOST`, `MYSQL_PORT`,
   `MYSQL_DATABASE` if different), then run `python app.py`.

The MySQL option has not been tested against a MySQL server.

## Optional email notifications

In-app notifications always work. For email set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`,
`SMTP_PASSWORD`, `SMTP_FROM`.

## Before real deployment

- Change all demo passwords, or start with a new database and `DEMO_DATA=0`
  (you must then insert the first administrator yourself).
- Run behind a production server (for example gunicorn or waitress) with HTTPS and set
  `HTTPS_ONLY=1` and a private `SECRET_KEY`.
- Schedule database backups.

## Design notes

- Tables follow section 3.2 of the document, plus `booking_rule` and `user.active`.
- Only Approved reservations block a room. Overlap is checked on request and again on approval.
- Pending requests expire automatically once their start time passes (checked on each page visit).
- Not included, as per the document: payment, mobile app, QR/RFID check-in, ERP integration.
