# Computer Laboratory Inventory Manager

A local Flask web application for managing computer laboratory equipment. It uses
the existing SQLite database file, `inventoryTable.db`.

## Run locally

From the project directory, create and activate a virtual environment, then install
the dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Start the web application:

```powershell
python index.py
```

Open <http://127.0.0.1:5000> in your browser. The app creates the database and
tables on first run. The default login is `comlab_admin` / `ce@c0mlab`.
Use the theme button to switch between mint-green light and dark themes; the
selection is saved in your browser.

The Flask development server is intended for local development. Do not expose it
to the public internet.

## Build the Windows desktop app

Build the executable on Windows. In PowerShell, create and activate a build
environment, install the desktop/build tools, and run the build script:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-build.txt
.\build_windows.ps1
```

The single-file app is created at `dist\CEAComLabInventory.exe`. It opens the
inventory in its own window and runs the web server only on this computer. The
Microsoft Edge WebView2 Runtime is needed on the target device.

The desktop app stores its database at
`%LOCALAPPDATA%\CEAComLabInventory\inventoryTable.db`, independently of the EXE.
The first launch creates it. To move existing inventory, close the app and copy
`inventoryTable.db` from the old device's same Local AppData folder to the new
device. Replacing the EXE during an update leaves the database in place; back it
up before installing an update that changes the database schema.
Unexpected server errors are logged to
`%LOCALAPPDATA%\CEAComLabInventory\app.log`.
Exporting from the desktop app opens a Save dialog for the CSV or Excel file.

## Inventory data

Equipment statuses are stored in `equipment_statuses` and equipment categories
in `equipment_type`. Both tables enforce case-insensitive unique names, and the
add/edit forms load their choices from these tables. Default statuses include
Available, In Use, For Repair, Under Maintenance, Reserved, and Retired.
Categories include Computer Components, Computer Peripherals, Laboratory Tools,
Networking Equipment, and Power and Cables.

Existing inventory is preserved during startup migration. Older equipment without
a category is assigned `Other / Unclassified`. Deleted records are copied into
`deleted_equipment` before they are removed from the active `equipment` table;
the archive uses the same columns as `equipment`.

## Import and export

Use the dashboard buttons to import CSV or Excel (`.xlsx`) files, or export the
current inventory in either format. Imports use the first row as headers and
require `Equipment Name`, `Status`, `Equipment Type`, and `Quantity`. The optional
`Equipment ID` column from an export is ignored; imported records receive new IDs.
Statuses and equipment types must match the database lookup values. Imports are
validated as a batch, so an invalid row cancels the entire import. Uploads are
limited to 5 MB.

## Run tests

```powershell
python -m unittest discover -s tests
```
