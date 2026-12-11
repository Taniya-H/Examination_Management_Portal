# Examination Management Portal (EMP)

A web-based application to manage examinations and coordinate between administrators, examiners, and students.

## Tech Stack

- **Backend:** Python, Flask
- **Frontend:** HTML, CSS, Bootstrap, Jinja2 (no JavaScript)
- **Database:** SQLite (created programmatically)
- **ORM:** Flask-SQLAlchemy

## Folder Structure

```
EMP/
├── app.py              # routes and business rules
├── model.py            # database tables
├── create_admin.py     # optional: creates the Admin (app.py also does this)
├── requirements.txt
├── templates/          # auth.html, admin.html, examiner.html, student.html
├── static/css/         # auth.css, admin.css, examiner.css, student.css
└── instance/project.db # created automatically on first run
```

## Setup

```bash
python -m venv venv
venv\Scripts\activate        # Windows  (Linux/Mac: source venv/bin/activate)
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000/

```

## Demo Accounts

The application also supports pre-configured demo accounts for testing and demonstration.

### Admins
All Admin accounts use the password `Admin123`.

- `admin2@example.com` 
- `admin3@example.com` 
- `admin4@example.com` 
- `admin5@example.com` 
- `admin6@example.com` 
- `admin7@example.com` 

### Teachers (Examiners)

All teacher accounts use the password `Teacher123`.

- `priya.teacher@example.com`
- `arjun.teacher@example.com`
- `sneha.teacher@example.com`
- `rohan.teacher@example.com`
- `ananya.teacher@example.com`
- `vikram.teacher@example.com`
- `kavya.teacher@example.com`

### Students

All student accounts use the password `Student123`.

- `riya.student@example.com`
- `kabir.student@example.com`
- `meera.student@example.com`
- `aarav.student@example.com`
- `diya.student@example.com`
- `ishaan.student@example.com`
- `sana.student@example.com`

**Note:** Demo accounts are created by `seed_demo_users.py` when the seeding function is called during application startup. Existing accounts are skipped to prevent duplicates.

These credentials are intended for development and demonstration purposes only.

## Demo Workflow

1. **Admin:** create a course, then an exam (dates: slot creation now → later, booking after that).
2. **Admin:** add rubrics whose marks add up to the exam's max marks, then set status to **Slot Creation**.
3. **Examiner:** register → Admin approves → examiner logs in and creates slots.
4. **Admin:** set status to **Booking Open** (today must be inside the booking dates).
5. **Student:** register, log in, book a slot (or cancel before the deadline).
6. **Examiner:** evaluate the booked student with the rubrics.
7. **Admin:** set status to **Completed** to publish results; the student can now see marks and remarks.

To delete all data, stop the app and delete `instance/project.db`.
