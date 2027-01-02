import csv
from contextlib import closing
from io import BytesIO, StringIO
import sqlite3
import tempfile
import unittest
from pathlib import Path

import index
from openpyxl import Workbook, load_workbook


class InventoryAppTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test_inventory.db"
        self.app = index.app
        self.previous_database = self.app.config["DATABASE"]
        self.app.config.update(
            DATABASE=str(self.database_path),
            TESTING=True,
            SECRET_KEY="test-secret",
        )
        index.initialize_database()
        self.client = self.app.test_client()

    def tearDown(self):
        self.app.config["DATABASE"] = self.previous_database
        self.temp_dir.cleanup()

    def get_csrf_token(self):
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as session:
            return session["_csrf_token"]

    def login(self):
        token = self.get_csrf_token()
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "comlab_admin",
                "password": "ce@c0mlab",
            },
            follow_redirects=True,
        )

    def test_dashboard_requires_login(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_unexpected_error_displays_a_generic_actionable_message(self):
        with self.app.test_request_context("/"):
            try:
                raise RuntimeError("private diagnostic detail")
            except RuntimeError as error:
                response = self.app.make_response(
                    self.app.handle_user_exception(error)
                )

        self.assertEqual(response.status_code, 500)
        self.assertIn(b"The action could not be completed", response.data)
        self.assertNotIn(b"private diagnostic detail", response.data)

    def test_login_has_accessible_password_visibility_toggle(self):
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'data-theme-toggle', response.data)
        self.assertIn(b'data-password-toggle', response.data)
        self.assertIn(b'aria-label="Show password"', response.data)
        self.assertIn(b"app.js", response.data)

    def test_project_logo_is_served(self):
        with self.client.get("/logo.png") as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "image/png")

    def test_login_rejects_external_next_url(self):
        token = self.get_csrf_token()
        response = self.client.post(
            "/login?next=//example.invalid",
            data={
                "csrf_token": token,
                "username": "comlab_admin",
                "password": "ce@c0mlab",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")

    def test_login_and_equipment_crud(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Equipment inventory", response.data)
        self.assertIn(b'data-theme-toggle', response.data)

        with self.client.session_transaction() as session:
            token = session["_csrf_token"]

        response = self.client.post(
            "/equipment/add",
            data={
                "csrf_token": token,
                "name": "Lab computer",
                "status": "Available",
                "equipment_type": "Computer Components",
                "quantity": "12",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Lab computer", response.data)
        self.assertIn(b"12", response.data)
        self.assertIn(b"Computer Components", response.data)

        with closing(sqlite3.connect(self.database_path)) as database:
            equipment_id = database.execute(
                "SELECT equipment_id FROM equipment WHERE equipment_name = ?",
                ("Lab computer",),
            ).fetchone()[0]

        response = self.client.get("/?q=computer")
        self.assertIn(b"Lab computer", response.data)
        self.assertNotIn(b"No equipment matched", response.data)

        response = self.client.post(
            f"/equipment/{equipment_id}/edit",
            data={
                "csrf_token": token,
                "name": "Updated computer",
                "status": "In Use",
                "equipment_type": "Computer Peripherals",
                "quantity": "10",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Updated computer", response.data)
        self.assertIn(b"Computer Peripherals", response.data)

        response = self.client.post(
            f"/equipment/{equipment_id}/delete",
            data={"csrf_token": token},
            follow_redirects=True,
        )
        self.assertNotIn(b"Updated computer", response.data)
        self.assertIn(b"No equipment has been added yet", response.data)
        with closing(sqlite3.connect(self.database_path)) as database:
            active_count = database.execute(
                "SELECT COUNT(*) FROM equipment"
            ).fetchone()[0]
            deleted = database.execute(
                """
                SELECT equipment_name, equipment_status, equipment_quantity,
                       equipment_type
                FROM deleted_equipment
                """
            ).fetchone()
            equipment_columns = [
                row[1] for row in database.execute("PRAGMA table_info(equipment)")
            ]
            deleted_columns = [
                row[1]
                for row in database.execute("PRAGMA table_info(deleted_equipment)")
            ]
        self.assertEqual(active_count, 0)
        self.assertEqual(
            deleted,
            ("Updated computer", "In Use", "10", "Computer Peripherals"),
        )
        self.assertEqual(deleted_columns, equipment_columns)

    def test_invalid_quantity_does_not_create_equipment(self):
        self.login()
        with self.client.session_transaction() as session:
            token = session["_csrf_token"]

        response = self.client.post(
            "/equipment/add",
            data={
                "csrf_token": token,
                "name": "Bad quantity item",
                "status": "Available",
                "equipment_type": "Computer Components",
                "quantity": "-1",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Quantity must be a whole number", response.data)
        with closing(sqlite3.connect(self.database_path)) as database:
            count = database.execute(
                "SELECT COUNT(*) FROM equipment"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_statuses_and_types_are_loaded_from_lookup_tables(self):
        self.login()
        with closing(sqlite3.connect(self.database_path)) as database:
            database.execute(
                "INSERT INTO equipment_statuses (status_name) VALUES (?)",
                ("Needs Inspection",),
            )
            database.execute(
                "INSERT INTO equipment_type (type_name) VALUES (?)",
                ("Display Devices",),
            )
            database.execute(
                "INSERT OR IGNORE INTO equipment_statuses (status_name) VALUES (?)",
                ("available",),
            )
            database.commit()
            available_count = database.execute(
                """
                SELECT COUNT(*) FROM equipment_statuses
                WHERE status_name = ? COLLATE NOCASE
                """,
                ("AVAILABLE",),
            ).fetchone()[0]

        response = self.client.get("/equipment/add")
        self.assertIn(b"Needs Inspection", response.data)
        self.assertIn(b"Display Devices", response.data)
        self.assertEqual(available_count, 1)

    def test_imports_equipment_from_csv(self):
        self.login()
        with self.client.session_transaction() as session:
            token = session["_csrf_token"]

        response = self.client.post(
            "/equipment/import",
            data={
                "csrf_token": token,
                "file": (
                    BytesIO(
                        b"Equipment Name,Status,Equipment Type,Quantity\r\n"
                        b"CSV workstation,Available,Computer Components,8\r\n"
                    ),
                    "equipment.csv",
                ),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn(b"CSV workstation", response.data)
        with closing(sqlite3.connect(self.database_path)) as database:
            row = database.execute(
                """
                SELECT equipment_name, equipment_status, equipment_type,
                       equipment_quantity
                FROM equipment
                """
            ).fetchone()
        self.assertEqual(row, ("CSV workstation", "Available", "Computer Components", "8"))

    def test_imports_equipment_from_excel(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.append(("Equipment Name", "Status", "Equipment Type", "Quantity"))
        worksheet.append(("Excel workstation", "In Use", "Computer Peripherals", 3))
        excel_file = BytesIO()
        workbook.save(excel_file)
        workbook.close()

        self.login()
        with self.client.session_transaction() as session:
            token = session["_csrf_token"]

        response = self.client.post(
            "/equipment/import",
            data={
                "csrf_token": token,
                "file": (BytesIO(excel_file.getvalue()), "equipment.xlsx"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn(b"Excel workstation", response.data)
        with closing(sqlite3.connect(self.database_path)) as database:
            row = database.execute(
                """
                SELECT equipment_name, equipment_status, equipment_type,
                       equipment_quantity
                FROM equipment
                """
            ).fetchone()
        self.assertEqual(row, ("Excel workstation", "In Use", "Computer Peripherals", "3"))

    def test_invalid_import_does_not_partially_insert_records(self):
        self.login()
        with self.client.session_transaction() as session:
            token = session["_csrf_token"]

        response = self.client.post(
            "/equipment/import",
            data={
                "csrf_token": token,
                "file": (
                    BytesIO(
                        b"Equipment Name,Status,Equipment Type,Quantity\r\n"
                        b"Valid row,Available,Computer Components,2\r\n"
                        b"Invalid row,Unknown,Computer Components,1\r\n"
                    ),
                    "equipment.csv",
                ),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn(b"Import cancelled", response.data)
        with closing(sqlite3.connect(self.database_path)) as database:
            count = database.execute(
                "SELECT COUNT(*) FROM equipment"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_exports_inventory_to_csv_and_excel(self):
        with closing(sqlite3.connect(self.database_path)) as database:
            database.execute(
                """
                INSERT INTO equipment (
                    equipment_name, equipment_status, equipment_quantity,
                    equipment_type
                )
                VALUES (?, ?, ?, ?)
                """,
                ("Export workstation", "Available", "5", "Computer Components"),
            )
            database.commit()

        self.login()
        csv_response = self.client.get("/equipment/export.csv")
        self.assertEqual(csv_response.status_code, 200)
        csv_rows = list(csv.reader(StringIO(csv_response.data.decode("utf-8-sig"))))
        self.assertEqual(
            csv_rows[0],
            ["Equipment ID", "Equipment Name", "Status", "Equipment Type", "Quantity"],
        )
        self.assertEqual(csv_rows[1][1:], [
            "Export workstation",
            "Available",
            "Computer Components",
            "5",
        ])

        excel_response = self.client.get("/equipment/export.xlsx")
        self.assertEqual(excel_response.status_code, 200)
        workbook = load_workbook(BytesIO(excel_response.data), read_only=True)
        try:
            excel_rows = list(workbook.active.iter_rows(values_only=True))
        finally:
            workbook.close()
        self.assertEqual(
            excel_rows[0],
            ("Equipment ID", "Equipment Name", "Status", "Equipment Type", "Quantity"),
        )
        self.assertEqual(excel_rows[1][1:], (
            "Export workstation",
            "Available",
            "Computer Components",
            "5",
        ))

    def test_invalid_status_is_rejected(self):
        self.login()
        with self.client.session_transaction() as session:
            token = session["_csrf_token"]

        response = self.client.post(
            "/equipment/add",
            data={
                "csrf_token": token,
                "name": "Invalid status equipment",
                "status": "Invented status",
                "equipment_type": "Computer Components",
                "quantity": "1",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Select a status from the list", response.data)
        with closing(sqlite3.connect(self.database_path)) as database:
            count = database.execute(
                "SELECT COUNT(*) FROM equipment"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_legacy_equipment_is_migrated_without_data_loss(self):
        legacy_database = Path(self.temp_dir.name) / "legacy_inventory.db"
        with closing(sqlite3.connect(legacy_database)) as database:
            database.execute(
                """
                CREATE TABLE equipment (
                    equipment_id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                    equipment_name TEXT,
                    equipment_status TEXT,
                    equipment_quantity TEXT
                )
                """
            )
            database.execute(
                """
                INSERT INTO equipment
                    (equipment_name, equipment_status, equipment_quantity)
                VALUES (?, ?, ?)
                """,
                ("Legacy desktop", "Operational", "4"),
            )
            database.commit()

        previous_database = self.app.config["DATABASE"]
        self.app.config["DATABASE"] = str(legacy_database)
        try:
            index.initialize_database()
            with closing(sqlite3.connect(legacy_database)) as database:
                row = database.execute(
                    """
                    SELECT equipment_name, equipment_status, equipment_quantity,
                           equipment_type
                    FROM equipment
                    """
                ).fetchone()
                equipment_columns = [
                    column[1]
                    for column in database.execute("PRAGMA table_info(equipment)")
                ]
                deleted_columns = [
                    column[1]
                    for column in database.execute(
                        "PRAGMA table_info(deleted_equipment)"
                    )
                ]
                legacy_status_count = database.execute(
                    """
                    SELECT COUNT(*) FROM equipment_statuses
                    WHERE status_name = ? COLLATE NOCASE
                    """,
                    ("Operational",),
                ).fetchone()[0]
            self.assertEqual(
                row,
                ("Legacy desktop", "Operational", "4", "Other / Unclassified"),
            )
            self.assertEqual(deleted_columns, equipment_columns)
            self.assertEqual(legacy_status_count, 1)
        finally:
            self.app.config["DATABASE"] = previous_database

    def test_post_without_csrf_token_is_rejected(self):
        response = self.client.post(
            "/login",
            data={"username": "comlab_admin", "password": "ce@c0mlab"},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
