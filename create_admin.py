from app import app
from models import db, User

with app.app_context():

    db.create_all()

    admin = User.query.filter_by(Role="Admin").first()

    if admin is None:

        admin = User(
            Name="Admin",
            Email="admin@example.com",
            Password="admin123",
            Role="Admin",
            Is_Active=True,
            Is_Approved=True
        )

        db.session.add(admin)
        db.session.commit()

        print("Admin created successfully!")

    else:
        print("Admin already exists!")