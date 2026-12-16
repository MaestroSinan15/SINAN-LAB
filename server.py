            ).fetchone()

        if not row:
            self.send_json(404, {
                "success": False,
                "error": "Update nicht gefunden."
            })
            return

        self.send_update_file(row)

    def send_update_file(self, row):
        try:
            target = safe_update_path(row["storage_name"])
            if not target.is_file():
                raise FileNotFoundError
            data = target.read_bytes()
        except (OSError, ValueError):
            self.send_json(404, {
                "success": False,
                "error": "Update-Datei wurde nicht gefunden."
            })
            return

        filename = row["filename"].replace('"', "")
        self.send_response(200)
        self.send_header(
            "Content-Type", "application/octet-stream"
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{filename}"'
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    # --------------------------------------------------------
    # STATISCHE WEBSITE-DATEIEN
    # --------------------------------------------------------

    def serve_static(self, url_path, head_only=False):
        if url_path in ("", "/"):
            url_path = "/index.html"

        relative = unquote(url_path).lstrip("/")
        target = (BASE_DIR / relative).resolve()

        if BASE_DIR.resolve() not in target.parents and target != BASE_DIR.resolve():
            self.send_error(403)
            return

        if not target.is_file():
            self.send_error(404, "Datei nicht gefunden")
            return

        try:
            data = target.read_bytes()
        except OSError:
            self.send_error(500, "Datei konnte nicht gelesen werden")
            return

        content_type, _ = guess_type(str(target))
        if not content_type:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type in (
            "application/javascript", "application/json"
        ):
            content_type += "; charset=utf-8"

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

        if not head_only:
            self.wfile.write(data)


# ------------------------------------------------------------
# SERVER STARTEN
# ------------------------------------------------------------

def main():
    setup_database()

    server = ThreadingHTTPServer((HOST, PORT), SinanLabHandler)
    server.daemon_threads = True

    print("==============================================")
    print(" SINAN LAB ULTRA SERVER")
    print("==============================================")
    print(f"Server läuft auf {HOST}:{PORT}")
    print(f"Datenbank: {DATABASE}")
    print(f"Update-Ordner: {UPLOAD_DIR}")
    print(f"Creator-Benutzername: {CREATOR_USERNAME}")
    print(f"Ollama URL: {OLLAMA_URL}")
    print(f"Ollama Modell: {OLLAMA_MODEL}")
    print("==============================================")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer wird beendet...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
