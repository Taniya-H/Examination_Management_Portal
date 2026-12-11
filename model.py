
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

db = SQLAlchemy()


# 1. USER
# Stores Admin, Examiner and Student accounts

class User(UserMixin, db.Model):
    __tablename__ = "User"

    User_ID = db.Column(db.Integer, primary_key=True)
    Name = db.Column(db.String(100), nullable=False)
    Email = db.Column(db.String(120), unique=True, nullable=False)
    Password = db.Column(db.String(255), nullable=False)
    Role = db.Column(db.String(20), nullable=False)
    Is_Active = db.Column(db.Boolean, default=True, nullable=False)
    Is_Approved = db.Column(db.Boolean, default=False, nullable=False)

    def get_id(self):
        return str(self.User_ID)

    @property
    def is_active(self):
        return bool(self.Is_Active)

    Examiner_Profile = db.relationship(
        "Examiner_Profile",
        back_populates="User",
        uselist=False
    )

    Bookings = db.relationship(
        "Booking",
        back_populates="Student"
    )



# 2. COURSE

class Course(db.Model):

    __tablename__ = "Course"

    Course_ID = db.Column(db.Integer, primary_key=True)
    Course_Code = db.Column(db.String(20), unique=True, nullable=False)
    Course_Name = db.Column(db.String(100), nullable=False)
    Description = db.Column(db.Text, nullable=False)
    Status = db.Column(db.String(20), nullable=False)

    Examinations = db.relationship(
        "Examination",
        back_populates="Course"
    )


# 3. EXAMINATION

class Examination(db.Model):

    __tablename__ = "Examination"

    Examination_ID = db.Column(db.Integer, primary_key=True)

    Course_ID = db.Column(
        db.Integer,
        db.ForeignKey("Course.Course_ID"),
        nullable=False
    )

    Examination_Name = db.Column(db.String(100), nullable=False)
    Examination_Type = db.Column(db.String(30), nullable=False)

    Duration = db.Column(db.Integer, nullable=False)
    Maximum_Marks = db.Column(db.Float, nullable=False)

    Slot_Creation_Start_Date = db.Column(db.DateTime, nullable=False)
    Slot_Creation_End_Date = db.Column(db.DateTime, nullable=False)

    Slot_Booking_Start_Date = db.Column(db.DateTime, nullable=False)
    Slot_Booking_End_Date = db.Column(db.DateTime, nullable=False)

    Status = db.Column(db.String(30), default="Draft", nullable=False)

    Course = db.relationship(
        "Course",
        back_populates="Examinations"
    )

    Rubrics = db.relationship(
        "Examination_Rubric",
        back_populates="Examination"
    )

    Slots = db.relationship(
        "Examination_Slot",
        back_populates="Examination"
    )


# 4. EXAMINATION RUBRIC

class Examination_Rubric(db.Model):

    __tablename__ = "Examination_Rubric"

    Rubric_ID = db.Column(db.Integer, primary_key=True)

    Examination_ID = db.Column(
        db.Integer,
        db.ForeignKey("Examination.Examination_ID"),
        nullable=False
    )

    Criterion_Name = db.Column(db.String(100), nullable=False)
    Maximum_Marks = db.Column(db.Float, nullable=False)
    Weightage = db.Column(db.Float, nullable=False)
    Description = db.Column(db.Text, nullable=False)

    Examination = db.relationship(
        "Examination",
        back_populates="Rubrics"
    )

    Evaluations = db.relationship(
        "Evaluation",
        back_populates="Rubric"
    )


# 5. EXAMINATION SLOT

class Examination_Slot(db.Model):

    __tablename__ = "Examination_Slot"

    Slot_ID = db.Column(db.Integer, primary_key=True)

    Examination_ID = db.Column(
        db.Integer,
        db.ForeignKey("Examination.Examination_ID"),
        nullable=False
    )

    Examiner_ID = db.Column(
        db.Integer,
        db.ForeignKey("Examiner_Profile.Examiner_ID"),
        nullable=False
    )

    Date = db.Column(db.Date, nullable=False)
    Start_Time = db.Column(db.Time, nullable=False)
    End_Time = db.Column(db.Time, nullable=False)

    Maximum_Student_Capacity = db.Column(db.Integer, nullable=False)
    Available_Seats = db.Column(db.Integer, nullable=False)

    Status = db.Column(db.String(20), default="Available", nullable=False)

    __table_args__ = (

        db.CheckConstraint(
            "Maximum_Student_Capacity > 0",
            name="check_realistic_capacity"
        ),

        db.CheckConstraint(
            "Available_Seats >= 0 AND Available_Seats <= Maximum_Student_Capacity",
            name="check_available_seats"
        )
    )

    Examination = db.relationship(
        "Examination",
        back_populates="Slots"
    )

    Examiner = db.relationship(
        "Examiner_Profile",
        back_populates="Slots"
    )

    Bookings = db.relationship(
        "Booking",
        back_populates="Slot"
    )


# 6. BOOKING

class Booking(db.Model):

    __tablename__ = "Booking"

    Booking_ID = db.Column(db.Integer, primary_key=True)

    Student_ID = db.Column(
        db.Integer,
        db.ForeignKey("User.User_ID"),
        nullable=False
    )

    Slot_ID = db.Column(
        db.Integer,
        db.ForeignKey("Examination_Slot.Slot_ID"),
        nullable=False
    )

    Booking_Date = db.Column(
        db.DateTime,
        default=datetime.now,
        nullable=False
    )

    Status = db.Column(db.String(20), default="Booked", nullable=False)

    Student = db.relationship(
        "User",
        back_populates="Bookings"
    )

    Slot = db.relationship(
        "Examination_Slot",
        back_populates="Bookings"
    )

    Evaluations = db.relationship(
        "Evaluation",
        back_populates="Booking"
    )


# 7. EXAMINER PROFILE

class Examiner_Profile(db.Model):

    __tablename__ = "Examiner_Profile"

    Examiner_ID = db.Column(
        db.Integer,
        db.ForeignKey("User.User_ID"),
        primary_key=True
    )

    Name = db.Column(db.String(100), nullable=False)
    Contact_Details = db.Column(db.String(30), nullable=False)
    Department = db.Column(db.String(100), nullable=False)
    Status = db.Column(db.String(20), default="Pending", nullable=False)

    User = db.relationship(
        "User",
        back_populates="Examiner_Profile"
    )

    Slots = db.relationship(
        "Examination_Slot",
        back_populates="Examiner"
    )

    Evaluations = db.relationship(
        "Evaluation",
        back_populates="Examiner"
    )


# 8. EVALUATION
# Additional table to store marks and remarks

class Evaluation(db.Model):

    __tablename__ = "Evaluation"

    Evaluation_ID = db.Column(db.Integer, primary_key=True)

    Booking_ID = db.Column(
        db.Integer,
        db.ForeignKey("Booking.Booking_ID"),
        nullable=False
    )

    Rubric_ID = db.Column(
        db.Integer,
        db.ForeignKey("Examination_Rubric.Rubric_ID"),
        nullable=False
    )

    Examiner_ID = db.Column(
        db.Integer,
        db.ForeignKey("Examiner_Profile.Examiner_ID"),
        nullable=False
    )

    Marks_Awarded = db.Column(db.Float, nullable=False)
    Remarks = db.Column(db.Text)

    Evaluated_At = db.Column(
        db.DateTime,
        default=datetime.now,
        nullable=False
    )

    __table_args__ = (

        db.UniqueConstraint(
            "Booking_ID",
            "Rubric_ID",
            name="unique_booking_rubric"
        ),

        db.CheckConstraint(
            "Marks_Awarded >= 0",
            name="check_nonnegative_marks"
        )
    )

    Booking = db.relationship(
        "Booking",
        back_populates="Evaluations"
    )

    Rubric = db.relationship(
        "Examination_Rubric",
        back_populates="Evaluations"
    )

    Examiner = db.relationship(
        "Examiner_Profile",
        back_populates="Evaluations"
    )
