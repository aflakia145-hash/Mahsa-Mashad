
from flask import Flask, render_template, request, redirect, url_for, session, send_from_directory
import os
import uuid
import shutil
from werkzeug.utils import secure_filename
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

# All mutable data (SQLite database and uploaded photos) lives in one data
# directory. On Render this MUST be the mounted Persistent Disk at /var/data.
# Fail clearly if a production service is missing the setting: otherwise files
# could appear to save successfully on Render's temporary filesystem.
if os.environ.get("RENDER") == "true" and not os.environ.get("MAHSA_DATA_DIR"):
    raise RuntimeError(
        "MAHSA_DATA_DIR تنظیم نشده است؛ برای حفظ اطلاعات، Persistent Disk را به /var/data وصل کنید."
    )

DATA_DIR = os.path.abspath(
    os.environ.get("MAHSA_DATA_DIR", os.path.join(app.root_path, "data"))
)
UPLOAD_FOLDER = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Migrate the bundled database and any old static/uploads files only once.
DATABASE_PATH = os.path.join(DATA_DIR, "mahsa.db")
BUNDLED_DATABASE = os.path.join(app.root_path, "mahsa.db")
if not os.path.exists(DATABASE_PATH) and os.path.isfile(BUNDLED_DATABASE):
    shutil.copy2(BUNDLED_DATABASE, DATABASE_PATH)
OLD_UPLOAD_FOLDER = os.path.join(app.static_folder or "static", "uploads")
if os.path.isdir(OLD_UPLOAD_FOLDER):
    for filename in os.listdir(OLD_UPLOAD_FOLDER):
        source = os.path.join(OLD_UPLOAD_FOLDER, filename)
        destination = os.path.join(UPLOAD_FOLDER, filename)
        if os.path.isfile(source) and not os.path.exists(destination):
            shutil.copy2(source, destination)

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # limit uploads to 8 MB
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or "local-development-only-change-before-deploy"
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + DATABASE_PATH.replace("\\", "/")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
# Give SQLite time to handle brief concurrent writes from booking/admin requests.
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"connect_args": {"timeout": 30}}
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("RENDER") == "true"

db = SQLAlchemy(app)

class Admin(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)

class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    service = db.Column(db.String(100))
    date = db.Column(db.String(30))
    status = db.Column(db.String(30), default="در انتظار")
class Service(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    price = db.Column(db.Integer, nullable=False)
    description = db.Column(db.String(300))
class GalleryImage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(200), nullable=False)
    description = db.Column(db.String(200))
class SalonInfo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(30))
    address = db.Column(db.String(300))
    instagram = db.Column(db.String(100))
    working_hours = db.Column(db.String(200))
    about = db.Column(db.String(500))
with app.app_context():
    db.create_all()

    if not Admin.query.filter_by(username="admin").first():
        initial_password = os.environ.get("ADMIN_PASSWORD")
        if not initial_password:
            raise RuntimeError("برای ساخت مدیر اولیه، متغیر محیطی ADMIN_PASSWORD را تنظیم کنید.")
        admin = Admin(
            username="admin",
            password=generate_password_hash(initial_password)
        )
        db.session.add(admin)
        db.session.commit()

@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    # Serve only files from the persistent upload directory.
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)

@app.route("/healthz")
def health_check():
    return "ok", 200

@app.route("/")
def home():
    services = Service.query.all()
    photos = GalleryImage.query.order_by(GalleryImage.id.desc()).all()
    info = SalonInfo.query.first()
    return render_template("index.html", services=services, photos=photos, info=info)

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        admin = Admin.query.filter_by(username=username).first()

        if admin and check_password_hash(admin.password, password):
            session["admin"] = admin.id
            return redirect(url_for("admin_dashboard"))

        return "نام کاربری یا رمز عبور اشتباه است."

    return render_template("admin_login.html")

@app.route("/admin")
def admin_dashboard():
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    bookings = Booking.query.order_by(Booking.id.desc()).all()
    return render_template("admin_dashboard.html", bookings=bookings)

@app.route("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("admin_login"))


@app.route("/admin/services", methods=["GET", "POST"])
def admin_services():
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        name = request.form.get("name")
        price = request.form.get("price")
        description = request.form.get("description")

        try:
            price = int(price)
            if price < 0 or not name:
                return "نام یا قیمت نامعتبر است."
        except (ValueError, TypeError):
            return "قیمت باید عدد باشد."

        service = Service(
            name=name,
            price=price,
            description=description
        )

        db.session.add(service)
        db.session.commit()

        return redirect(url_for("admin_services"))

    services = Service.query.all()
    return render_template("admin_services.html", services=services)

@app.route("/admin/services/delete/<int:service_id>")
def delete_service(service_id):
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    service = db.session.get(Service, service_id)

    if service:
        db.session.delete(service)
        db.session.commit()

    return redirect(url_for("admin_services"))
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route("/admin/gallery", methods=["GET", "POST"])
def admin_gallery():
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        file = request.files.get("photo")
        description = request.form.get("description", "")

        if not file or file.filename == "":
            return "لطفاً یک عکس انتخاب کنید."

        if not allowed_file(file.filename):
            return "فرمت عکس مجاز نیست."

        extension = file.filename.rsplit(".", 1)[1].lower()
        filename = secure_filename(f"{uuid.uuid4().hex}.{extension}")
        destination = os.path.join(app.config["UPLOAD_FOLDER"], filename)
        try:
            file.save(destination)
            photo = GalleryImage(filename=filename, description=description[:200])
            db.session.add(photo)
            db.session.commit()
        except Exception:
            db.session.rollback()
            if os.path.isfile(destination):
                os.remove(destination)
            app.logger.exception("Gallery upload failed")
            return "آپلود عکس انجام نشد. لطفاً عکس کوچک‌تری انتخاب کنید و دوباره تلاش کنید.", 500

        return redirect(url_for("admin_gallery"))

    photos = GalleryImage.query.order_by(GalleryImage.id.desc()).all()
    return render_template("admin_gallery.html", photos=photos)

@app.route("/admin/gallery/delete/<int:photo_id>", methods=["POST"])
def delete_gallery_photo(photo_id):
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    photo = db.session.get(GalleryImage, photo_id)

    if photo:
        # Commit the database deletion first. If the file removal fails, the
        # gallery entry is still gone and a stale file can be cleaned up later;
        # the opposite order could leave a broken gallery entry after a DB error.
        filepath = os.path.join(app.config["UPLOAD_FOLDER"], photo.filename)
        db.session.delete(photo)
        db.session.commit()
        try:
            if os.path.isfile(filepath):
                os.remove(filepath)
        except OSError:
            app.logger.exception("Gallery file cleanup failed: %s", filepath)

    return redirect(url_for("admin_gallery"))
@app.route("/admin/salon", methods=["GET", "POST"])
def admin_salon():
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    info = SalonInfo.query.first()

    if not info:
        info = SalonInfo()
        db.session.add(info)
        db.session.commit()

    if request.method == "POST":
        info.phone = request.form.get("phone")
        info.address = request.form.get("address")
        info.instagram = request.form.get("instagram")
        info.working_hours = request.form.get("working_hours")
        info.about = request.form.get("about")

        db.session.commit()
        return redirect(url_for("admin_salon"))

    return render_template("admin_salon.html", info=info)
@app.route("/booking", methods=["GET", "POST"])
def booking():
    if request.method == "POST":
        customer = request.form.get("customer")
        phone = request.form.get("phone")
        service = request.form.get("service")
        date = request.form.get("date")
        time = request.form.get("time", "").strip()
        if date and time:
            date = f"{date} | {time}"

        if not all([customer, phone, service, date]):
            return "لطفاً تمام اطلاعات را وارد کنید."

        new_booking = Booking(
            customer=customer,
            phone=phone,
            service=service,
            date=date,
            status="در انتظار"
        )

        db.session.add(new_booking)
        db.session.commit()

        return render_template("booking.html", success=True)

    return render_template("booking.html", success=False)
@app.route("/admin/booking/<int:booking_id>/confirm", methods=["POST"])
def confirm_booking(booking_id):
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    booking = db.session.get(Booking, booking_id)
    if booking:
        booking.status = "تأیید شده"
        db.session.commit()

    return redirect(url_for("admin_dashboard"))

@app.route("/admin/booking/<int:booking_id>/reject", methods=["POST"])
def reject_booking(booking_id):
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    booking = db.session.get(Booking, booking_id)
    if booking:
        booking.status = "رد شده"
        db.session.commit()

    return redirect(url_for("admin_dashboard"))
@app.route("/admin/booking/<int:booking_id>/delete", methods=["POST"])
def delete_booking(booking_id):
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    booking = db.session.get(Booking, booking_id)
    if booking and booking.status == "رد شده":
        db.session.delete(booking)
        db.session.commit()

    return redirect(url_for("admin_dashboard"))
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)