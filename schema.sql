CREATE TABLE IF NOT EXISTS department (
  department_id {PK},
  name VARCHAR(100) NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS user (
  user_id {PK},
  name VARCHAR(100) NOT NULL,
  email VARCHAR(150) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role VARCHAR(10) NOT NULL CHECK (role IN ('user','hod','admin')),
  department_id INTEGER,
  active INTEGER NOT NULL DEFAULT 1,
  FOREIGN KEY (department_id) REFERENCES department(department_id)
);
CREATE TABLE IF NOT EXISTS room (
  room_id {PK},
  room_name VARCHAR(100) NOT NULL UNIQUE,
  building VARCHAR(100) NOT NULL,
  floor INTEGER NOT NULL,
  capacity INTEGER NOT NULL CHECK (capacity > 0),
  room_type VARCHAR(50) NOT NULL,
  facilities VARCHAR(255) NOT NULL DEFAULT '',
  status VARCHAR(10) NOT NULL DEFAULT 'Active'
);
CREATE TABLE IF NOT EXISTS timeslot (
  slot_id {PK},
  start_time CHAR(5) NOT NULL,
  end_time CHAR(5) NOT NULL
);
CREATE TABLE IF NOT EXISTS reservation (
  reservation_id {PK},
  user_id INTEGER NOT NULL,
  room_id INTEGER NOT NULL,
  date CHAR(10) NOT NULL,
  start_time CHAR(5) NOT NULL,
  end_time CHAR(5) NOT NULL,
  purpose VARCHAR(255) NOT NULL,
  status VARCHAR(10) NOT NULL DEFAULT 'Pending',
  created_at CHAR(19) NOT NULL,
  CHECK (end_time > start_time),
  FOREIGN KEY (user_id) REFERENCES user(user_id),
  FOREIGN KEY (room_id) REFERENCES room(room_id)
);
CREATE TABLE IF NOT EXISTS approval (
  approval_id {PK},
  reservation_id INTEGER NOT NULL UNIQUE,
  approver_id INTEGER NOT NULL,
  decision VARCHAR(10) NOT NULL,
  remarks VARCHAR(255),
  decided_at CHAR(19) NOT NULL,
  FOREIGN KEY (reservation_id) REFERENCES reservation(reservation_id),
  FOREIGN KEY (approver_id) REFERENCES user(user_id)
);
CREATE TABLE IF NOT EXISTS notification (
  notification_id {PK},
  user_id INTEGER NOT NULL,
  message VARCHAR(500) NOT NULL,
  sent_at CHAR(19) NOT NULL,
  is_read INTEGER NOT NULL DEFAULT 0,
  FOREIGN KEY (user_id) REFERENCES user(user_id)
);
CREATE TABLE IF NOT EXISTS booking_rule (
  rule_key VARCHAR(30) PRIMARY KEY,
  rule_value INTEGER NOT NULL
);
