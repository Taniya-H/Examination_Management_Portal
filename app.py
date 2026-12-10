# Examination Management Portal (EMP) - main Flask application
#
# Each role has ONE dashboard page (admin.html, examiner.html, student.html).
# Every form on a dashboard POSTs to a small action route, which validates the
# data, saves it and redirects back to the right section of the dashboard.

import os
from datetime import datetime, date
from functools import wraps

from flask import Flask, render_template, redirect, url_for, request, flash, abort
from flask_login import (LoginManager, current_user, login_user, logout_user, login_required)
from sqlalchemy import or_
from werkzeug.security import generate_password_hash, check_password_hash

from model import (db, User, Course, Examination, Examination_Rubric,
                   Examination_Slot, Booking, Examiner_Profile, Evaluation)

app = Flask(__name__)

# The database file is created inside the "instance" folder automatically
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///project.db"
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")

db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)

login_manager.login_view = "auth"
login_manager.login_message = "Please log in first."

@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
EXAM_TYPES = ["Viva", "Practical", "Project Demo", "Assessment"]
EXAM_STATUSES = ["Draft", "Slot Creation", "Booking Open", "Closed", "Completed"]
COURSE_STATUSES = ["Active", "Inactive"]

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin123"


def create_default_admin():
    """The Admin must pre-exist, so create one if the database has none."""
    if User.query.filter_by(Role="Admin").first() is None:
        db.session.add(User(Name="Admin", Email=ADMIN_EMAIL,
                            Password=generate_password_hash(ADMIN_PASSWORD),
                            Role="Admin", Is_Active=True, Is_Approved=True))
        db.session.commit()


# Tables are created programmatically (no manual DB creation)
with app.app_context():
    db.create_all()
    create_default_admin()


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def home_for(user):
    return {"Admin": "admin_dashboard",
            "Examiner": "examiner_dashboard",
            "Student": "student_dashboard"}[user.Role]


def back_to(endpoint, section=""):
    """Redirect to a dashboard, optionally scrolled to a section (#anchor)."""
    return redirect(url_for(endpoint) + (f"#{section}" if section else ""))


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):

            user = current_user

            if not user.Is_Active:
                logout_user()
                flash("Your account is inactive.")
                return redirect(url_for("auth"))

            if role == "Examiner" and user.Role == "Examiner" and not user.Is_Approved:
                logout_user()
                flash("Your account is awaiting Admin approval.")
                return redirect(url_for("auth"))

            if user.Role != role:
                flash("You do not have permission to view that page.")
                return redirect(url_for(home_for(user)))

            return view(user, *args, **kwargs)
        return login_required(wrapped)
    return decorator


def parse_datetime(value):
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except (ValueError, TypeError):
        return None


def parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def parse_time(value):
    try:
        return datetime.strptime(value, "%H:%M").time()
    except (ValueError, TypeError):
        return None


def parse_number(value, kind=float):
    try:
        return kind(value)
    except (ValueError, TypeError):
        return None


def minutes_between(start, end):
    return (end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)


def active_bookings(slot):
    """Bookings of a slot that are not cancelled."""
    return [b for b in slot.Bookings if b.Status != "Cancelled"]


def booking_total(booking):
    return sum(e.Marks_Awarded for e in booking.Evaluations)


def rubric_total(exam):
    return sum(r.Maximum_Marks for r in exam.Rubrics)


def evaluation_of(booking, rubric):
    for e in booking.Evaluations:
        if e.Rubric_ID == rubric.Rubric_ID:
            return e
    return None


def slot_creation_open(exam):
    """Examiners can create slots only in the slot creation period."""
    now = datetime.now()
    return (exam.Status == "Slot Creation"
            and exam.Slot_Creation_Start_Date <= now <= exam.Slot_Creation_End_Date)


def booking_open(exam):
    """Students can book only in the booking period."""
    now = datetime.now()
    return (exam.Status == "Booking Open"
            and exam.Slot_Booking_Start_Date <= now <= exam.Slot_Booking_End_Date)


def slot_editable(slot):
    """Examiners can update/remove slots only before booking starts."""
    exam = slot.Examination
    return (exam.Status in ("Draft", "Slot Creation")
            and datetime.now() < exam.Slot_Booking_Start_Date
            and slot.Status != "Cancelled"
            and len(active_bookings(slot)) == 0)


def evaluation_allowed(slot):
    """Marks can be given once booking has opened and until results are published."""
    return (slot.Status != "Cancelled"
            and slot.Examination.Status in ("Booking Open", "Closed"))


def examiner_has_clash(examiner_id, slot_date, start, end, ignore_slot_id=None):
    """True if the examiner already has a slot overlapping this time."""
    for s in Examination_Slot.query.filter_by(Examiner_ID=examiner_id, Date=slot_date).all():
        if s.Slot_ID == ignore_slot_id or s.Status == "Cancelled":
            continue
        if start < s.End_Time and s.Start_Time < end:
            return True
    return False


def refresh_slot_status(slot):
    """Keep slot status in sync with its seats (auto-closes a full slot)."""
    if slot.Status in ("Cancelled", "Completed"):
        return
    slot.Status = "Full" if slot.Available_Seats <= 0 else "Available"


def read_slot_form(form, exam, examiner_id, ignore_slot_id=None, min_capacity=1):
    """Validate a slot form. Returns (data, error)."""
    slot_date = parse_date(form.get("Date"))
    start = parse_time(form.get("Start_Time"))
    end = parse_time(form.get("End_Time"))
    capacity = parse_number(form.get("Maximum_Student_Capacity"), int)

    if None in (slot_date, start, end) or capacity is None:
        return None, "Please fill in all slot fields correctly."
    if end <= start:
        return None, "End time must be after start time."
    if minutes_between(start, end) < exam.Duration:
        return None, f"A slot must be at least {exam.Duration} minutes long (exam duration)."
    if slot_date < date.today():
        return None, "Slot date cannot be in the past."
    if capacity < min_capacity:
        return None, f"Capacity must be at least {min_capacity}."
    if examiner_has_clash(examiner_id, slot_date, start, end, ignore_slot_id):
        return None, "The examiner already has a slot overlapping this time."
    return dict(Date=slot_date, Start_Time=start, End_Time=end, Capacity=capacity), None


def read_exam_form(form, exam=None):
    """Validate the examination form. Returns (data, error)."""
    course_id = parse_number(form.get("Course_ID"), int)
    name = form.get("Examination_Name", "").strip()
    etype = form.get("Examination_Type", "")
    duration = parse_number(form.get("Duration"), int)
    max_marks = parse_number(form.get("Maximum_Marks"))
    sc_start = parse_datetime(form.get("Slot_Creation_Start_Date"))
    sc_end = parse_datetime(form.get("Slot_Creation_End_Date"))
    sb_start = parse_datetime(form.get("Slot_Booking_Start_Date"))
    sb_end = parse_datetime(form.get("Slot_Booking_End_Date"))

    if not name or course_id is None or db.session.get(Course, course_id) is None:
        return None, "Please choose a course and enter an examination name."
    if etype not in EXAM_TYPES:
        return None, "Invalid examination type."
    if duration is None or duration <= 0:
        return None, "Duration must be a positive number of minutes."
    if max_marks is None or max_marks <= 0:
        return None, "Maximum marks must be positive."
    if exam is not None and max_marks < rubric_total(exam):
        return None, f"Maximum marks cannot be less than the rubric total ({rubric_total(exam)})."
    if None in (sc_start, sc_end, sb_start, sb_end):
        return None, "Please fill in all four timeline dates."
    if sc_end <= sc_start or sb_end <= sb_start:
        return None, "An end date must be after its start date."
    if sb_start < sc_end:
        return None, "Slot booking must start after slot creation ends."

    return dict(Course_ID=course_id, Examination_Name=name, Examination_Type=etype,
                Duration=duration, Maximum_Marks=max_marks,
                Slot_Creation_Start_Date=sc_start, Slot_Creation_End_Date=sc_end,
                Slot_Booking_Start_Date=sb_start, Slot_Booking_End_Date=sb_end), None


def read_rubric_form(form, exam, ignore_rubric_id=None):
    name = form.get("Criterion_Name", "").strip()
    desc = form.get("Description", "").strip()
    max_marks = parse_number(form.get("Maximum_Marks"))
    weight = parse_number(form.get("Weightage"))

    if not name or not desc:
        return None, "Criterion name and description are required."
    if max_marks is None or max_marks <= 0:
        return None, "Rubric maximum marks must be positive."
    if weight is None or weight < 0:
        return None, "Weightage must be zero or more."

    used = sum(r.Maximum_Marks for r in exam.Rubrics if r.Rubric_ID != ignore_rubric_id)
    if used + max_marks > exam.Maximum_Marks:
        return None, (f"Rubric marks would total {used + max_marks}, "
                      f"more than the exam maximum of {exam.Maximum_Marks}.")
    return dict(Criterion_Name=name, Description=desc,
                Maximum_Marks=max_marks, Weightage=weight), None


def id_or_text(column, id_column, q):
    """Search condition: name contains q, or exact ID match."""
    conditions = [column.ilike(f"%{q}%")]
    if q.isdigit():
        conditions.append(id_column == int(q))
    return or_(*conditions)


# ---------------------------------------------------------------------------
# Error pages
# ---------------------------------------------------------------------------
@app.errorhandler(403)
def forbidden(e):
    return "403 - You do not have permission to do this.", 403


@app.errorhandler(404)
def not_found(e):
    return "404 - Page not found.", 404


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
@app.route("/")
def index():

    if current_user.is_authenticated:
        return redirect(url_for(home_for(current_user)))

    return redirect(url_for("auth"))


@app.route("/auth")
def auth():
    return render_template("auth.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return redirect(url_for("auth"))

    role = request.form.get("Role", "").strip()
    email = request.form.get("Email", "").strip().lower()
    password = request.form.get("Password", "")

    user = User.query.filter_by(Email=email, Role=role).first()

    if user is None or not check_password_hash(user.Password, password):
        flash("Invalid email, password or role.")
        return redirect(url_for("auth"))
    if not user.Is_Active:
        flash("Your account is inactive.")
        return redirect(url_for("auth"))
    if user.Role == "Examiner" and not user.Is_Approved:
        flash("Your account is awaiting Admin approval.")
        return redirect(url_for("auth"))

    login_user(user)
    return redirect(url_for(home_for(user)))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return redirect(url_for("auth"))

    role = request.form.get("Role", "")
    name = request.form.get("Name", "").strip()
    email = request.form.get("Email", "").strip().lower()
    password = request.form.get("Password", "")
    confirm = request.form.get("Confirm_Password", "")
    contact = request.form.get("Contact_Details", "").strip() or "Not provided"
    department = request.form.get("Department", "").strip() or "Not provided"

    if role not in ("Examiner", "Student"):
        flash("Please choose Examiner or Student.")
    elif not name or not email or not password:
        flash("All fields are required.")
    elif len(password) < 6:
        flash("Password must be at least 6 characters.")
    elif password != confirm:
        flash("Passwords do not match.")
    elif User.query.filter_by(Email=email).first():
        flash("An account with this email already exists.")
    else:
        # Students are approved immediately, examiners need Admin approval
        user = User(Name=name, Email=email, Password=generate_password_hash(password),
                    Role=role, Is_Active=True, Is_Approved=(role == "Student"))
        db.session.add(user)
        db.session.flush()  # gives user.User_ID

        if role == "Examiner":
            db.session.add(Examiner_Profile(Examiner_ID=user.User_ID, Name=name,
                                            Contact_Details=contact, Department=department,
                                            Status="Pending"))
            flash("Registered! You can log in once the Admin approves your account.")
        else:
            flash("Registered! You can now log in.")
        db.session.commit()

    return redirect(url_for("auth"))


@app.route("/logout")
@login_required
def logout():

    logout_user()

    flash("You have been logged out.")
    return redirect(url_for("auth"))


# ---------------------------------------------------------------------------
# ADMIN - dashboard (everything is shown on one page)
# ---------------------------------------------------------------------------
def admin_search(q, kind):
    """Search students, examiners, examinations or bookings by name or ID."""
    if not q:
        return []
    if kind == "students":
        return User.query.filter(User.Role == "Student",
                                 id_or_text(User.Name, User.User_ID, q)).all()
    if kind == "examiners":
        return Examiner_Profile.query.filter(
            id_or_text(Examiner_Profile.Name, Examiner_Profile.Examiner_ID, q)).all()
    if kind == "examinations":
        return Examination.query.filter(
            id_or_text(Examination.Examination_Name, Examination.Examination_ID, q)).all()
    if kind == "bookings":
        conditions = [User.Name.ilike(f"%{q}%")]
        if q.isdigit():
            conditions.append(Booking.Booking_ID == int(q))
        return Booking.query.join(Booking.Student).filter(or_(*conditions)).all()
    return []


def reschedule_options(booking):
    """Other slots of the same exam that still have a free seat."""
    return [s for s in booking.Slot.Examination.Slots
            if s.Slot_ID != booking.Slot_ID and s.Status == "Available"
            and s.Available_Seats > 0]


@app.route("/admin")
@role_required("Admin")
def admin_dashboard(user):
    stats = {
        "courses": Course.query.count(),
        "examinations": Examination.query.count(),
        "examiners": User.query.filter_by(Role="Examiner").count(),
        "students": User.query.filter_by(Role="Student").count(),
        "slots": Examination_Slot.query.count(),
        "bookings": Booking.query.count(),
    }

    q = request.args.get("q", "").strip()
    kind = request.args.get("type", "students")

    approved_examiners = (Examiner_Profile.query.join(Examiner_Profile.User)
                          .filter(Examiner_Profile.Status == "Approved", User.Is_Active == True)
                          .all())

    return render_template(
        "admin.html", user=user, stats=stats,
        courses=Course.query.order_by(Course.Course_Code).all(),
        active_courses=Course.query.filter_by(Status="Active").order_by(Course.Course_Code).all(),
        course_statuses=COURSE_STATUSES,
        exams=Examination.query.order_by(Examination.Examination_ID.desc()).all(),
        statuses=EXAM_STATUSES, types=EXAM_TYPES,
        examiners=Examiner_Profile.query.order_by(Examiner_Profile.Examiner_ID).all(),
        approved_examiners=approved_examiners,
        students=User.query.filter_by(Role="Student").order_by(User.User_ID).all(),
        slots=Examination_Slot.query.order_by(Examination_Slot.Date, Examination_Slot.Start_Time).all(),
        bookings=Booking.query.order_by(Booking.Booking_ID.desc()).all(),
        reschedule_options=reschedule_options, active_bookings=active_bookings,
        q=q, kind=kind, results=admin_search(q, kind))


# ---------------------------------------------------------------------------
# ADMIN - courses
# ---------------------------------------------------------------------------
def read_course_form(form):
    code = form.get("Course_Code", "").strip().upper()
    name = form.get("Course_Name", "").strip()
    desc = form.get("Description", "").strip()
    status = form.get("Status", "Active")
    if not code or not name or not desc or status not in COURSE_STATUSES:
        return None, "All course fields are required."
    return dict(Course_Code=code, Course_Name=name, Description=desc, Status=status), None


@app.route("/admin/courses", methods=["POST"])
@role_required("Admin")
def admin_courses(user):
    data, error = read_course_form(request.form)
    if error:
        flash(error)
    elif Course.query.filter_by(Course_Code=data["Course_Code"]).first():
        flash("A course with this code already exists.")
    else:
        db.session.add(Course(**data))
        db.session.commit()
        flash("Course created.")
    return back_to("admin_dashboard", "courses")


@app.route("/admin/courses/<int:course_id>/edit", methods=["POST"])
@role_required("Admin")
def admin_edit_course(user, course_id):
    course = db.get_or_404(Course, course_id)
    data, error = read_course_form(request.form)
    if error:
        flash(error)
    elif Course.query.filter(Course.Course_Code == data["Course_Code"],
                             Course.Course_ID != course_id).first():
        flash("Another course already uses this code.")
    else:
        for key, value in data.items():
            setattr(course, key, value)
        db.session.commit()
        flash("Course updated.")
    return back_to("admin_dashboard", "courses")


@app.route("/admin/courses/<int:course_id>/delete", methods=["POST"])
@role_required("Admin")
def admin_delete_course(user, course_id):
    course = db.get_or_404(Course, course_id)
    if course.Examinations:
        flash("This course has examinations. Delete them first or mark it Inactive.")
    else:
        db.session.delete(course)
        db.session.commit()
        flash("Course removed.")
    return back_to("admin_dashboard", "courses")


# ---------------------------------------------------------------------------
# ADMIN - examinations
# ---------------------------------------------------------------------------
@app.route("/admin/exams/new", methods=["POST"])
@role_required("Admin")
def admin_new_exam(user):
    data, error = read_exam_form(request.form)
    if error:
        flash(error)
    elif db.session.get(Course, data["Course_ID"]).Status != "Active":
        flash("Examinations can only be created for active courses.")
    else:
        db.session.add(Examination(**data, Status="Draft"))
        db.session.commit()
        flash("Examination created as Draft. Now add its rubrics.")
    return back_to("admin_dashboard", "examinations")


@app.route("/admin/exams/<int:exam_id>/edit", methods=["POST"])
@role_required("Admin")
def admin_edit_exam(user, exam_id):
    exam = db.get_or_404(Examination, exam_id)
    data, error = read_exam_form(request.form, exam)
    if error:
        flash(error)
    elif data["Duration"] > exam.Duration and exam.Slots:
        flash("Duration cannot be increased once slots exist.")
    else:
        for key, value in data.items():
            setattr(exam, key, value)
        db.session.commit()
        flash("Examination updated.")
    return back_to("admin_dashboard", "examinations")


@app.route("/admin/exams/<int:exam_id>/delete", methods=["POST"])
@role_required("Admin")
def admin_delete_exam(user, exam_id):
    exam = db.get_or_404(Examination, exam_id)
    if exam.Slots:
        flash("This examination already has slots, so it cannot be deleted.")
    else:
        for rubric in list(exam.Rubrics):
            db.session.delete(rubric)
        db.session.delete(exam)
        db.session.commit()
        flash("Examination removed.")
    return back_to("admin_dashboard", "examinations")


@app.route("/admin/exams/<int:exam_id>/status", methods=["POST"])
@role_required("Admin")
def admin_exam_status(user, exam_id):
    """Opens/closes slot creation and booking. 'Completed' publishes results."""
    exam = db.get_or_404(Examination, exam_id)
    new_status = request.form.get("Status", "")
    live_slots = [s for s in exam.Slots if s.Status != "Cancelled"]

    if new_status not in EXAM_STATUSES:
        flash("Invalid status.")
    elif new_status == "Slot Creation" and rubric_total(exam) != exam.Maximum_Marks:
        flash(f"Rubric marks ({rubric_total(exam)}) must add up to the exam "
              f"maximum ({exam.Maximum_Marks}) before opening slot creation.")
    elif new_status == "Booking Open" and not live_slots:
        flash("Cannot open booking: no slots have been created yet.")
    else:
        exam.Status = new_status
        message = f"'{exam.Examination_Name}' status set to '{new_status}'."

        if new_status == "Completed":
            pending = 0
            for slot in live_slots:
                pending += sum(1 for b in slot.Bookings if b.Status == "Booked")
                slot.Status = "Completed"
            if pending:
                message += f" Note: {pending} booking(s) were never evaluated."

        if new_status == "Slot Creation" and not slot_creation_open(exam):
            message += " Note: today is outside the slot creation dates, so examiners cannot create slots yet."
        if new_status == "Booking Open" and not booking_open(exam):
            message += " Note: today is outside the booking dates, so students cannot book yet."

        db.session.commit()
        flash(message)
    return back_to("admin_dashboard", "examinations")


# ---------------------------------------------------------------------------
# ADMIN - rubrics
# ---------------------------------------------------------------------------
@app.route("/admin/exams/<int:exam_id>/rubrics", methods=["POST"])
@role_required("Admin")
def admin_rubrics(user, exam_id):
    exam = db.get_or_404(Examination, exam_id)
    data, error = read_rubric_form(request.form, exam)
    if error:
        flash(error)
    elif exam.Status == "Completed":
        flash("Rubrics cannot be changed after results are published.")
    else:
        db.session.add(Examination_Rubric(Examination_ID=exam_id, **data))
        db.session.commit()
        flash("Rubric added.")
    return back_to("admin_dashboard", "examinations")


@app.route("/admin/rubrics/<int:rubric_id>/edit", methods=["POST"])
@role_required("Admin")
def admin_edit_rubric(user, rubric_id):
    rubric = db.get_or_404(Examination_Rubric, rubric_id)
    data, error = read_rubric_form(request.form, rubric.Examination, ignore_rubric_id=rubric_id)
    if error:
        flash(error)
    elif rubric.Evaluations and data["Maximum_Marks"] < max(e.Marks_Awarded for e in rubric.Evaluations):
        flash("Some students already have more marks than this new maximum.")
    else:
        for key, value in data.items():
            setattr(rubric, key, value)
        db.session.commit()
        flash("Rubric updated.")
    return back_to("admin_dashboard", "examinations")


@app.route("/admin/rubrics/<int:rubric_id>/delete", methods=["POST"])
@role_required("Admin")
def admin_delete_rubric(user, rubric_id):
    rubric = db.get_or_404(Examination_Rubric, rubric_id)
    if rubric.Evaluations:
        flash("This rubric already has evaluations and cannot be deleted.")
    else:
        db.session.delete(rubric)
        db.session.commit()
        flash("Rubric removed.")
    return back_to("admin_dashboard", "examinations")


# ---------------------------------------------------------------------------
# ADMIN - examiners and students
# ---------------------------------------------------------------------------
@app.route("/admin/examiners", methods=["POST"])
@role_required("Admin")
def admin_examiners(user):
    """Admin adds a new examiner (already approved)."""
    name = request.form.get("Name", "").strip()
    email = request.form.get("Email", "").strip().lower()
    password = request.form.get("Password", "")
    contact = request.form.get("Contact_Details", "").strip()
    dept = request.form.get("Department", "").strip()

    if not all([name, email, password, contact, dept]):
        flash("All examiner fields are required.")
    elif len(password) < 6:
        flash("Password must be at least 6 characters.")
    elif User.query.filter_by(Email=email).first():
        flash("An account with this email already exists.")
    else:
        examiner = User(Name=name, Email=email, Password=generate_password_hash(password),
                        Role="Examiner", Is_Active=True, Is_Approved=True)
        db.session.add(examiner)
        db.session.flush()
        db.session.add(Examiner_Profile(Examiner_ID=examiner.User_ID, Name=name,
                                        Contact_Details=contact, Department=dept,
                                        Status="Approved"))
        db.session.commit()
        flash("Examiner added.")
    return back_to("admin_dashboard", "examiners")


@app.route("/admin/examiners/<int:examiner_id>/<action>", methods=["POST"])
@role_required("Admin")
def admin_examiner_action(user, examiner_id, action):
    profile = db.get_or_404(Examiner_Profile, examiner_id)
    examiner = profile.User

    if action == "approve":
        examiner.Is_Approved = True
        examiner.Is_Active = True
        profile.Status = "Approved"
        flash(f"{profile.Name} approved.")
    elif action == "deactivate":
        examiner.Is_Active = False
        profile.Status = "Inactive"
        flash(f"{profile.Name} deactivated.")
    elif action == "activate":
        examiner.Is_Active = True
        profile.Status = "Approved" if examiner.Is_Approved else "Pending"
        flash(f"{profile.Name} activated.")
    else:
        abort(404)

    db.session.commit()
    return back_to("admin_dashboard", "examiners")


@app.route("/admin/students/<int:student_id>/edit", methods=["POST"])
@role_required("Admin")
def admin_edit_student(user, student_id):
    student = db.get_or_404(User, student_id)
    if student.Role != "Student":
        abort(404)

    name = request.form.get("Name", "").strip()
    email = request.form.get("Email", "").strip().lower()

    if not name or not email:
        flash("Name and email are required.")
    elif User.query.filter(User.Email == email, User.User_ID != student_id).first():
        flash("That email is already used by another account.")
    else:
        student.Name, student.Email = name, email
        db.session.commit()
        flash("Student updated.")
    return back_to("admin_dashboard", "students")


@app.route("/admin/students/<int:student_id>/<action>", methods=["POST"])
@role_required("Admin")
def admin_student_action(user, student_id, action):
    student = db.get_or_404(User, student_id)
    if student.Role != "Student" or action not in ("activate", "deactivate"):
        abort(404)
    student.Is_Active = (action == "activate")
    db.session.commit()
    flash(f"{student.Name} {action}d.")
    return back_to("admin_dashboard", "students")


# ---------------------------------------------------------------------------
# ADMIN - slots and bookings
# ---------------------------------------------------------------------------
@app.route("/admin/slots/<int:slot_id>/examiner", methods=["POST"])
@role_required("Admin")
def admin_change_examiner(user, slot_id):
    """Change the assigned examiner in exceptional situations."""
    slot = db.get_or_404(Examination_Slot, slot_id)
    new_id = parse_number(request.form.get("Examiner_ID"), int)
    profile = db.session.get(Examiner_Profile, new_id) if new_id else None

    if profile is None or profile.Status != "Approved" or not profile.User.Is_Active:
        flash("Please choose an approved, active examiner.")
    elif new_id == slot.Examiner_ID:
        flash("That examiner is already assigned.")
    elif examiner_has_clash(new_id, slot.Date, slot.Start_Time, slot.End_Time, slot.Slot_ID):
        flash("That examiner already has a slot at this time.")
    else:
        slot.Examiner_ID = new_id
        db.session.commit()
        flash(f"Slot #{slot.Slot_ID} reassigned to {profile.Name}.")
    return back_to("admin_dashboard", "slots")


@app.route("/admin/slots/<int:slot_id>/edit", methods=["POST"])
@role_required("Admin")
def admin_edit_slot(user, slot_id):
    slot = db.get_or_404(Examination_Slot, slot_id)
    booked = len(active_bookings(slot))

    if slot.Status in ("Cancelled", "Completed"):
        flash("Cancelled or completed slots cannot be edited.")
        return back_to("admin_dashboard", "slots")

    data, error = read_slot_form(request.form, slot.Examination, slot.Examiner_ID,
                                 ignore_slot_id=slot.Slot_ID, min_capacity=max(1, booked))
    if error:
        flash(error)
    else:
        slot.Date, slot.Start_Time, slot.End_Time = data["Date"], data["Start_Time"], data["End_Time"]
        slot.Maximum_Student_Capacity = data["Capacity"]
        slot.Available_Seats = data["Capacity"] - booked
        refresh_slot_status(slot)
        db.session.commit()
        flash(f"Slot #{slot.Slot_ID} updated.")
    return back_to("admin_dashboard", "slots")


@app.route("/admin/slots/<int:slot_id>/cancel", methods=["POST"])
@role_required("Admin")
def admin_cancel_slot(user, slot_id):
    """Cancel a slot; its active bookings are cancelled too (history is kept)."""
    slot = db.get_or_404(Examination_Slot, slot_id)

    if slot.Status in ("Cancelled", "Completed"):
        flash("This slot is already cancelled or completed.")
    elif any(b.Status == "Completed" for b in slot.Bookings):
        flash("Some students in this slot are already evaluated; it cannot be cancelled.")
    else:
        count = 0
        for b in slot.Bookings:
            if b.Status == "Booked":
                b.Status = "Cancelled"
                count += 1
        slot.Available_Seats = slot.Maximum_Student_Capacity
        slot.Status = "Cancelled"
        db.session.commit()
        flash(f"Slot #{slot.Slot_ID} cancelled ({count} booking(s) cancelled). "
              f"Reschedule students before cancelling if needed.")
    return back_to("admin_dashboard", "slots")


@app.route("/admin/bookings/<int:booking_id>/reschedule", methods=["POST"])
@role_required("Admin")
def admin_reschedule(user, booking_id):
    booking = db.get_or_404(Booking, booking_id)
    old_slot = booking.Slot
    new_slot = db.session.get(Examination_Slot, parse_number(request.form.get("Slot_ID"), int) or 0)

    if booking.Status != "Booked":
        flash("Only bookings with status 'Booked' can be rescheduled.")
    elif new_slot is None or new_slot not in reschedule_options(booking):
        flash("Please choose a valid slot with free seats.")
    else:
        old_slot.Available_Seats += 1
        refresh_slot_status(old_slot)
        new_slot.Available_Seats -= 1
        refresh_slot_status(new_slot)
        booking.Slot_ID = new_slot.Slot_ID
        db.session.commit()
        flash(f"Booking #{booking.Booking_ID} moved to slot #{new_slot.Slot_ID}.")
    return back_to("admin_dashboard", "bookings")


# ---------------------------------------------------------------------------
# EXAMINER
# ---------------------------------------------------------------------------
@app.route("/examiner")
@role_required("Examiner")
def examiner_dashboard(user):
    my_slots = (Examination_Slot.query.filter_by(Examiner_ID=user.User_ID)
                .order_by(Examination_Slot.Date, Examination_Slot.Start_Time).all())

    # Assigned exams = exams open for slot creation + exams I already have slots in
    my_exam_ids = {s.Examination_ID for s in my_slots}
    exams = [e for e in Examination.query.order_by(Examination.Examination_ID.desc()).all()
             if e.Status == "Slot Creation" or e.Examination_ID in my_exam_ids]

    booked_students = 0
    pending_evaluations = 0
    for slot in my_slots:
        for b in active_bookings(slot):
            booked_students += 1
            if b.Status == "Booked":
                pending_evaluations += 1

    return render_template(
        "examiner.html", user=user, exams=exams, slots=my_slots,
        booked_students=booked_students, pending_evaluations=pending_evaluations,
        can_create=slot_creation_open, editable=slot_editable,
        can_evaluate=evaluation_allowed, active_bookings=active_bookings,
        total=booking_total, evaluation_of=evaluation_of)


@app.route("/examiner/exams/<int:exam_id>/slots/new", methods=["POST"])
@role_required("Examiner")
def examiner_add_slot(user, exam_id):
    exam = db.get_or_404(Examination, exam_id)

    if not slot_creation_open(exam):
        flash("Slot creation is not open for this examination.")
        return back_to("examiner_dashboard", "exams")

    data, error = read_slot_form(request.form, exam, user.User_ID)
    if error:
        flash(error)
        return back_to("examiner_dashboard", "exams")

    db.session.add(Examination_Slot(
        Examination_ID=exam_id, Examiner_ID=user.User_ID,
        Date=data["Date"], Start_Time=data["Start_Time"], End_Time=data["End_Time"],
        Maximum_Student_Capacity=data["Capacity"], Available_Seats=data["Capacity"],
        Status="Available"))
    db.session.commit()
    flash("Slot created.")
    return back_to("examiner_dashboard", "slots")


@app.route("/examiner/slots/<int:slot_id>/edit", methods=["POST"])
@role_required("Examiner")
def examiner_edit_slot(user, slot_id):
    slot = db.get_or_404(Examination_Slot, slot_id)
    if slot.Examiner_ID != user.User_ID:
        abort(403)
    if not slot_editable(slot):
        flash("This slot can no longer be updated (booking has started or it has bookings).")
        return back_to("examiner_dashboard", "slots")

    data, error = read_slot_form(request.form, slot.Examination, user.User_ID,
                                 ignore_slot_id=slot.Slot_ID)
    if error:
        flash(error)
    else:
        slot.Date, slot.Start_Time, slot.End_Time = data["Date"], data["Start_Time"], data["End_Time"]
        slot.Maximum_Student_Capacity = data["Capacity"]
        slot.Available_Seats = data["Capacity"]  # no bookings yet
        slot.Status = "Available"
        db.session.commit()
        flash("Slot updated.")
    return back_to("examiner_dashboard", "slots")


@app.route("/examiner/slots/<int:slot_id>/delete", methods=["POST"])
@role_required("Examiner")
def examiner_delete_slot(user, slot_id):
    slot = db.get_or_404(Examination_Slot, slot_id)
    if slot.Examiner_ID != user.User_ID:
        abort(403)

    if not slot_editable(slot):
        flash("This slot can no longer be removed (booking has started or it has bookings).")
    elif slot.Bookings:
        # Old cancelled bookings exist: keep them for history, just cancel the slot
        slot.Status = "Cancelled"
        db.session.commit()
        flash("Slot cancelled (kept because it has booking history).")
    else:
        db.session.delete(slot)
        db.session.commit()
        flash("Slot removed.")
    return back_to("examiner_dashboard", "slots")


@app.route("/examiner/bookings/<int:booking_id>/evaluate", methods=["POST"])
@role_required("Examiner")
def examiner_evaluate(user, booking_id):
    booking = db.get_or_404(Booking, booking_id)
    slot = booking.Slot
    exam = slot.Examination

    # An examiner may evaluate only students booked into their own slots
    if slot.Examiner_ID != user.User_ID:
        abort(403)
    if booking.Status == "Cancelled":
        flash("This booking was cancelled.")
        return back_to("examiner_dashboard", "slots")
    if not evaluation_allowed(slot):
        flash("Evaluation is allowed only after booking opens and before results are published.")
        return back_to("examiner_dashboard", "slots")
    if not exam.Rubrics:
        flash("This examination has no rubrics yet. Ask the Admin to add them.")
        return back_to("examiner_dashboard", "slots")

    # Validate every rubric first, then save
    entries = {}
    for r in exam.Rubrics:
        marks = parse_number(request.form.get(f"marks_{r.Rubric_ID}"))
        remarks = request.form.get(f"remarks_{r.Rubric_ID}", "").strip()
        if marks is None or marks < 0 or marks > r.Maximum_Marks:
            flash(f"Marks for '{r.Criterion_Name}' must be between 0 and {r.Maximum_Marks}.")
            return back_to("examiner_dashboard", "slots")
        entries[r.Rubric_ID] = (marks, remarks)

    for r in exam.Rubrics:
        marks, remarks = entries[r.Rubric_ID]
        ev = evaluation_of(booking, r)
        if ev:
            ev.Marks_Awarded, ev.Remarks = marks, remarks
            ev.Examiner_ID = user.User_ID
            ev.Evaluated_At = datetime.now()
        else:
            db.session.add(Evaluation(Booking_ID=booking_id, Rubric_ID=r.Rubric_ID,
                                      Examiner_ID=user.User_ID, Marks_Awarded=marks,
                                      Remarks=remarks))

    booking.Status = "Completed"
    db.session.commit()
    flash(f"Marks submitted for {booking.Student.Name}.")
    return back_to("examiner_dashboard", "slots")


# ---------------------------------------------------------------------------
# STUDENT
# ---------------------------------------------------------------------------
def student_results(student_id):
    """Evaluated bookings whose examination results are published (Completed)."""
    bookings = (Booking.query.filter_by(Student_ID=student_id, Status="Completed")
                .order_by(Booking.Booking_ID.desc()).all())
    return [b for b in bookings if b.Slot.Examination.Status == "Completed"]


@app.route("/student")
@role_required("Student")
def student_dashboard(user):
    today = date.today()

    # Search and filter available examinations
    q = request.args.get("q", "").strip()
    etype = request.args.get("type", "")
    course_id = parse_number(request.args.get("course"), int)

    query = Examination.query.join(Course).filter(Examination.Status == "Booking Open")
    if q:
        query = query.filter(or_(Examination.Examination_Name.ilike(f"%{q}%"),
                                 Course.Course_Name.ilike(f"%{q}%"),
                                 Course.Course_Code.ilike(f"%{q}%")))
    if etype in EXAM_TYPES:
        query = query.filter(Examination.Examination_Type == etype)
    if course_id:
        query = query.filter(Examination.Course_ID == course_id)
    exams = [e for e in query.all() if booking_open(e)]

    slots = []
    for e in exams:
        slots += [s for s in e.Slots if s.Status in ("Available", "Full") and s.Date >= today]
    slots.sort(key=lambda s: (s.Date, s.Start_Time))

    history = (Booking.query.filter_by(Student_ID=user.User_ID)
               .order_by(Booking.Booking_Date.desc()).all())
    booked_exam_ids = {b.Slot.Examination_ID for b in history if b.Status in ("Booked", "Completed")}
    upcoming = sorted([b for b in history if b.Status == "Booked" and b.Slot.Date >= today],
                      key=lambda b: (b.Slot.Date, b.Slot.Start_Time))

    return render_template(
        "student.html", user=user, exams=exams, slots=slots,
        courses=Course.query.order_by(Course.Course_Code).all(), types=EXAM_TYPES,
        q=q, etype=etype, course_id=course_id,
        booked_exam_ids=booked_exam_ids, upcoming=upcoming, history=history,
        results=student_results(user.User_ID), total=booking_total, now=datetime.now())


@app.route("/student/slots/<int:slot_id>/book", methods=["POST"])
@role_required("Student")
def student_book(user, slot_id):
    slot = db.get_or_404(Examination_Slot, slot_id)
    exam = slot.Examination

    if not booking_open(exam):
        flash("Booking is not open for this examination.")
        return back_to("student_dashboard", "slots")

    # Prevent duplicate bookings for the same examination
    duplicate = (Booking.query.join(Examination_Slot)
                 .filter(Booking.Student_ID == user.User_ID,
                         Examination_Slot.Examination_ID == exam.Examination_ID,
                         Booking.Status.in_(["Booked", "Completed"])).first())
    if duplicate:
        flash("You have already booked a slot for this examination.")
        return back_to("student_dashboard", "slots")

    # Prevent overbooking
    if slot.Status != "Available" or slot.Available_Seats <= 0 or slot.Date < date.today():
        flash("Sorry, this slot is full or unavailable.")
        return back_to("student_dashboard", "slots")

    db.session.add(Booking(Student_ID=user.User_ID, Slot_ID=slot.Slot_ID, Status="Booked"))
    slot.Available_Seats -= 1
    refresh_slot_status(slot)  # closes the slot automatically when full
    db.session.commit()

    flash("Slot booked successfully.")
    return back_to("student_dashboard", "upcoming")


@app.route("/student/bookings/<int:booking_id>/cancel", methods=["POST"])
@role_required("Student")
def student_cancel(user, booking_id):
    booking = db.get_or_404(Booking, booking_id)
    if booking.Student_ID != user.User_ID:
        abort(403)

    slot = booking.Slot
    if booking.Status != "Booked":
        flash("Only active bookings can be cancelled.")
    elif datetime.now() > slot.Examination.Slot_Booking_End_Date:
        flash("The booking deadline has passed. You can no longer cancel.")
    else:
        booking.Status = "Cancelled"
        slot.Available_Seats += 1
        refresh_slot_status(slot)  # reopens a slot that was Full
        db.session.commit()
        flash("Booking cancelled.")
    return back_to("student_dashboard", "history")


@app.route("/student/profile", methods=["POST"])
@role_required("Student")
def student_profile(user):
    name = request.form.get("Name", "").strip()
    email = request.form.get("Email", "").strip().lower()
    new_password = request.form.get("New_Password", "")

    if not name or not email:
        flash("Name and email are required.")
    elif User.query.filter(User.Email == email, User.User_ID != user.User_ID).first():
        flash("That email is already used by another account.")
    elif new_password and len(new_password) < 6:
        flash("New password must be at least 6 characters.")
    else:
        user.Name, user.Email = name, email
        if new_password:
            user.Password = generate_password_hash(new_password)
        db.session.commit()
        flash("Profile updated.")
    return back_to("student_dashboard", "profile")


if __name__ == "__main__":
    app.run(debug=True)
