from flask import Flask, render_template, request, jsonify, redirect, session, abort
from datetime import datetime, timedelta, timezone
import re
import hmac
import secrets
import urllib.parse
import psycopg2
from urllib.parse import urlparse
import os
import json
import gspread
from google.oauth2.service_account import Credentials
import requests

# ---------------- GOOGLE SHEETS ----------------

try:
    SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
    ]

    credentials_info = json.loads(
        os.environ["GOOGLE_CREDENTIALS"]
    )

    creds = Credentials.from_service_account_info(
        credentials_info,
        scopes=SCOPES
    )

    client = gspread.authorize(creds)

    sheet = client.open("Homeolinks Appointments").sheet1

except Exception as e:
    sheet = str(e)

# The Telegram bot token is set in Render's Environment settings, not in the
# code. Without it, bookings are still saved but no Telegram alert is sent.
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")

# The chat the alerts go to. It is not a password, so it has a default,
# but it can be changed in Render's Environment settings too.
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "8942704437")

app = Flask(__name__)
# Set SECRET_KEY in Render's Environment settings. Without it, a random key
# is made at each start, which only means the admin is logged out after a
# restart.
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

# Let browsers keep images and styles for a week, so pages open faster on a
# second visit. The stylesheet link carries a version number (?v=) that is
# raised whenever site.css changes, so a change still shows at once.
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 7 * 24 * 60 * 60

# The admin login is set in Render's Environment settings, not in the code.
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

# ---------------- DATABASE CONNECTION ----------------
DATABASE_URL = os.environ.get("DATABASE_URL")


def get_db_connection():

    result = urlparse(DATABASE_URL)

    conn = psycopg2.connect(
        dbname=result.path[1:],
        user=result.username,
        password=result.password,
        host=result.hostname,
        port=result.port
    )

    return conn

# ---------------- DATABASE ----------------
def init_db():

    conn = get_db_connection()
    c = conn.cursor()

    # appointments table
    c.execute('''
        CREATE TABLE IF NOT EXISTS appointments (
            id SERIAL PRIMARY KEY,
            name TEXT,
            phone TEXT,
            date TEXT,
            time TEXT,
            message TEXT
        )
    ''')

    # patients table
    c.execute('''
        CREATE TABLE IF NOT EXISTS patients (
            id SERIAL PRIMARY KEY,
            name TEXT,
            age TEXT,
            gender TEXT,
            phone TEXT,
            case_details TEXT,
            created_at TEXT,
            status TEXT DEFAULT 'active'
        )
    ''')

    # followups table
    c.execute('''
        CREATE TABLE IF NOT EXISTS followups (
            id SERIAL PRIMARY KEY,
            patient_id INTEGER,
            datetime TEXT,
            notes TEXT,
            prescription TEXT
        )
    ''')

    conn.commit()
    conn.close()


try:
    init_db()
except:
    print("Database unavailable - starting without database")

# ---------------- WEBSITE ----------------
@app.route('/test-sheet')
def test_sheet():

    # This page shows setup errors, so only the logged-in admin may see it.
    if not session.get('admin_logged_in'):
        return redirect('/admin-login')

    if isinstance(sheet, str):
        return f"Google Sheets startup error: {sheet}"

    if sheet is None:
        return "Google Sheets not connected"

    records = sheet.get_all_values()

    return f"Connected successfully. Rows found: {len(records)}"

@app.route('/')
def home():
    return render_template('home.html')


@app.route('/services')
def services():
    return render_template('services.html')


@app.route('/about')
def about():
    return render_template('about.html')


@app.route('/contact')
def contact():
    return render_template('contact.html')


@app.route('/faq')
def faq():
    return render_template('faq.html')


@app.route('/testimonials')
def testimonials():
    return redirect('/', code=301)


# Only these pages can be opened under /blog/. Without this list, any
# template (admin, login, confirmation) could be opened as a "blog post",
# and a wrong address crashed with a server error instead of a 404.
BLOG_PAGES = {
    "acidity-blog", "acne-blog", "allergy-blog", "anxiety-blog",
    "arthritis-blog", "asthma-blog", "children-blog", "eczema-blog",
    "hairfall-blog", "pcos-blog", "periods-blog", "thyroid-blog",
}

# Three short pages repeated what the full guides say. Their old addresses
# now lead to the full guide, so search engines see one page per topic.
OLD_BLOG_PAGES = {
    "acne": "acne-blog",
    "pcos": "pcos-blog",
    "thyroid": "thyroid-blog",
}


# Each health guide's short name, and three related guides linked at the
# end of it, so readers (and search engines) can move between topics.
GUIDES = {
    "acne-blog": ("Acne, eczema and psoriasis", ["eczema-blog", "hairfall-blog", "allergy-blog"]),
    "eczema-blog": ("Eczema and skin allergies", ["acne-blog", "allergy-blog", "children-blog"]),
    "allergy-blog": ("Allergies and sinus", ["asthma-blog", "eczema-blog", "children-blog"]),
    "asthma-blog": ("Asthma", ["allergy-blog", "children-blog", "anxiety-blog"]),
    "pcos-blog": ("PCOS and hormonal health", ["thyroid-blog", "periods-blog", "hairfall-blog"]),
    "thyroid-blog": ("Thyroid", ["pcos-blog", "hairfall-blog", "periods-blog"]),
    "periods-blog": ("Irregular periods", ["pcos-blog", "thyroid-blog", "anxiety-blog"]),
    "hairfall-blog": ("Hair fall", ["thyroid-blog", "pcos-blog", "acne-blog"]),
    "arthritis-blog": ("Joint pain and arthritis", ["thyroid-blog", "anxiety-blog", "acidity-blog"]),
    "acidity-blog": ("Acidity and digestion", ["anxiety-blog", "allergy-blog", "children-blog"]),
    "anxiety-blog": ("Stress and anxiety", ["acidity-blog", "periods-blog", "hairfall-blog"]),
    "children-blog": ("Homeopathy for children", ["allergy-blog", "asthma-blog", "eczema-blog"]),
}


@app.route('/blog/<post>')
def blog(post):
    if post in OLD_BLOG_PAGES:
        return redirect('/blog/' + OLD_BLOG_PAGES[post], code=301)
    if post not in BLOG_PAGES:
        abort(404)
    name, related = GUIDES[post]
    return render_template(
        post + ".html",
        guide_name=name,
        related_guides=[("/blog/" + slug, GUIDES[slug][0]) for slug in related]
    )


@app.route('/homeopathy-sama-road-vadodara')
def local_page():
    return render_template('vadodara.html', guides=[
        ("/blog/" + slug, GUIDES[slug][0]) for slug in GUIDES
    ])


@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html'), 404


# ---------------- BOOKING HELPERS ----------------

# The clinic is in India, but the server runs on UTC. Without this, "today"
# and "now" were 5.5 hours behind, so past evening slots stayed bookable.
IST = timezone(timedelta(hours=5, minutes=30))


def now_ist():
    return datetime.now(IST)


def all_slots():

    slots = []

    # Morning slots
    for h in range(10, 13):
        slots.append(f"{h:02d}:00")
        slots.append(f"{h:02d}:30")

    # Evening slots
    slots.append("17:30")

    for h in range(18, 20):
        slots.append(f"{h:02d}:00")
        slots.append(f"{h:02d}:30")

    # Last slot
    slots.append("20:00")

    return slots


class SheetUnavailable(Exception):
    pass


def available_slots(date):
    """Free slots for a YYYY-MM-DD date: none for past days, Sundays or bad
    dates, no past times today, and no times already in the sheet."""

    try:
        day = datetime.strptime(date or "", "%Y-%m-%d").date()
    except ValueError:
        return []

    now = now_ist()

    if day < now.date() or day.weekday() == 6:  # Sunday = 6
        return []

    slots = all_slots()

    if day == now.date():
        current_time = now.strftime("%H:%M")
        slots = [s for s in slots if s > current_time]

    if isinstance(sheet, str) or sheet is None:
        raise SheetUnavailable()

    try:
        records = sheet.get_all_values()
    except Exception:
        raise SheetUnavailable()

    booked = set()

    for row in records[1:]:  # skip header row
        if len(row) >= 2 and row[0] == date:
            booked.add(row[1])

    return [s for s in slots if s not in booked]


def clean_phone(raw):
    """Returns a 10-digit Indian mobile number, or +digits for a number
    from another country, or None if it doesn't look like a phone number."""

    raw = (raw or "").strip()
    digits = re.sub(r"\D", "", raw)

    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]

    if len(digits) == 10:
        return digits

    if raw.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits

    return None


def whatsapp_number(phone):
    digits = re.sub(r"\D", "", phone or "")
    return "91" + digits if len(digits) == 10 else digits


def notify_telegram(name, phone, date, time, message):

    telegram_message = (
        "📢 New Appointment Booking\n\n"
        f"👤 Name: {name}\n\n"
        f"📞 Phone: {phone}\n\n"
        f"📅 Date: {date}\n\n"
        f"⏰ Time: {time}\n\n"
        f"📝 Message: {message}\n\n"
        "— Homeolinks Website"
    )

    if not TELEGRAM_BOT_TOKEN:
        print("Telegram notification skipped: TELEGRAM_BOT_TOKEN is not set")
        return

    telegram_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"

    # A slow or failed Telegram call must not lose a booking that is
    # already saved, so it gets a timeout and its errors are only logged.
    try:
        requests.post(
            telegram_url,
            data={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": telegram_message
            },
            timeout=10
        )
    except Exception as e:
        print(f"Telegram notification failed: {e}")


SAVE_FAILED = (
    "We couldn't save your booking just now. "
    "Please call or WhatsApp the clinic on 93135 75730."
)


def check_booking(data):
    """Checks a booking form, for the public page and the admin page alike.
    Returns (booking, None, None) when it can be saved, or
    (form values to show again, error message, status code)."""

    name = data.get('name', '').strip()[:100]
    phone_raw = data.get('phone', '').strip()
    date = data.get('date', '').strip()
    time = data.get('time', '').strip()
    message = data.get('message', '').strip()[:1000]

    form = {"name": name, "phone": phone_raw, "date": date, "message": message}

    if not name:
        return form, "Please enter a name.", 400

    phone = clean_phone(phone_raw)

    if not phone:
        return form, "Please enter a valid mobile number.", 400

    try:
        day = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        return form, "Please select a date.", 400

    if day < now_ist().date():
        return form, "That date has passed. Please pick another date.", 400

    if day.weekday() == 6:
        return form, "The clinic is closed on Sundays. Please pick another date.", 400

    if not time:
        return form, "Please select a time slot.", 400

    try:
        free = available_slots(date)
    except SheetUnavailable:
        return form, SAVE_FAILED, 503

    # Also catches a made-up time, a past time today, and a slot someone
    # else booked while this form was open.
    if time not in free:
        return form, "That time is no longer available. Please pick another time.", 409

    return {
        "name": name,
        "phone": phone,
        "date": date,
        "time": time,
        "message": message,
        "form": form
    }, None, None


def nice_date(date):
    try:
        return datetime.strptime(date, "%Y-%m-%d").strftime("%A, %d %B %Y")
    except ValueError:
        return date


def nice_time(time):
    try:
        return datetime.strptime(time, "%H:%M").strftime("%I:%M %p").lstrip("0")
    except ValueError:
        return time


# Pages show dates and times the same way as the WhatsApp messages,
# for example "Thursday, 17 December 2026" and "10:30 AM".
app.add_template_filter(nice_date, 'nice_date')
app.add_template_filter(nice_time, 'nice_time')


# Page names for the breadcrumb trail that Google can show in results.
PAGE_NAMES = {
    "/about": "About",
    "/services": "Treatments",
    "/faq": "FAQ",
    "/contact": "Contact",
    "/book": "Book an appointment",
    "/homeopathy-sama-road-vadodara": "Homeopathy near Sama Road, Vadodara",
}


def breadcrumbs():
    path = request.path
    if path in PAGE_NAMES:
        return [("/", "Home"), (path, PAGE_NAMES[path])]
    post = path[len("/blog/"):] if path.startswith("/blog/") else ""
    if post in GUIDES:
        return [("/", "Home"), ("/services", "Treatments"), (path, GUIDES[post][0])]
    return []


@app.context_processor
def page_globals():
    return {"now_year": now_ist().year, "breadcrumbs": breadcrumbs}


# The clinic's place on Google Maps, from its Google Business Profile.
CLINIC_MAPS_URL = "https://maps.google.com/?cid=3642976347106602163"


def confirmation_whatsapp_url(name, phone, date, time):
    """A WhatsApp link that opens a confirmation to the patient, ready for
    the clinic to send from its own WhatsApp."""

    message = (
        f"Dear {name},\n\n"
        "Your appointment at Homeolinks Homeopathic Clinic is confirmed.\n\n"
        f"Date: {nice_date(date)}\n"
        f"Time: {nice_time(time)}\n\n"
        f"Clinic location on Google Maps: {CLINIC_MAPS_URL}\n\n"
        "If you need to change the time, please call or WhatsApp 93135 75730.\n\n"
        "Homeolinks Clinic"
    )

    return f"https://wa.me/{whatsapp_number(phone)}?text={urllib.parse.quote(message)}"


def csrf_token():
    # A random value kept in the admin's session and put in the admin
    # form, so another website can't make the admin's browser book.
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def booking_form(error=None, form=None, status=200):
    return render_template(
        'book.html',
        error=error,
        form=form or {},
        min_date=now_ist().strftime("%Y-%m-%d")
    ), status


def admin_booking_form(error=None, form=None, status=200):
    return render_template(
        'admin_book.html',
        error=error,
        form=form or {},
        min_date=now_ist().strftime("%Y-%m-%d"),
        csrf=csrf_token()
    ), status


# ---------------- BOOK APPOINTMENT ----------------
@app.route('/book', methods=['GET', 'POST'])
def book():

    if request.method != 'POST':
        return booking_form()

    booking, error, status = check_booking(request.form)

    if error:
        return booking_form(error, booking, status)

    name = booking["name"]
    phone = booking["phone"]
    date = booking["date"]
    time = booking["time"]
    message = booking["message"]
    form = booking["form"]

    # SAVE TO GOOGLE SHEETS
    try:
        sheet.append_row([
            date,
            time,
            name,
            phone,
            message
        ])
    except Exception as e:
        print(f"Saving booking failed: {e}")
        return booking_form(SAVE_FAILED, form, 503)

    # Notify only once the booking is saved, so rejected bookings no
    # longer reach the clinic's Telegram.
    notify_telegram(name, phone, date, time, message)

    # Redirect after saving, so refreshing the confirmation page can't
    # send the same booking again.
    session['last_booking'] = {
        "name": name,
        "phone": phone,
        "date": date,
        "time": time
    }

    return redirect('/book/confirmed')


@app.route('/book/confirmed')
def booking_confirmed():

    booking = session.get('last_booking')

    if not booking:
        return redirect('/book')

    whatsapp_text = (
        "Hello Doctor, I have booked an appointment through Homeolinks.\n\n"
        f"Name: {booking['name']}\n"
        f"Phone: {booking['phone']}\n"
        f"Date: {booking['date']}\n"
        f"Time: {booking['time']}"
    )

    whatsapp_url = "https://wa.me/919313575730?text=" + urllib.parse.quote(whatsapp_text)

    return render_template(
        "confirmation.html",
        whatsapp_url=whatsapp_url,
        **booking
    )


# ---------------- TIME SLOTS ----------------
@app.route('/get_slots', methods=['POST'])
def get_slots():

    data = request.get_json(silent=True) or {}

    try:
        return jsonify(available_slots(data.get('date', '')))
    except SheetUnavailable:
        return jsonify({"error": "unavailable"}), 503

# ---------------- ADMIN LOGIN ----------------
@app.route('/admin-login', methods=['GET', 'POST'])
def admin_login():

    if request.method == 'POST':

        if not ADMIN_USERNAME or not ADMIN_PASSWORD:
            return render_template(
                'login.html',
                error="Admin login isn't set up yet. Add ADMIN_USERNAME and ADMIN_PASSWORD in Render's Environment settings."
            ), 503

        username = request.form.get('username', '')
        password = request.form.get('password', '')

        if (hmac.compare_digest(username.encode(), ADMIN_USERNAME.encode()) and
                hmac.compare_digest(password.encode(), ADMIN_PASSWORD.encode())):

            session['admin_logged_in'] = True
            return redirect('/admin')

        return render_template(
            'login.html',
            error="Invalid username or password"
        ), 401

    return render_template('login.html')


# ---------------- ADMIN DASHBOARD ----------------
@app.route('/admin')
def admin():

    if not session.get('admin_logged_in'):
        return redirect('/admin-login')

    # If Google Sheets isn't connected, say so instead of crashing.
    try:
        if isinstance(sheet, str) or sheet is None:
            raise SheetUnavailable()
        records = sheet.get_all_values()
    except Exception:
        return render_template(
            'admin.html',
            appointments=[],
            error="Google Sheets isn't connected, so bookings can't be shown. Check GOOGLE_CREDENTIALS in Render's Environment settings."
        )

    appointments = []

    # Skip header row
    for row_number, row in enumerate(records[1:], start=2):

        if len(row) >= 5:

            appointments.append({
                "row_number": row_number,
                "date": row[0],
                "time": row[1],
                "name": row[2],
                "phone": row[3],
                "message": row[4],
                "confirm_url": confirmation_whatsapp_url(
                    row[2], row[3], row[0], row[1]
                )
            })

    # Sort appointments by date and time
    appointments.sort(
        key=lambda x: (x["date"], x["time"])
    )

    return render_template(
        'admin.html',
        appointments=appointments
    )

# ---------------- ADMIN: BOOK A PHONE APPOINTMENT ----------------
@app.route('/admin/book', methods=['GET', 'POST'])
def admin_book():

    if not session.get('admin_logged_in'):
        return redirect('/admin-login')

    if request.method != 'POST':
        return admin_booking_form()

    sent_token = request.form.get('csrf', '')

    if not sent_token or not hmac.compare_digest(sent_token, session.get('csrf', '')):
        return admin_booking_form(
            "This form had expired. Please fill it in again.",
            None, 400
        )

    booking, error, status = check_booking(request.form)

    if error:
        return admin_booking_form(error, booking, status)

    # The message column shows the booking came by phone.
    note = "Booked by phone"
    if booking["message"]:
        note += ": " + booking["message"]

    try:
        sheet.append_row([
            booking["date"],
            booking["time"],
            booking["name"],
            booking["phone"],
            note
        ])
    except Exception as e:
        print(f"Saving admin booking failed: {e}")
        return admin_booking_form(
            "The booking couldn't be saved to the Google Sheet. Please try again.",
            booking["form"], 503
        )

    notify_telegram(
        booking["name"], booking["phone"],
        booking["date"], booking["time"], note
    )

    session['admin_last_booking'] = {
        "name": booking["name"],
        "phone": booking["phone"],
        "date": booking["date"],
        "time": booking["time"]
    }

    return redirect('/admin/booked')


@app.route('/admin/booked')
def admin_booked():

    if not session.get('admin_logged_in'):
        return redirect('/admin-login')

    booking = session.get('admin_last_booking')

    if not booking:
        return redirect('/admin')

    return render_template(
        'admin_booked.html',
        name=booking["name"],
        phone=booking["phone"],
        date=nice_date(booking["date"]),
        time=nice_time(booking["time"]),
        whatsapp_url=confirmation_whatsapp_url(**booking)
    )

# ---------------- DELETE APPOINTMENT ----------------
@app.route('/delete_appointment/<int:row_number>')
def delete_appointment(row_number):

    # Without this, anyone who opened this address could delete bookings.
    if not session.get('admin_logged_in'):
        return redirect('/admin-login')

    records = sheet.get_all_values()

    # Make sure the requested row actually exists
    if row_number < 2 or row_number > len(records):
        return redirect('/admin')

    # Get appointment details before deleting
    appointment = records[row_number - 1]

    # Rows move up when another booking is deleted, so check this row is
    # still the booking the admin clicked before deleting it.
    if len(appointment) < 4 or (
        appointment[0] != request.args.get('date', '') or
        appointment[1] != request.args.get('time', '')
    ):
        return redirect('/admin')

    date = appointment[0]
    time = appointment[1]
    name = appointment[2]
    phone = appointment[3]

    # Delete the appointment from Google Sheets
    sheet.delete_rows(row_number)

    # WhatsApp cancellation message
    message = f'''
Dear {name},

We are sorry to inform you that your appointment at Homeolinks Clinic scheduled for:

Date: {date}
Time: {time}

has been cancelled, due to unavoidable circumstances.

Please contact clinic for rescheduling, or book another slot. Sorry for the inconvenience caused.

Homeolinks Clinic
'''

    encoded_message = urllib.parse.quote(message)

    whatsapp_url = f"https://wa.me/{whatsapp_number(phone)}?text={encoded_message}"

    return redirect(whatsapp_url)

# ---------------- LOGOUT ----------------
@app.route('/logout')
def logout():

    session.pop('admin_logged_in', None)
    return redirect('/')

# ---------------- DELETE PATIENT ----------------
@app.route('/delete_patient/<int:id>')
def delete_patient(id):

    # Without this, anyone who opened this address could remove patients.
    if not session.get('admin_logged_in'):
        return redirect('/admin-login')

    conn = get_db_connection()
    c = conn.cursor()

    # Get patient details first
    c.execute(
        "SELECT name, phone FROM patients WHERE id=%s",
        (id,)
    )

    patient = c.fetchone()

    if not patient:
        conn.close()
        return redirect('/admin')

    name = patient[0]
    phone = patient[1]

    # Soft delete patient
    c.execute(
        "UPDATE patients SET status='deleted' WHERE id=%s",
        (id,)
    )

    conn.commit()
    conn.close()

    # WhatsApp message
    message = f'''
Dear {name},

Your patient profile at Homeolinks Clinic has been marked inactive/deleted from our active records.

If this was done by mistake or you wish to continue treatment, kindly contact the clinic.

Homeolinks Clinic
'''

    encoded_message = urllib.parse.quote(message)

    whatsapp_url = f"https://wa.me/{whatsapp_number(phone)}?text={encoded_message}"

    return redirect(whatsapp_url)

@app.route('/healthz')
def healthz():
    # A tiny page for the keep-awake job in .github/workflows/keep-awake.yml.
    # It reads nothing from the Google Sheet or the database.
    return "ok", 200, {'Content-Type': 'text/plain', 'Cache-Control': 'no-store'}


@app.route('/robots.txt')
def robots():
    # Admin and booking-result pages are private and have nothing for
    # search engines.
    return """User-agent: *
Allow: /
Disallow: /admin
Disallow: /admin-login
Disallow: /book/confirmed
Disallow: /test-sheet
Disallow: /logout
Disallow: /delete_appointment/
Disallow: /delete_patient/

Sitemap: https://www.homeolinks.in/sitemap.xml
""", 200, {'Content-Type': 'text/plain; charset=utf-8'}


# Public pages listed for search engines.
SITEMAP_PAGES = ["/", "/homeopathy-sama-road-vadodara", "/book", "/about",
                 "/services", "/faq", "/contact"] + [
    "/blog/" + page for page in sorted(BLOG_PAGES)
]


@app.route('/sitemap.xml')
def sitemap():

    urls = "\n".join(
        f"  <url><loc>https://www.homeolinks.in{path}</loc></url>"
        for path in SITEMAP_PAGES
    )

    sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n"
        "</urlset>\n"
    )

    return app.response_class(sitemap_xml, mimetype='application/xml')


@app.route('/google21c533c900d305ee.html')
def google_verify():
    return render_template('google21c533c900d305ee.html')    
# ---------------- RUN ----------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)