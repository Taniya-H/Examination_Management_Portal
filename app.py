# Examination Management Portal (EMP) - main Flask application
import os
from datetime import datetime, date, time
from functools import wraps

from flask import (Flask, render_template, redirect, url_for, request, session, flash, abort)
from sqlalchemy import or_
from werkzeug.security import generate_password_hash, check_password_hash

# Local import of the database models
from model import (db, User, Course, Examination, Examination_Rubric, Examination_Slot, Booking, Examiner_Profile, Evaluation)

app = Flask(__name__, instance_relative_config=True)

app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///project.db"
# Needed for session (login) and flash messages
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")

db.init_app(app)

# Tables are created programmatically (no manual DB creation)
with app.app_context():
    db.create_all()


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
EXAM_TYPES = ["Viva", "Practical", "Project Demo", "Assessment"]
EXAM_STATUSES = ["Draft", "Slot Creation", "Booking Open", "Closed", "Completed"]
COURSE_STATUSES = ["Active", "Inactive"]


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------
def current_user():
    """Return the logged-in User object (or None)."""
    uid = session.get("user_id")
    return db.session.get(User, uid) if uid else None


def home_for(user):
    """Dashboard endpoint for each role."""
    return {
        "Admin": "admin_dashboard",
        "Examiner": "examiner_dashboard",
        "Student": "student_dashboard",
    }[user.Role]


def role_required(role):
    """Decorator: only lets a logged-in user with the given role in.
    The decorated view receives the user as its first argument."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                flash("Please log in first.")
                return redirect(url_for("auth"))
            if not user.Is_Active:
                session.clear()
                flash("Your account is inactive.")
                return redirect(url_for("auth"))
            if user.Role != role:
                abort(403)
            if role == "Examiner" and not user.Is_Approved:
                session.clear()
                flash("Your account is awaiting Admin approval.")
                return redirect(url_for("auth"))
            return view(user, *args, **kwargs)
        return wrapped
    return decorator


def parse_datetime(value):
    """Parse an <input type='datetime-local'> value."""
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


def active_bookings(slot):
    """Bookings of a slot that are not cancelled."""
    return [b for b in slot.Bookings if b.Status != "Cancelled"]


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
    """Slots can be updated/removed only before booking starts."""
    exam = slot.Examination
    return (exam.Status in ("Draft", "Slot Creation")
            and datetime.now() < exam.Slot_Booking_Start_Date
            and len(active_bookings(slot)) == 0)


def examiner_has_clash(examiner_id, slot_date, start, end, ignore_slot_id=None):
    """True if the examiner already has a slot overlapping this time."""
    query = Examination_Slot.query.filter_by(Examiner_ID=examiner_id, Date=slot_date)
    for s in query.all():
        if s.Slot_ID == ignore_slot_id or s.Status == "Cancelled":
            continue
        if start < s.End_Time and s.Start_Time < end:
            return True
    return False


def refresh_slot_status(slot):
    """Keep slot status in sync with its seats."""
    if slot.Status in ("Cancelled", "Completed"):
        return
    slot.Status = "Full" if slot.Available_Seats <= 0 else "Available"


def booking_total(booking):
    """Total marks awarded for a booking."""
    return sum(e.Marks_Awarded for e in booking.Evaluations)


def read_exam_form(form):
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
    if None in (sc_start, sc_end, sb_start, sb_end):
        return None, "Please fill in all four timeline dates."
    if sc_end <= sc_start or sb_end <= sb_start:
        return None, "An end date must be after its start date."

    return dict(
        Course_ID=course_id, Examination_Name=name, Examination_Type=etype,
        Duration=duration, Maximum_Marks=max_marks,
        Slot_Creation_Start_Date=sc_start, Slot_Creation_End_Date=sc_end,
        Slot_Booking_Start_Date=sb_start, Slot_Booking_End_Date=sb_end,
    ), None


def id_or_text(column, id_column, q):
    """Search condition: match by name (contains) or by exact ID."""
    conditions = [column.ilike(f"%{q}%")]
    if q.isdigit():
        conditions.append(id_column == int(q))
    return or_(*conditions)


# ---------------------------------------------------------------------------
# Error pages
# ---------------------------------------------------------------------------
@app.errorhandler(403)
def forbidden(e):
    return "403 - You do not have permission to view this page.", 403


@app.errorhandler(404)
def not_found(e):
    return "404 - Page not found.", 404


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    user = current_user()
    if user:
        return redirect(url_for(home_for(user)))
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

    session.clear()
    session["user_id"] = user.User_ID
    session["role"] = user.Role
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
    # These two are only needed for examiners; defaults keep the form simple
    contact = request.form.get("Contact_Details", "").strip() or "Not provided"
    department = request.form.get("Department", "").strip() or "Not provided"

    if role not in ("Examiner", "Student"):
        flash("Please choose Examiner or Student.")
        return redirect(url_for("auth"))
    if not name or not email or not password:
        flash("All fields are required.")
        return redirect(url_for("auth"))
    if len(password) < 6:
        flash("Password must be at least 6 characters.")
        return redirect(url_for("auth"))
    if password != confirm:
        flash("Passwords do not match.")
        return redirect(url_for("auth"))
    if User.query.filter_by(Email=email).first():
        flash("An account with this email already exists.")
        return redirect(url_for("auth"))

    # Students are approved immediately, examiners need Admin approval
    user = User(Name=name, Email=email,
                Password=generate_password_hash(password),
                Role=role, Is_Active=True,
                Is_Approved=(role == "Student"))
    db.session.add(user)
    db.session.flush()  # gives user.User_ID

    if role == "Examiner":
        db.session.add(Examiner_Profile(
            Examiner_ID=user.User_ID, Name=name,
            Contact_Details=contact, Department=department,
            Status="Pending"))

    db.session.commit()

    if role == "Examiner":
        flash("Registered! You can log in once the Admin approves your account.")
    else:
        flash("Registered! You can now log in.")
    return redirect(url_for("auth"))


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("auth"))


# ---------------------------------------------------------------------------
# ADMIN - dashboard
# ---------------------------------------------------------------------------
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
    pending = Examiner_Profile.query.filter_by(Status="Pending").all()
    return render_template("admin.html", user=user, stats=stats, pending=pending)


# ---------------------------------------------------------------------------
# ADMIN - courses
# ---------------------------------------------------------------------------
@app.route("/admin/courses", methods=["GET", "POST"])
@role_required("Admin")
def admin_courses(user):
    if request.method == "POST":
        code = request.form.get("Course_Code", "").strip().upper()
        name = request.form.get("Course_Name", "").strip()
        desc = request.form.get("Description", "").strip()
        status = request.form.get("Status", "Active")

        if not code or not name or not desc or status not in COURSE_STATUSES:
            flash("All course fields are required.")
        elif Course.query.filter_by(Course_Code=code).first():
            flash("A course with this code already exists.")
        else:
            db.session.add(Course(Course_Code=code, Course_Name=name,
                                  Description=desc, Status=status))
            db.session.commit()
            flash("Course created.")
        return redirect(url_for("admin_courses"))

    courses = Course.query.order_by(Course.Course_Code).all()
    return render_template("admin/courses.html", user=user, courses=courses, statuses=COURSE_STATUSES)


@app.route("/admin/courses/<int:course_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def admin_edit_course(user, course_id):
    course = db.get_or_404(Course, course_id)

    if request.method == "POST":
        code = request.form.get("Course_Code", "").strip().upper()
        name = request.form.get("Course_Name", "").strip()
        desc = request.form.get("Description", "").strip()
        status = request.form.get("Status", "Active")

        clash = Course.query.filter(Course.Course_Code == code, Course.Course_ID != course_id).first()
        if not code or not name or not desc or status not in COURSE_STATUSES:
            flash("All course fields are required.")
        elif clash:
            flash("Another course already uses this code.")
        else:
            course.Course_Code, course.Course_Name = code, name
            course.Description, course.Status = desc, status
            db.session.commit()
            flash("Course updated.")
            return redirect(url_for("admin_courses"))

    return render_template("admin/edit_course.html", user=user, course=course, statuses=COURSE_STATUSES)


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
    return redirect(url_for("admin_courses"))


# ---------------------------------------------------------------------------
# ADMIN - examinations
# ---------------------------------------------------------------------------
@app.route("/admin/exams")
@role_required("Admin")
def admin_exams(user):
    exams = Examination.query.order_by(Examination.Examination_ID.desc()).all()
    return render_template("admin/exams.html", user=user, exams=exams, statuses=EXAM_STATUSES)


@app.route("/admin/exams/new", methods=["GET", "POST"])
@role_required("Admin")
def admin_new_exam(user):
    courses = Course.query.filter_by(Status="Active").all()

    if request.method == "POST":
        data, error = read_exam_form(request.form)
        if error:
            flash(error)
        else:
            exam = Examination(**data, Status="Draft")
            db.session.add(exam)
            db.session.commit()
            flash("Examination created. Now add its rubrics.")
            return redirect(url_for("admin_rubrics", exam_id=exam.Examination_ID))

    return render_template("admin/exam_form.html", user=user, exam=None, courses=courses, types=EXAM_TYPES)


@app.route("/admin/exams/<int:exam_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def admin_edit_exam(user, exam_id):
    exam = db.get_or_404(Examination, exam_id)
    courses = Course.query.all()

    if request.method == "POST":
        data, error = read_exam_form(request.form)
        if error:
            flash(error)
        else:
            for key, value in data.items():
                setattr(exam, key, value)
            db.session.commit()
            flash("Examination updated.")
            return redirect(url_for("admin_exams"))

    return render_template("admin/exam_form.html", user=user, exam=exam, courses=courses, types=EXAM_TYPES)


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
    return redirect(url_for("admin_exams"))


@app.route("/admin/exams/<int:exam_id>/status", methods=["POST"])
@role_required("Admin")
def admin_exam_status(user, exam_id):
    """Opens/closes slot creation and student booking (and completes the exam,
    which also publishes the results)."""
    exam = db.get_or_404(Examination, exam_id)
    new_status = request.form.get("Status", "")

    if new_status not in EXAM_STATUSES:
        flash("Invalid status.")
    elif new_status == "Booking Open" and not exam.Slots:
        flash("Cannot open booking: no slots have been created yet.")
    elif new_status == "Slot Creation" and not exam.Rubrics:
        flash("Add rubrics before opening slot creation.")
    else:
        exam.Status = new_status
        db.session.commit()
        flash(f"Examination status set to '{new_status}'.")

    return redirect(request.referrer or url_for("admin_exams"))


# ---------------------------------------------------------------------------
# ADMIN - rubrics
# ---------------------------------------------------------------------------
def read_rubric_form(form, exam, ignore_rubric_id=None):
    name = form.get("Criterion_Name", "").strip()
    desc = form.get("Description", "").strip()
    max_marks = parse_number(form.get("Maximum_Marks"))
    weight = parse_number(form.get("Weightage"))

    if not name or not desc:
        return None, "Criterion name and description are required."
    if max_marks is None or max_marks <= 0:
        return None, "Maximum marks must be positive."
    if weight is None or weight < 0:
        return None, "Weightage must be zero or more."

    used = sum(r.Maximum_Marks for r in exam.Rubrics if r.Rubric_ID != ignore_rubric_id)
    if used + max_marks > exam.Maximum_Marks:
        return None, (f"Rubric marks would total {used + max_marks}, "f"more than the exam maximum of {exam.Maximum_Marks}.")

    return dict(Criterion_Name=name, Description=desc, Maximum_Marks=max_marks, Weightage=weight), None


@app.route("/admin/exams/<int:exam_id>/rubrics", methods=["GET", "POST"])
@role_required("Admin")
def admin_rubrics(user, exam_id):
    exam = db.get_or_404(Examination, exam_id)

    if request.method == "POST":
        data, error = read_rubric_form(request.form, exam)
        if error:
            flash(error)
        else:
            db.session.add(Examination_Rubric(Examination_ID=exam_id, **data))
            db.session.commit()
            flash("Rubric added.")
        return redirect(url_for("admin_rubrics", exam_id=exam_id))

    return render_template("admin/rubrics.html", user=user, exam=exam, rubrics=exam.Rubrics)


@app.route("/admin/rubrics/<int:rubric_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def admin_edit_rubric(user, rubric_id):
    rubric = db.get_or_404(Examination_Rubric, rubric_id)

    if request.method == "POST":
        data, error = read_rubric_form(request.form, rubric.Examination, ignore_rubric_id=rubric_id)
        if error:
            flash(error)
        else:
            for key, value in data.items():
                setattr(rubric, key, value)
            db.session.commit()
            flash("Rubric updated.")
            return redirect(url_for("admin_rubrics", exam_id=rubric.Examination_ID))

    return render_template("admin/edit_rubric.html", user=user, rubric=rubric)


@app.route("/admin/rubrics/<int:rubric_id>/delete", methods=["POST"])
@role_required("Admin")
def admin_delete_rubric(user, rubric_id):
    rubric = db.get_or_404(Examination_Rubric, rubric_id)
    exam_id = rubric.Examination_ID
    if rubric.Evaluations:
        flash("This rubric already has evaluations and cannot be deleted.")
    else:
        db.session.delete(rubric)
        db.session.commit()
        flash("Rubric removed.")
    return redirect(url_for("admin_rubrics", exam_id=exam_id))


# ---------------------------------------------------------------------------
# ADMIN - examiners and students
# ---------------------------------------------------------------------------
@app.route("/admin/examiners", methods=["GET", "POST"])
@role_required("Admin")
def admin_examiners(user):
    """List examiners, and let the Admin add a new (pre-approved) one."""
    if request.method == "POST":
        name = request.form.get("Name", "").strip()
        email = request.form.get("Email", "").strip().lower()
        password = request.form.get("Password", "")
        contact = request.form.get("Contact_Details", "").strip()
        dept = request.form.get("Department", "").strip()

        if not all([name, email, password, contact, dept]):
            flash("All fields are required.")
        elif len(password) < 6:
            flash("Password must be at least 6 characters.")
        elif User.query.filter_by(Email=email).first():
            flash("An account with this email already exists.")
        else:
            examiner = User(Name=name, Email=email, Password=generate_password_hash(password), Role="Examiner", Is_Active=True, Is_Approved=True)
            db.session.add(examiner)
            db.session.flush()
            db.session.add(Examiner_Profile(
                Examiner_ID=examiner.User_ID, Name=name,
                Contact_Details=contact, Department=dept, Status="Approved"))
            db.session.commit()
            flash("Examiner added.")
        return redirect(url_for("admin_examiners"))

    profiles = Examiner_Profile.query.order_by(Examiner_Profile.Examiner_ID).all()
    return render_template("admin/examiners.html", user=user, profiles=profiles)


@app.route("/admin/examiners/<int:examiner_id>/<action>", methods=["POST"])
@role_required("Admin")
def admin_examiner_action(user, examiner_id, action):
    profile = db.get_or_404(Examiner_Profile, examiner_id)
    examiner = profile.User

    if action == "approve":
        examiner.Is_Approved = True
        examiner.Is_Active = True
        profile.Status = "Approved"
        flash("Examiner approved.")
    elif action == "deactivate":
        examiner.Is_Active = False
        profile.Status = "Inactive"
        flash("Examiner deactivated.")
    elif action == "activate":
        examiner.Is_Active = True
        profile.Status = "Approved" if examiner.Is_Approved else "Pending"
        flash("Examiner activated.")
    else:
        abort(404)

    db.session.commit()
    return redirect(request.referrer or url_for("admin_examiners"))


@app.route("/admin/students")
@role_required("Admin")
def admin_students(user):
    students = User.query.filter_by(Role="Student").order_by(User.User_ID).all()
    return render_template("admin/students.html", user=user, students=students)


# ---------------------------------------------------------------------------
# ADMIN - slots, bookings, search
# ---------------------------------------------------------------------------
@app.route("/admin/slots")
@role_required("Admin")
def admin_slots(user):
    slots = Examination_Slot.query.order_by(Examination_Slot.Date, Examination_Slot.Start_Time).all()
    examiners = Examiner_Profile.query.filter_by(Status="Approved").all()
    return render_template("admin/slots.html", user=user, slots=slots, examiners=examiners)


@app.route("/admin/slots/<int:slot_id>/examiner", methods=["POST"])
@role_required("Admin")
def admin_change_examiner(user, slot_id):
    """Change the assigned examiner in exceptional situations."""
    slot = db.get_or_404(Examination_Slot, slot_id)
    new_id = parse_number(request.form.get("Examiner_ID"), int)
    profile = db.session.get(Examiner_Profile, new_id) if new_id else None

    if profile is None or profile.Status != "Approved":
        flash("Please choose an approved examiner.")
    elif examiner_has_clash(new_id, slot.Date, slot.Start_Time, slot.End_Time, ignore_slot_id=slot.Slot_ID):
        flash("That examiner already has a slot at this time.")
    else:
        slot.Examiner_ID = new_id
        db.session.commit()
        flash("Examiner changed.")
    return redirect(url_for("admin_slots"))


@app.route("/admin/bookings")
@role_required("Admin")
def admin_bookings(user):
    bookings = Booking.query.order_by(Booking.Booking_ID.desc()).all()
    return render_template("admin/bookings.html", user=user, bookings=bookings)


@app.route("/admin/bookings/<int:booking_id>/reschedule", methods=["GET", "POST"])
@role_required("Admin")
def admin_reschedule(user, booking_id):
    booking = db.get_or_404(Booking, booking_id)
    old_slot = booking.Slot
    exam = old_slot.Examination

    if booking.Status != "Booked":
        flash("Only bookings with status 'Booked' can be rescheduled.")
        return redirect(url_for("admin_bookings"))

    # Candidate slots: same examination, different slot, with a free seat
    options = [s for s in exam.Slots
               if s.Slot_ID != old_slot.Slot_ID
               and s.Status == "Available" and s.Available_Seats > 0]

    if request.method == "POST":
        new_slot = db.session.get(Examination_Slot, parse_number(request.form.get("Slot_ID"), int) or 0)
        if new_slot is None or new_slot not in options:
            flash("Please choose a valid slot with free seats.")
        else:
            old_slot.Available_Seats += 1
            refresh_slot_status(old_slot)
            new_slot.Available_Seats -= 1
            refresh_slot_status(new_slot)
            booking.Slot_ID = new_slot.Slot_ID
            db.session.commit()
            flash("Booking rescheduled.")
            return redirect(url_for("admin_bookings"))

    return render_template("admin/reschedule.html", user=user, booking=booking, options=options)


@app.route("/admin/search")
@role_required("Admin")
def admin_search(user):
    """Search students, examiners, examinations or bookings by name or ID."""
    q = request.args.get("q", "").strip()
    kind = request.args.get("type", "students")
    results = []

    if q:
        if kind == "students":
            results = User.query.filter(
                User.Role == "Student",
                id_or_text(User.Name, User.User_ID, q)).all()
        elif kind == "examiners":
            results = Examiner_Profile.query.filter(
                id_or_text(Examiner_Profile.Name, Examiner_Profile.Examiner_ID, q)).all()
        elif kind == "examinations":
            results = Examination.query.filter(
                id_or_text(Examination.Examination_Name,
                           Examination.Examination_ID, q)).all()
        elif kind == "bookings":
            results = (Booking.query.join(Booking.Student)
                       .filter(or_(id_or_text(User.Name, User.User_ID, q),
                                   Booking.Booking_ID == (int(q) if q.isdigit() else -1)))
                       .all())

    return render_template("admin/search.html", user=user, q=q, kind=kind, results=results)


# ---------------------------------------------------------------------------
# EXAMINER
# ---------------------------------------------------------------------------
@app.route("/examiner")
@role_required("Examiner")
def examiner_dashboard(user):
    my_slots = Examination_Slot.query.filter_by(Examiner_ID=user.User_ID).all()

    # "Assigned" examinations = ones I already have slots in + ones open for slot creation
    my_exam_ids = {s.Examination_ID for s in my_slots}
    exams = Examination.query.filter(
        or_(Examination.Examination_ID.in_(my_exam_ids) if my_exam_ids else False,
            Examination.Status == "Slot Creation")).all()

    booked_students = 0
    pending_evaluations = 0
    for slot in my_slots:
        for b in active_bookings(slot):
            booked_students += 1
            if b.Status == "Booked":
                pending_evaluations += 1

    return render_template("examiner.html", user=user, exams=exams, slots=my_slots, booked_students=booked_students, pending_evaluations=pending_evaluations, can_create=slot_creation_open)


@app.route("/examiner/exams/<int:exam_id>/slots/new", methods=["GET", "POST"])
@role_required("Examiner")
def examiner_new_slot(user, exam_id):
    exam = db.get_or_404(Examination, exam_id)

    if not slot_creation_open(exam):
        flash("Slot creation is not open for this examination.")
        return redirect(url_for("examiner_dashboard"))

    if request.method == "POST":
        slot_date = parse_date(request.form.get("Date"))
        start = parse_time(request.form.get("Start_Time"))
        end = parse_time(request.form.get("End_Time"))
        capacity = parse_number(request.form.get("Maximum_Student_Capacity"), int)

        if None in (slot_date, start, end) or capacity is None:
            flash("Please fill in all slot fields correctly.")
        elif end <= start:
            flash("End time must be after start time.")
        elif capacity <= 0:
            flash("Capacity must be at least 1.")
        elif slot_date < date.today():
            flash("Slot date cannot be in the past.")
        elif examiner_has_clash(user.User_ID, slot_date, start, end):
            flash("You already have a slot overlapping this time.")
        else:
            db.session.add(Examination_Slot(
                Examination_ID=exam_id, Examiner_ID=user.User_ID,
                Date=slot_date, Start_Time=start, End_Time=end,
                Maximum_Student_Capacity=capacity, Available_Seats=capacity,
                Status="Available"))
            db.session.commit()
            flash("Slot created.")
            return redirect(url_for("examiner_dashboard"))

    return render_template("examiner/slot_form.html", user=user, exam=exam, slot=None)


@app.route("/examiner/slots/<int:slot_id>/edit", methods=["GET", "POST"])
@role_required("Examiner")
def examiner_edit_slot(user, slot_id):
    slot = db.get_or_404(Examination_Slot, slot_id)
    if slot.Examiner_ID != user.User_ID:
        abort(403)
    if not slot_editable(slot):
        flash("This slot can no longer be updated (booking has started or it has bookings).")
        return redirect(url_for("examiner_dashboard"))

    if request.method == "POST":
        slot_date = parse_date(request.form.get("Date"))
        start = parse_time(request.form.get("Start_Time"))
        end = parse_time(request.form.get("End_Time"))
        capacity = parse_number(request.form.get("Maximum_Student_Capacity"), int)

        if None in (slot_date, start, end) or capacity is None:
            flash("Please fill in all slot fields correctly.")
        elif end <= start:
            flash("End time must be after start time.")
        elif capacity <= 0:
            flash("Capacity must be at least 1.")
        elif examiner_has_clash(user.User_ID, slot_date, start, end, ignore_slot_id=slot.Slot_ID):
            flash("You already have a slot overlapping this time.")
        else:
            slot.Date, slot.Start_Time, slot.End_Time = slot_date, start, end
            slot.Maximum_Student_Capacity = capacity
            slot.Available_Seats = capacity  # no bookings yet
            slot.Status = "Available"
            db.session.commit()
            flash("Slot updated.")
            return redirect(url_for("examiner_dashboard"))

    return render_template("examiner/slot_form.html", user=user, exam=slot.Examination, slot=slot)


@app.route("/examiner/slots/<int:slot_id>/delete", methods=["POST"])
@role_required("Examiner")
def examiner_delete_slot(user, slot_id):
    slot = db.get_or_404(Examination_Slot, slot_id)
    if slot.Examiner_ID != user.User_ID:
        abort(403)
    if not slot_editable(slot):
        flash("This slot can no longer be removed (booking has started or it has bookings).")
    else:
        # remove any old cancelled bookings first (foreign key)
        for b in list(slot.Bookings):
            db.session.delete(b)
        db.session.delete(slot)
        db.session.commit()
        flash("Slot removed.")
    return redirect(url_for("examiner_dashboard"))


@app.route("/examiner/slots/<int:slot_id>/students")
@role_required("Examiner")
def examiner_slot_students(user, slot_id):
    slot = db.get_or_404(Examination_Slot, slot_id)
    if slot.Examiner_ID != user.User_ID:
        abort(403)
    return render_template("examiner/slot_students.html", user=user, slot=slot, bookings=active_bookings(slot), total=booking_total)


@app.route("/examiner/bookings/<int:booking_id>/evaluate", methods=["GET", "POST"])
@role_required("Examiner")
def examiner_evaluate(user, booking_id):
    booking = db.get_or_404(Booking, booking_id)
    slot = booking.Slot

    # An examiner may evaluate only students booked into their own slots
    if slot.Examiner_ID != user.User_ID:
        abort(403)
    if booking.Status == "Cancelled":
        flash("This booking was cancelled.")
        return redirect(url_for("examiner_slot_students", slot_id=slot.Slot_ID))

    exam = slot.Examination
    rubrics = exam.Rubrics
    if not rubrics:
        flash("This examination has no rubrics yet. Ask the Admin to add them.")
        return redirect(url_for("examiner_slot_students", slot_id=slot.Slot_ID))

    existing = {e.Rubric_ID: e for e in booking.Evaluations}

    if request.method == "POST":
        entries = {}
        for r in rubrics:
            marks = parse_number(request.form.get(f"marks_{r.Rubric_ID}"))
            remarks = request.form.get(f"remarks_{r.Rubric_ID}", "").strip()
            if marks is None or marks < 0 or marks > r.Maximum_Marks:
                flash(f"Marks for '{r.Criterion_Name}' must be between 0 and {r.Maximum_Marks}.")
                return redirect(url_for("examiner_evaluate", booking_id=booking_id))
            entries[r.Rubric_ID] = (marks, remarks)

        for r in rubrics:
            marks, remarks = entries[r.Rubric_ID]
            ev = existing.get(r.Rubric_ID)
            if ev:
                ev.Marks_Awarded, ev.Remarks = marks, remarks
                ev.Evaluated_At = datetime.utcnow()
            else:
                db.session.add(Evaluation(
                    Booking_ID=booking_id, Rubric_ID=r.Rubric_ID,
                    Examiner_ID=user.User_ID, Marks_Awarded=marks,
                    Remarks=remarks))

        booking.Status = "Completed"

        # Mark the slot Completed once every active booking is evaluated
        db.session.flush()
        if all(b.Status == "Completed" for b in active_bookings(slot)):
            slot.Status = "Completed"

        db.session.commit()
        flash("Marks and remarks submitted.")
        return redirect(url_for("examiner_slot_students", slot_id=slot.Slot_ID))

    return render_template("examiner/evaluate.html", user=user, booking=booking, exam=exam, rubrics=rubrics, existing=existing)


# ---------------------------------------------------------------------------
# STUDENT
# ---------------------------------------------------------------------------
def student_results(student_id):
    """Evaluated bookings of a student whose examination results are published."""
    bookings = (Booking.query.filter_by(Student_ID=student_id, Status="Completed")
                .order_by(Booking.Booking_ID.desc()).all())
    return [b for b in bookings if b.Slot.Examination.Status == "Completed"]


@app.route("/student")
@role_required("Student")
def student_dashboard(user):
    today = date.today()
    exams = Examination.query.filter_by(Status="Booking Open").all()
    slots = (Examination_Slot.query
             .join(Examination)
             .filter(Examination.Status == "Booking Open",
                     Examination_Slot.Status == "Available",
                     Examination_Slot.Date >= today)
             .order_by(Examination_Slot.Date).all())

    my_bookings = Booking.query.filter_by(Student_ID=user.User_ID).all()
    booked = [b for b in my_bookings if b.Status == "Booked"]
    upcoming = [b for b in booked if b.Slot.Date >= today]

    return render_template("student.html", user=user, exams=exams, slots=slots, upcoming=upcoming, booked=booked, results=student_results(user.User_ID), total=booking_total)


@app.route("/student/exams")
@role_required("Student")
def student_exams(user):
    """Search and filter available examinations."""
    q = request.args.get("q", "").strip()
    etype = request.args.get("type", "")
    course_id = parse_number(request.args.get("course"), int)

    query = (Examination.query.join(Course).filter(Examination.Status == "Booking Open"))
    if q:
        query = query.filter(or_(Examination.Examination_Name.ilike(f"%{q}%"), Course.Course_Name.ilike(f"%{q}%"), Course.Course_Code.ilike(f"%{q}%")))
    if etype in EXAM_TYPES:
        query = query.filter(Examination.Examination_Type == etype)
    if course_id:
        query = query.filter(Examination.Course_ID == course_id)

    return render_template("student/exams.html", user=user, exams=query.all(), courses=Course.query.all(), types=EXAM_TYPES, q=q, etype=etype, course_id=course_id)


@app.route("/student/exams/<int:exam_id>")
@role_required("Student")
def student_exam_detail(user, exam_id):
    exam = db.get_or_404(Examination, exam_id)
    my_booking = (Booking.query.join(Examination_Slot).filter(Booking.Student_ID == user.User_ID, Examination_Slot.Examination_ID == exam_id,Booking.Status.in_(["Booked", "Completed"])) .first())
    return render_template("student/exam_detail.html", user=user, exam=exam, slots=exam.Slots, my_booking=my_booking, is_open=booking_open(exam))


@app.route("/student/slots/<int:slot_id>/book", methods=["POST"])
@role_required("Student")
def student_book(user, slot_id):
    slot = db.get_or_404(Examination_Slot, slot_id)
    exam = slot.Examination
    back = url_for("student_exam_detail", exam_id=exam.Examination_ID)

    if not booking_open(exam):
        flash("Booking is not open for this examination.")
        return redirect(back)

    # Prevent duplicate bookings for the same examination
    duplicate = (Booking.query.join(Examination_Slot).filter(Booking.Student_ID == user.User_ID, Examination_Slot.Examination_ID == exam.Examination_ID, Booking.Status.in_(["Booked", "Completed"])).first())
    if duplicate:
        flash("You have already booked a slot for this examination.")
        return redirect(back)

    # Prevent overbooking
    if slot.Status != "Available" or slot.Available_Seats <= 0:
        flash("Sorry, this slot is full or unavailable.")
        return redirect(back)

    db.session.add(Booking(Student_ID=user.User_ID, Slot_ID=slot.Slot_ID, Status="Booked"))
    slot.Available_Seats -= 1
    refresh_slot_status(slot)  # closes the slot automatically when full
    db.session.commit()

    flash("Slot booked successfully.")
    return redirect(url_for("student_bookings"))


@app.route("/student/bookings/<int:booking_id>/cancel", methods=["POST"])
@role_required("Student")
def student_cancel(user, booking_id):
    booking = db.get_or_404(Booking, booking_id)
    if booking.Student_ID != user.User_ID:
        abort(403)

    slot = booking.Slot
    exam = slot.Examination

    if booking.Status != "Booked":
        flash("Only active bookings can be cancelled.")
    elif datetime.now() > exam.Slot_Booking_End_Date:
        flash("The booking deadline has passed. You can no longer cancel.")
    else:
        booking.Status = "Cancelled"
        slot.Available_Seats += 1
        refresh_slot_status(slot)  # reopen a slot that was Full
        db.session.commit()
        flash("Booking cancelled.")
    return redirect(url_for("student_bookings"))


@app.route("/student/bookings")
@role_required("Student")
def student_bookings(user):
    """Complete booking history (including cancelled ones)."""
    bookings = (Booking.query.filter_by(Student_ID=user.User_ID).order_by(Booking.Booking_Date.desc()).all())
    return render_template("student/bookings.html", user=user, bookings=bookings,now=datetime.now())


@app.route("/student/results")
@role_required("Student")
def student_results_page(user):
    return render_template("student/results.html", user=user,results=student_results(user.User_ID),total=booking_total)


@app.route("/student/profile", methods=["GET", "POST"])
@role_required("Student")
def student_profile(user):
    if request.method == "POST":
        name = request.form.get("Name", "").strip()
        email = request.form.get("Email", "").strip().lower()
        new_password = request.form.get("New_Password", "")

        clash = User.query.filter(User.Email == email, User.User_ID != user.User_ID).first()
        if not name or not email:
            flash("Name and email are required.")
        elif clash:
            flash("That email is already used by another account.")
        elif new_password and len(new_password) < 6:
            flash("New password must be at least 6 characters.")
        else:
            user.Name, user.Email = name, email
            if new_password:
                user.Password = generate_password_hash(new_password)
            db.session.commit()
            flash("Profile updated.")
            return redirect(url_for("student_profile"))

    return render_template("student/profile.html", user=user)


if __name__ == "__main__":
    app.run(debug=True)