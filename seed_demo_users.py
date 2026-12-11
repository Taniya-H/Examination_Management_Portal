from datetime import date, datetime, time, timedelta
from werkzeug.security import generate_password_hash

from model import (
    db,
    User,
    Course,
    Examination,
    Examination_Rubric,
    Examination_Slot,
    Booking,
    Examiner_Profile,
    Evaluation,
)


# app.py creates the primary admin before calling this seeder.
# These are 6 additional admins, 7 teachers (Role="Examiner"), and 7 students.
DEMO_USERS = [
    # Additional admins
    ("Operations Admin", "admin2@example.com", "Admin123", "Admin", None, None),
    ("Academic Admin", "admin3@example.com", "Admin123", "Admin", None, None),
    ("Records Admin", "admin4@example.com", "Admin123", "Admin", None, None),
    ("Examination Admin", "admin5@example.com", "Admin123", "Admin", None, None),
    ("Department Admin", "admin6@example.com", "Admin123", "Admin", None, None),
    ("Demo Admin", "admin7@example.com", "Admin123", "Admin", None, None),

    # Teachers are stored with the role "Examiner" in this project.
    ("Priya Sharma", "priya.teacher@example.com", "Teacher123", "Examiner", "9000000001", "Computer Science"),
    ("Arjun Das", "arjun.teacher@example.com", "Teacher123", "Examiner", "9000000002", "Mathematics"),
    ("Sneha Roy", "sneha.teacher@example.com", "Teacher123", "Examiner", "9000000003", "Physics"),
    ("Rohan Sen", "rohan.teacher@example.com", "Teacher123", "Examiner", "9000000004", "Chemistry"),
    ("Ananya Bose", "ananya.teacher@example.com", "Teacher123", "Examiner", "9000000005", "Information Technology"),
    ("Vikram Patel", "vikram.teacher@example.com", "Teacher123", "Examiner", "9000000006", "Statistics"),
    ("Kavya Nair", "kavya.teacher@example.com", "Teacher123", "Examiner", "9000000007", "Electronics"),

    # Students
    ("Riya Sen", "riya.student@example.com", "Student123", "Student", None, None),
    ("Kabir Roy", "kabir.student@example.com", "Student123", "Student", None, None),
    ("Meera Das", "meera.student@example.com", "Student123", "Student", None, None),
    ("Aarav Mukherjee", "aarav.student@example.com", "Student123", "Student", None, None),
    ("Diya Ghosh", "diya.student@example.com", "Student123", "Student", None, None),
    ("Ishaan Gupta", "ishaan.student@example.com", "Student123", "Student", None, None),
    ("Sana Khan", "sana.student@example.com", "Student123", "Student", None, None),
]


COURSES = [
    ("CS101", "Introduction to Programming", "Core programming concepts and problem solving."),
    ("DS201", "Data Science Fundamentals", "Data analysis, statistics and introductory machine learning."),
    ("MA101", "Discrete Mathematics", "Mathematical foundations for computing."),
    ("PH101", "Applied Physics", "Physics concepts and practical laboratory work."),
]


def _create_users():
    users = {}

    for name, email, password, role, contact, department in DEMO_USERS:
        email = email.lower()
        user = User.query.filter_by(Email=email).first()

        if user is None:
            user = User(
                Name=name,
                Email=email,
                Password=generate_password_hash(password),
                Role=role,
                Is_Active=True,
                Is_Approved=True,
            )
            db.session.add(user)
            db.session.flush()  # Generates User_ID before the profile is added.
        elif user.Role != role:
            raise ValueError(
                f"Demo email {email} already exists with role {user.Role}, "
                f"not the expected role {role}. Resolve this account conflict first."
            )

        if role == "Examiner":
            profile = db.session.get(Examiner_Profile, user.User_ID)
            if profile is None:
                db.session.add(Examiner_Profile(
                    Examiner_ID=user.User_ID,
                    Name=name,
                    Contact_Details=contact,
                    Department=department,
                    Status="Approved",
                ))

        users[email] = user

    db.session.flush()
    return users


def _create_courses():
    courses = {}

    for code, name, description in COURSES:
        course = Course.query.filter_by(Course_Code=code).first()
        if course is None:
            course = Course(
                Course_Code=code,
                Course_Name=name,
                Description=description,
                Status="Active",
            )
            db.session.add(course)
            db.session.flush()
        courses[code] = course

    return courses


def _create_exam(course, name, exam_type, duration, maximum_marks, status,
                 slot_creation_start, slot_creation_end,
                 booking_start, booking_end):
    exam = Examination.query.filter_by(
        Course_ID=course.Course_ID,
        Examination_Name=name,
    ).first()

    if exam is None:
        exam = Examination(
            Course_ID=course.Course_ID,
            Examination_Name=name,
            Examination_Type=exam_type,
            Duration=duration,
            Maximum_Marks=maximum_marks,
            Slot_Creation_Start_Date=slot_creation_start,
            Slot_Creation_End_Date=slot_creation_end,
            Slot_Booking_Start_Date=booking_start,
            Slot_Booking_End_Date=booking_end,
            Status=status,
        )
        db.session.add(exam)
        db.session.flush()

    return exam


def _create_rubrics(exam, rubric_data):
    rubrics = []

    for criterion, maximum, weightage, description in rubric_data:
        rubric = Examination_Rubric.query.filter_by(
            Examination_ID=exam.Examination_ID,
            Criterion_Name=criterion,
        ).first()

        if rubric is None:
            rubric = Examination_Rubric(
                Examination_ID=exam.Examination_ID,
                Criterion_Name=criterion,
                Maximum_Marks=maximum,
                Weightage=weightage,
                Description=description,
            )
            db.session.add(rubric)
            db.session.flush()

        rubrics.append(rubric)

    total_marks = sum(rubric.Maximum_Marks for rubric in exam.Rubrics)
    if total_marks != exam.Maximum_Marks:
        print(
            f"WARNING: '{exam.Examination_Name}' has {total_marks} rubric marks; "
            f"its maximum is {exam.Maximum_Marks}. Check the rubric records."
        )

    return rubrics


def _create_slot(exam, examiner, slot_date, start_time, end_time, capacity, status="Available"):
    slot = Examination_Slot.query.filter_by(
        Examination_ID=exam.Examination_ID,
        Examiner_ID=examiner.User_ID,
        Date=slot_date,
        Start_Time=start_time,
    ).first()

    if slot is None:
        slot = Examination_Slot(
            Examination_ID=exam.Examination_ID,
            Examiner_ID=examiner.User_ID,
            Date=slot_date,
            Start_Time=start_time,
            End_Time=end_time,
            Maximum_Student_Capacity=capacity,
            Available_Seats=capacity,
            Status=status,
        )
        db.session.add(slot)
        db.session.flush()

    return slot


def _create_booking(student, slot, status="Booked", booking_date=None):
    # A student must not have two bookings for the same examination.
    existing_for_exam = (
        Booking.query.join(Examination_Slot)
        .filter(
            Booking.Student_ID == student.User_ID,
            Examination_Slot.Examination_ID == slot.Examination_ID,
        )
        .first()
    )

    if existing_for_exam is not None:
        return existing_for_exam

    booking = Booking(
        Student_ID=student.User_ID,
        Slot_ID=slot.Slot_ID,
        Status=status,
        Booking_Date=booking_date or datetime.now(),
    )
    db.session.add(booking)
    db.session.flush()
    return booking


def _sync_slot_seats(slot):
    active_count = Booking.query.filter(
        Booking.Slot_ID == slot.Slot_ID,
        Booking.Status != "Cancelled",
    ).count()

    if active_count > slot.Maximum_Student_Capacity:
        raise ValueError(
            f"Slot {slot.Slot_ID} has more active bookings than its capacity. "
            "Fix the existing bookings before starting the app."
        )

    slot.Available_Seats = slot.Maximum_Student_Capacity - active_count

    if slot.Status not in ("Cancelled", "Completed"):
        slot.Status = "Full" if slot.Available_Seats == 0 else "Available"


def _create_evaluations(booking, examiner, rubrics, evaluated_at):
    if booking.Status == "Cancelled":
        return

    booking.Status = "Completed"

    for rubric in rubrics:
        evaluation = Evaluation.query.filter_by(
            Booking_ID=booking.Booking_ID,
            Rubric_ID=rubric.Rubric_ID,
        ).first()

        marks = round(rubric.Maximum_Marks * 0.8, 2)
        if evaluation is None:
            evaluation = Evaluation(
                Booking_ID=booking.Booking_ID,
                Rubric_ID=rubric.Rubric_ID,
                Examiner_ID=examiner.User_ID,
                Marks_Awarded=marks,
                Remarks="Demo evaluation record.",
                Evaluated_At=evaluated_at,
            )
            db.session.add(evaluation)
        else:
            # Keep existing demo results valid for this slot and rubric.
            evaluation.Examiner_ID = examiner.User_ID
            if evaluation.Marks_Awarded < 0 or evaluation.Marks_Awarded > rubric.Maximum_Marks:
                evaluation.Marks_Awarded = marks


def seed_demo_users():
    """Create demo records across every EMP table; call inside app_context()."""
    now = datetime.now().replace(second=0, microsecond=0)
    today = date.today()

    try:
        users = _create_users()
        courses = _create_courses()

        # Timeline values are chosen so the booking-open and slot-creation
        # demonstrations work immediately after a fresh installation.
        programming = _create_exam(
            courses["CS101"], "Demo: Programming Viva", "Viva", 30, 100, "Booking Open",
            now - timedelta(days=90), now - timedelta(days=60),
            now - timedelta(days=59), now + timedelta(days=365),
        )
        data_science = _create_exam(
            courses["DS201"], "Demo: Data Science Project Demo", "Project Demo", 45, 100, "Slot Creation",
            now - timedelta(days=2), now + timedelta(days=14),
            now + timedelta(days=15), now + timedelta(days=45),
        )
        mathematics = _create_exam(
            courses["MA101"], "Demo: Mathematics Assessment", "Assessment", 30, 100, "Closed",
            now - timedelta(days=60), now - timedelta(days=50),
            now - timedelta(days=49), now - timedelta(days=1),
        )
        physics = _create_exam(
            courses["PH101"], "Demo: Physics Practical", "Practical", 45, 100, "Completed",
            now - timedelta(days=120), now - timedelta(days=110),
            now - timedelta(days=109), now - timedelta(days=100),
        )
        draft_exam = _create_exam(
            courses["CS101"], "Demo: Algorithms Midterm", "Assessment", 60, 100, "Draft",
            now + timedelta(days=5), now + timedelta(days=12),
            now + timedelta(days=13), now + timedelta(days=30),
        )

        programming_rubrics = _create_rubrics(programming, [
            ("Conceptual Understanding", 30, 30, "Understanding of the core programming concepts."),
            ("Technical Correctness", 40, 40, "Accuracy and correctness of the solution."),
            ("Communication", 30, 30, "Ability to explain the approach clearly."),
        ])
        _create_rubrics(data_science, [
            ("Problem Definition", 20, 20, "Clarity of the problem and objectives."),
            ("Methodology", 30, 30, "Suitability of the data science approach."),
            ("Implementation", 30, 30, "Quality and correctness of implementation."),
            ("Presentation", 20, 20, "Clarity of the project demonstration."),
        ])
        _create_rubrics(mathematics, [
            ("Concepts", 40, 40, "Understanding of mathematical concepts."),
            ("Problem Solving", 40, 40, "Logical approach to solving problems."),
            ("Accuracy", 20, 20, "Accuracy of calculations and final answers."),
        ])
        physics_rubrics = _create_rubrics(physics, [
            ("Procedure", 30, 30, "Correct use of the experimental procedure."),
            ("Observation", 30, 30, "Accuracy and completeness of observations."),
            ("Analysis", 20, 20, "Interpretation of experimental results."),
            ("Viva", 20, 20, "Understanding demonstrated during the viva."),
        ])
        _create_rubrics(draft_exam, [
            ("Theory", 40, 40, "Understanding of algorithms and data structures."),
            ("Application", 40, 40, "Ability to apply the concepts to problems."),
            ("Clarity", 20, 20, "Clarity of explanation."),
        ])

        # Short aliases make the foreign-key links below easier to read.
        priya = users["priya.teacher@example.com"]
        arjun = users["arjun.teacher@example.com"]
        sneha = users["sneha.teacher@example.com"]
        rohan = users["rohan.teacher@example.com"]

        riya = users["riya.student@example.com"]
        kabir = users["kabir.student@example.com"]
        meera = users["meera.student@example.com"]
        aarav = users["aarav.student@example.com"]
        diya = users["diya.student@example.com"]
        ishaan = users["ishaan.student@example.com"]
        sana = users["sana.student@example.com"]

        # Future slots for the currently bookable programming examination.
        programming_slot_1 = _create_slot(
            programming, priya, today + timedelta(days=2), time(9, 0), time(10, 0), 4
        )
        programming_slot_2 = _create_slot(
            programming, arjun, today + timedelta(days=3), time(10, 0), time(11, 0), 4
        )

        # A closed examination retains existing bookings for examiner evaluation.
        mathematics_slot = _create_slot(
            mathematics, sneha, today + timedelta(days=5), time(9, 0), time(10, 0), 4
        )

        # A completed, historical examination demonstrates published results.
        physics_slot = _create_slot(
            physics, rohan, today - timedelta(days=95), time(9, 0), time(10, 0), 4, "Completed"
        )

        # Each student is booked at most once per examination.
        _create_booking(riya, programming_slot_1)
        _create_booking(kabir, programming_slot_1)
        _create_booking(meera, programming_slot_2)

        _create_booking(aarav, mathematics_slot, "Booked", now - timedelta(days=5))
        _create_booking(diya, mathematics_slot, "Booked", now - timedelta(days=5))

        completed_1 = _create_booking(
            ishaan, physics_slot, "Completed", now - timedelta(days=108)
        )
        completed_2 = _create_booking(
            sana, physics_slot, "Completed", now - timedelta(days=108)
        )

        # Keep Available_Seats consistent with the actual non-cancelled bookings.
        for slot in (programming_slot_1, programming_slot_2, mathematics_slot, physics_slot):
            _sync_slot_seats(slot)
        physics_slot.Status = "Completed"

        # Every completed booking receives one evaluation for every rubric.
        evaluation_time = datetime.combine(today - timedelta(days=94), time(12, 0))
        _create_evaluations(completed_1, completed_1.Slot.Examiner.User,
                            physics_rubrics, evaluation_time)
        _create_evaluations(completed_2, completed_2.Slot.Examiner.User,
                            physics_rubrics, evaluation_time)

        db.session.commit()

        print("Demo data seeded successfully.")
        print("Accounts: 7 admins including the default admin, 7 examiners, 7 students.")
        print("Related data: courses, examinations, rubrics, slots, bookings and evaluations.")

    except Exception:
        db.session.rollback()
        raise
