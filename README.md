# Examination Management Portal (EMP)

A web-based application designed to manage examinations and streamline coordination between administrators, examiners, and students.

## Tech Stack

- **Backend:** Python, Flask
- **Frontend:** HTML, CSS, Bootstrap, Jinja2
- **Database:** SQLite
- **ORM:** Flask-SQLAlchemy

## User Roles

- **Admin:** Manages courses, examinations, examiners, and bookings.
- **Examiner:** Creates examination slots and evaluates students.
- **Student:** Browses examinations, books slots, and views results.

## Setup Instructions

1. Clone the repository.
2. Create and activate a Python virtual environment.
3. Install the required dependencies:

   ```bash
   pip install -r requirements.txt
   ```

4. Run the application:

   ```bash
   python app.py
   ```

5. Open `http://127.0.0.1:5000/` in your browser.

The SQLite database is created programmatically by the application.
