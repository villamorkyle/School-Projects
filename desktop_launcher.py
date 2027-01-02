import base64
import binascii
import logging
import os
import socket
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import webview
from waitress import serve


APP_NAME = "CEAComLabInventory"
APP_PORT = 52379
SERVER_START_TIMEOUT = 15


class DesktopApi:
    EXPORT_DETAILS = {
        "csv": ("equipment_inventory.csv", "CSV files (*.csv)"),
        "xlsx": ("equipment_inventory.xlsx", "Excel files (*.xlsx)"),
    }

    def __init__(self, application):
        self.application = application
        self.window = None

    def save_export(self, export_format, encoded_content):
        try:
            filename, file_type = self.EXPORT_DETAILS[export_format]
            content = base64.b64decode(encoded_content, validate=True)
            selected_paths = self.window.create_file_dialog(
                webview.FileDialog.SAVE,
                save_filename=filename,
                file_types=(file_type,),
            )
            if not selected_paths:
                return {"status": "cancelled"}

            Path(selected_paths[0]).write_bytes(content)
            return {"status": "success", "filename": filename}
        except (KeyError, binascii.Error, ValueError):
            self.application.logger.warning("Invalid desktop export request")
            return {
                "status": "error",
                "message": "Export failed because the file data was invalid.",
            }
        except Exception:
            self.application.logger.exception("Inventory export failed")
            return {
                "status": "error",
                "message": (
                    "Export failed. Check that the selected location is writable "
                    "and try again."
                ),
            }


def get_data_directory():
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        data_directory = Path(local_app_data) / APP_NAME
    else:
        data_directory = Path.home() / ".local" / "share" / APP_NAME
    data_directory.mkdir(parents=True, exist_ok=True)
    return data_directory


def configure_logging(application, log_path):
    handler = RotatingFileHandler(
        log_path,
        maxBytes=1_000_000,
        backupCount=2,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    application.logger.addHandler(handler)
    application.logger.setLevel(logging.INFO)


def ensure_port_available():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.bind(("127.0.0.1", APP_PORT))
    return APP_PORT


def show_startup_error(message):
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)
        return
    raise RuntimeError(message)


def wait_for_server(url, server_thread):
    deadline = time.monotonic() + SERVER_START_TIMEOUT
    while time.monotonic() < deadline:
        if not server_thread.is_alive():
            raise RuntimeError("The local inventory server stopped during startup.")
        try:
            with urlopen(url, timeout=0.5) as response:
                if response.status < 500:
                    return
        except (ConnectionError, TimeoutError, URLError):
            time.sleep(0.1)
    raise RuntimeError("The local inventory server did not start in time.")


def main():
    data_directory = get_data_directory()
    database_path = data_directory / "inventoryTable.db"
    os.environ["INVENTORY_DATABASE"] = str(database_path)

    import index

    configure_logging(index.app, data_directory / "app.log")
    index.initialize_database()
    try:
        port = ensure_port_available()
    except OSError:
        show_startup_error(
            "The inventory app is already running, or its local port is in use."
        )
        return

    server_thread = threading.Thread(
        target=serve,
        kwargs={
            "app": index.app,
            "host": "127.0.0.1",
            "port": port,
            "threads": 4,
        },
        daemon=True,
        name="inventory-web-server",
    )
    server_thread.start()

    app_url = f"http://127.0.0.1:{port}"
    try:
        wait_for_server(f"{app_url}/login", server_thread)
    except RuntimeError as error:
        show_startup_error(str(error))
        return

    desktop_api = DesktopApi(index.app)
    window = webview.create_window(
        "CEA Computer Laboratory Inventory",
        app_url,
        js_api=desktop_api,
        width=1200,
        height=800,
        min_size=(900, 600),
    )
    desktop_api.window = window
    webview.start(debug=False)


if __name__ == "__main__":
    main()
