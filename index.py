import csv
import io
import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "inventoryTable.db"
DEFAULT_EQUIPMENT_STATUSES = (
    "Available",
    "In Use",
    "For Repair",
    "Under Maintenance",
    "Reserved",
    "Retired",
)
DEFAULT_EQUIPMENT_TYPES = (
    "Computer Components",
    "Computer Peripherals",
    "Laboratory Tools",
    "Networking Equipment",
    "Power and Cables",
    "Other / Unclassified",
)
LEGACY_EQUIPMENT_TYPE = "Other / Unclassified"

app = Flask(__name__)
app.config.update(
    DATABASE=os.environ.get("INVENTORY_DATABASE", str(DATABASE_PATH)),
    SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    database = g.pop("db", None)
    if database is not None:
        database.close()


def ensure_column(database, table, column, definition):
    columns = {
        row["name"] for row in database.execute(f"PRAGMA table_info({table})")
    }
    if column not in columns:
        database.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def initialize_database():
    with app.app_context():
        database = get_db()
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS admin (
                admin_id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                username TEXT,
                password TEXT
            )
            """
        )
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS equipment (
                equipment_id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                equipment_name TEXT,
                equipment_status TEXT,
                equipment_quantity TEXT,
                equipment_type TEXT
            )
            """
        )
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS equipment_statuses (
                status_id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                status_name TEXT NOT NULL COLLATE NOCASE UNIQUE
            )
            """
        )
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS equipment_type (
                equipment_type_id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                type_name TEXT NOT NULL COLLATE NOCASE UNIQUE
            )
            """
        )
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS deleted_equipment (
                equipment_id INTEGER,
                equipment_name TEXT,
                equipment_status TEXT,
                equipment_quantity TEXT,
                equipment_type TEXT
            )
            """
        )
        ensure_column(database, "equipment", "equipment_type", "TEXT")
        ensure_column(database, "deleted_equipment", "equipment_type", "TEXT")

        admin = database.execute(
            "SELECT admin_id FROM admin WHERE username = ? AND password = ?",
            ("comlab_admin", "ce@c0mlab"),
        ).fetchone()
        if admin is None:
            database.execute(
                "INSERT INTO admin (username, password) VALUES (?, ?)",
                ("comlab_admin", "ce@c0mlab"),
            )

        database.executemany(
            "INSERT OR IGNORE INTO equipment_statuses (status_name) VALUES (?)",
            ((status,) for status in DEFAULT_EQUIPMENT_STATUSES),
        )
        existing_statuses = database.execute(
            """
            SELECT DISTINCT TRIM(equipment_status)
            FROM equipment
            WHERE equipment_status IS NOT NULL AND TRIM(equipment_status) != ''
            """
        ).fetchall()
        database.executemany(
            "INSERT OR IGNORE INTO equipment_statuses (status_name) VALUES (?)",
            ((row[0],) for row in existing_statuses),
        )
        database.execute(
            """
            UPDATE equipment
            SET equipment_status = (
                SELECT status_name
                FROM equipment_statuses
                WHERE status_name = TRIM(equipment.equipment_status) COLLATE NOCASE
                LIMIT 1
            )
            WHERE equipment_status IS NOT NULL AND TRIM(equipment_status) != ''
            """
        )

        database.executemany(
            "INSERT OR IGNORE INTO equipment_type (type_name) VALUES (?)",
            ((equipment_type,) for equipment_type in DEFAULT_EQUIPMENT_TYPES),
        )
        existing_types = database.execute(
            """
            SELECT DISTINCT TRIM(equipment_type)
            FROM equipment
            WHERE equipment_type IS NOT NULL AND TRIM(equipment_type) != ''
            """
        ).fetchall()
        database.executemany(
            "INSERT OR IGNORE INTO equipment_type (type_name) VALUES (?)",
            ((row[0],) for row in existing_types),
        )
        database.execute(
            """
            UPDATE equipment
            SET equipment_type = ?
            WHERE equipment_type IS NULL OR TRIM(equipment_type) = ''
            """,
            (LEGACY_EQUIPMENT_TYPE,),
        )
        database.execute(
            """
            UPDATE deleted_equipment
            SET equipment_type = ?
            WHERE equipment_type IS NULL OR TRIM(equipment_type) = ''
            """,
            (LEGACY_EQUIPMENT_TYPE,),
        )
        database.execute(
            """
            UPDATE equipment
            SET equipment_type = (
                SELECT type_name
                FROM equipment_type
                WHERE type_name = TRIM(equipment.equipment_type) COLLATE NOCASE
                LIMIT 1
            )
            WHERE equipment_type IS NOT NULL AND TRIM(equipment_type) != ''
            """
        )
        database.commit()


def csrf_token():
    token = session.get("_csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_template_helpers():
    return {"csrf_token": csrf_token}


@app.get("/logo.png")
def logo_image():
    return send_from_directory(BASE_DIR, "cea_icon.ico", mimetype="image/png")


@app.before_request
def protect_post_requests():
    if request.method == "POST":
        submitted_token = request.form.get("csrf_token", "")
        session_token = session.get("_csrf_token", "")
        if not session_token or not secrets.compare_digest(
            submitted_token, session_token
        ):
            abort(400, description="The form expired. Please reload and try again.")


def login_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if session.get("admin_id") is None:
            return redirect(url_for("login", next=request.path))
        return view(**kwargs)

    return wrapped_view


def read_equipment_form():
    name = request.form.get("name", "").strip()
    status = request.form.get("status", "").strip()
    equipment_type = request.form.get("equipment_type", "").strip()
    quantity_text = request.form.get("quantity", "").strip()
    values = {
        "name": name,
        "status": status,
        "equipment_type": equipment_type,
        "quantity": quantity_text,
    }

    if not name:
        return values, None, "Enter an equipment name."

    database = get_db()
    status_row = database.execute(
        "SELECT status_name FROM equipment_statuses WHERE status_name = ?",
        (status,),
    ).fetchone()
    if status_row is None:
        return values, None, "Select a status from the list."

    type_row = database.execute(
        "SELECT type_name FROM equipment_type WHERE type_name = ?",
        (equipment_type,),
    ).fetchone()
    if type_row is None:
        return values, None, "Select an equipment type from the list."

    values["status"] = status_row["status_name"]
    values["equipment_type"] = type_row["type_name"]

    try:
        quantity = int(quantity_text)
    except ValueError:
        return values, None, "Quantity must be a whole number of zero or greater."

    if quantity < 0:
        return values, None, "Quantity must be a whole number of zero or greater."

    return values, quantity, None


def get_equipment_form_options():
    database = get_db()
    statuses = database.execute(
        "SELECT status_name FROM equipment_statuses ORDER BY status_name"
    ).fetchall()
    equipment_types = database.execute(
        "SELECT type_name FROM equipment_type ORDER BY type_name"
    ).fetchall()
    return statuses, equipment_types


def load_import_rows(upload):
    extension = Path(upload.filename or "").suffix.casefold()
    content = upload.read()

    if extension == ".csv":
        try:
            text = content.decode("utf-8-sig")
            rows = list(csv.reader(io.StringIO(text, newline="")))
        except UnicodeDecodeError:
            return None, None, "CSV files must use UTF-8 encoding."
        except csv.Error:
            return None, None, "The CSV file could not be read."
        if not rows:
            return None, None, "The uploaded file is empty."
        return rows[0], rows[1:], None

    if extension == ".xlsx":
        try:
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except (BadZipFile, InvalidFileException, OSError, ValueError):
            return None, None, "The Excel file could not be opened."
        try:
            worksheet = workbook.active
            rows = list(worksheet.iter_rows(values_only=True))
        finally:
            workbook.close()
        if not rows:
            return None, None, "The uploaded worksheet is empty."
        return list(rows[0]), rows[1:], None

    return None, None, "Choose a .csv or .xlsx file."


def map_import_headers(headers):
    aliases = {
        "equipment name": "name",
        "name": "name",
        "status": "status",
        "equipment status": "status",
        "type": "equipment_type",
        "equipment type": "equipment_type",
        "quantity": "quantity",
        "equipment quantity": "quantity",
    }
    positions = {}

    for position, header in enumerate(headers):
        normalized = re.sub(r"[\s_]+", " ", str(header or "").strip().casefold())
        field = aliases.get(normalized)
        if field is None:
            continue
        if field in positions:
            return None, f"The file contains duplicate {field.replace('_', ' ')} columns."
        positions[field] = position

    missing = {"name", "status", "equipment_type", "quantity"} - positions.keys()
    if missing:
        labels = {
            "name": "Equipment Name",
            "status": "Status",
            "equipment_type": "Equipment Type",
            "quantity": "Quantity",
        }
        missing_labels = ", ".join(labels[field] for field in sorted(missing))
        return None, f"Missing required columns: {missing_labels}."

    return positions, None


def parse_import_quantity(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        quantity = value
    elif isinstance(value, float) and value.is_integer():
        quantity = int(value)
    else:
        text = str(value or "").strip()
        if not text.isdecimal():
            return None
        quantity = int(text)
    if quantity < 0 or quantity > 9223372036854775807:
        return None
    return quantity


def validate_import_rows(headers, rows):
    positions, error = map_import_headers(headers)
    if error:
        return None, error

    database = get_db()
    statuses = {
        row["status_name"].casefold(): row["status_name"]
        for row in database.execute(
            "SELECT status_name FROM equipment_statuses"
        ).fetchall()
    }
    equipment_types = {
        row["type_name"].casefold(): row["type_name"]
        for row in database.execute(
            "SELECT type_name FROM equipment_type"
        ).fetchall()
    }
    imported_rows = []
    row_errors = []

    for row_number, row in enumerate(rows, start=2):
        cells = list(row)
        if not any(value is not None and str(value).strip() for value in cells):
            continue

        name_value = cells[positions["name"]] if positions["name"] < len(cells) else None
        status_value = cells[positions["status"]] if positions["status"] < len(cells) else None
        type_value = cells[positions["equipment_type"]] if positions["equipment_type"] < len(cells) else None
        quantity_value = cells[positions["quantity"]] if positions["quantity"] < len(cells) else None

        name = str(name_value or "").strip()
        status_text = str(status_value or "").strip()
        type_text = str(type_value or "").strip()
        quantity = parse_import_quantity(quantity_value)
        status = statuses.get(status_text.casefold())
        equipment_type = equipment_types.get(type_text.casefold())
        errors = []

        if not name:
            errors.append("equipment name is required")
        if status is None:
            errors.append("status is not in the database list")
        if equipment_type is None:
            errors.append("equipment type is not in the database list")
        if quantity is None:
            errors.append("quantity must be a whole number of zero or greater")

        if errors:
            row_errors.append(f"Row {row_number}: {', '.join(errors)}.")
        else:
            imported_rows.append((name, status, quantity, equipment_type))

    if row_errors:
        shown_errors = row_errors[:5]
        if len(row_errors) > len(shown_errors):
            shown_errors.append(f"...and {len(row_errors) - len(shown_errors)} more invalid rows.")
        return None, "Import cancelled. " + " ".join(shown_errors)
    if not imported_rows:
        return None, "The file has no equipment rows to import."

    return imported_rows, None


@app.route("/login", methods=("GET", "POST"))
def login():
    if session.get("admin_id") is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        database = get_db()
        admin = database.execute(
            "SELECT admin_id FROM admin WHERE username = ? AND password = ?",
            (username, password),
        ).fetchone()

        if admin is None:
            flash("Invalid username or password.", "error")
        else:
            session.clear()
            session["admin_id"] = admin["admin_id"]
            destination = request.args.get("next", "")
            parsed_destination = urlsplit(destination)
            if (
                parsed_destination.scheme
                or parsed_destination.netloc
                or not parsed_destination.path.startswith("/")
                or parsed_destination.path.startswith("//")
                or "\\" in parsed_destination.path
            ):
                destination = url_for("dashboard")
            return redirect(destination)

    return render_template("login.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    search_query = request.args.get("q", "").strip()
    database = get_db()
    total_equipment = database.execute(
        "SELECT COUNT(*) FROM equipment"
    ).fetchone()[0]
    total_units = database.execute(
        "SELECT COALESCE(SUM(CAST(equipment_quantity AS INTEGER)), 0) FROM equipment"
    ).fetchone()[0]

    if search_query:
        equipment = database.execute(
            """
            SELECT equipment_id, equipment_name, equipment_status,
                   equipment_quantity, equipment_type
            FROM equipment
            WHERE equipment_name LIKE ?
            ORDER BY equipment_id DESC
            """,
            (f"%{search_query}%",),
        ).fetchall()
    else:
        equipment = database.execute(
            """
            SELECT equipment_id, equipment_name, equipment_status,
                   equipment_quantity, equipment_type
            FROM equipment
            ORDER BY equipment_id DESC
            """
        ).fetchall()

    return render_template(
        "dashboard.html",
        equipment=equipment,
        search_query=search_query,
        total_equipment=total_equipment,
        total_units=total_units,
    )


@app.route("/equipment/import", methods=("GET", "POST"))
@login_required
def import_equipment():
    if request.method == "POST":
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            flash("Choose a CSV or Excel file to import.", "error")
            return redirect(url_for("import_equipment"))

        headers, rows, error = load_import_rows(upload)
        if error:
            flash(error, "error")
            return redirect(url_for("import_equipment"))

        equipment_rows, error = validate_import_rows(headers, rows)
        if error:
            flash(error, "error")
            return redirect(url_for("import_equipment"))

        database = get_db()
        database.executemany(
            """
            INSERT INTO equipment (
                equipment_name, equipment_status, equipment_quantity, equipment_type
            )
            VALUES (?, ?, ?, ?)
            """,
            equipment_rows,
        )
        database.commit()
        count = len(equipment_rows)
        flash(
            f"Imported {count} equipment record{'s' if count != 1 else ''}.",
            "success",
        )
        return redirect(url_for("dashboard"))

    return render_template("equipment_import.html")


@app.errorhandler(413)
def handle_upload_too_large(_error):
    flash("Upload files must be 5 MB or smaller.", "error")
    return render_template("equipment_import.html"), 413


@app.errorhandler(HTTPException)
def handle_http_error(error):
    return render_template(
        "error.html",
        message=error.description,
        error_code=error.code,
    ), error.code


@app.errorhandler(Exception)
def handle_unexpected_error(_error):
    app.logger.exception("Unhandled application error")
    return render_template(
        "error.html",
        message="The action could not be completed. Please try again.",
        error_code=500,
    ), 500


def get_export_rows():
    return get_db().execute(
        """
        SELECT equipment_id, equipment_name, equipment_status,
               equipment_type, equipment_quantity
        FROM equipment
        ORDER BY equipment_id
        """
    ).fetchall()


def create_export_file(export_format):
    if export_format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            ("Equipment ID", "Equipment Name", "Status", "Equipment Type", "Quantity")
        )
        for row in get_export_rows():
            writer.writerow(tuple(row))
        return (
            "equipment_inventory.csv",
            "CSV files (*.csv)",
            output.getvalue().encode("utf-8-sig"),
        )

    if export_format == "xlsx":
        workbook = Workbook(write_only=True)
        worksheet = workbook.create_sheet("Equipment")
        worksheet.append(
            ("Equipment ID", "Equipment Name", "Status", "Equipment Type", "Quantity")
        )
        for row in get_export_rows():
            worksheet.append(tuple(row))

        output = io.BytesIO()
        workbook.save(output)
        return (
            "equipment_inventory.xlsx",
            "Excel files (*.xlsx)",
            output.getvalue(),
        )

    raise ValueError("Unsupported inventory export format.")


@app.get("/equipment/export.csv")
@login_required
def export_equipment_csv():
    filename, _file_type, file_data = create_export_file("csv")
    return send_file(
        io.BytesIO(file_data),
        mimetype="text/csv",
        as_attachment=True,
        download_name=filename,
    )


@app.get("/equipment/export.xlsx")
@login_required
def export_equipment_excel():
    filename, _file_type, file_data = create_export_file("xlsx")
    return send_file(
        io.BytesIO(file_data),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )


@app.route("/equipment/add", methods=("GET", "POST"))
@login_required
def add_equipment():
    values = {"name": "", "status": "", "equipment_type": "", "quantity": ""}
    statuses, equipment_types = get_equipment_form_options()

    if request.method == "POST":
        values, quantity, error = read_equipment_form()
        if error:
            flash(error, "error")
        else:
            database = get_db()
            database.execute(
                """
                INSERT INTO equipment
                    (equipment_name, equipment_status, equipment_quantity, equipment_type)
                VALUES (?, ?, ?, ?)
                """,
                (
                    values["name"],
                    values["status"],
                    quantity,
                    values["equipment_type"],
                ),
            )
            database.commit()
            flash("Equipment added.", "success")
            return redirect(url_for("dashboard"))

    return render_template(
        "equipment_form.html",
        title="Add equipment",
        button_label="Add equipment",
        values=values,
        statuses=statuses,
        equipment_types=equipment_types,
    )


@app.route("/equipment/<int:equipment_id>/edit", methods=("GET", "POST"))
@login_required
def edit_equipment(equipment_id):
    database = get_db()
    record = database.execute(
        "SELECT * FROM equipment WHERE equipment_id = ?",
        (equipment_id,),
    ).fetchone()
    if record is None:
        abort(404)

    values = {
        "name": record["equipment_name"] or "",
        "status": record["equipment_status"] or "",
        "equipment_type": record["equipment_type"] or "",
        "quantity": record["equipment_quantity"] or "",
    }
    statuses, equipment_types = get_equipment_form_options()

    if request.method == "POST":
        values, quantity, error = read_equipment_form()
        if error:
            flash(error, "error")
        else:
            database.execute(
                """
                UPDATE equipment
                SET equipment_name = ?, equipment_status = ?, equipment_quantity = ?,
                    equipment_type = ?
                WHERE equipment_id = ?
                """,
                (
                    values["name"],
                    values["status"],
                    quantity,
                    values["equipment_type"],
                    equipment_id,
                ),
            )
            database.commit()
            flash("Equipment updated.", "success")
            return redirect(url_for("dashboard"))

    return render_template(
        "equipment_form.html",
        title="Edit equipment",
        button_label="Save changes",
        values=values,
        statuses=statuses,
        equipment_types=equipment_types,
    )


@app.post("/equipment/<int:equipment_id>/delete")
@login_required
def delete_equipment(equipment_id):
    database = get_db()
    equipment = database.execute(
        """
        SELECT equipment_id, equipment_name, equipment_status,
               equipment_quantity, equipment_type
        FROM equipment
        WHERE equipment_id = ?
        """,
        (equipment_id,),
    ).fetchone()
    if equipment is None:
        abort(404)

    database.execute(
        """
        INSERT INTO deleted_equipment (
            equipment_id, equipment_name, equipment_status,
            equipment_quantity, equipment_type
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        tuple(equipment),
    )
    database.execute(
        "DELETE FROM equipment WHERE equipment_id = ?",
        (equipment_id,),
    )
    database.commit()
    flash("Equipment deleted.", "success")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    initialize_database()
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
