# Creates the default Admin account (app.py also does this automatically on start).
from werkzeug.security import generate_password_hash

from app import app, ADMIN_EMAIL, ADMIN_PASSWORD
from model import db, User

with app.app_context():
    db.create_all()

    admin = User.query.filter_by(Role="Admin").first()

    if admin is None:
        admin = User(
            Name="Admin",
            Email=ADMIN_EMAIL,
            Password=generate_password_hash(ADMIN_PASSWORD),  # never store plain passwords
            Role="Admin",
            Is_Active=True,
            Is_Approved=True
        )
        db.session.add(admin)
        db.session.commit()
        print("Admin created successfully!")
    else:
        print("Admin already exists:", admin.Email)
