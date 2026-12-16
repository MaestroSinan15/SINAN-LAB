                    INSERT INTO updates
                    (filename, storage_name, version, description,
                     file_size, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    filename,
                    storage_name,
                    version,
                    description,
                    len(file_data),
                    utc_now()
                ))

            set_setting("version", version)

        except Exception as error:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass

            print("[UPLOAD ERROR]", repr(error))
            self.send_json(500, {
                "success": False,
                "error": "Update konnte nicht gespeichert werden."
            })
            return

        self.send_json(201, {
            "success": True,
            "message": "Update erfolgreich veröffentlicht."
        })

    # --------------------------------------------------------
    # CREATOR: UPDATE LÖSCHEN
    # --------------------------------------------------------

    def handle_admin_delete_update(self, data):
        if not require_creator(self):
            return

        try:
            update_id = int(data.get("id"))
        except (TypeError, ValueError):
            self.send_json(400, {
                "success": False,
                "error": "Ungültige Update-ID."
            })
            return

        with connect_db() as db:
            row = db.execute(
                "SELECT * FROM updates WHERE id = ?",
                (update_id,)
            ).fetchone()

            if not row:
                self.send_json(404, {
                    "success": False,
                    "error": "Update nicht gefunden."
                })
                return

            db.execute(
                "DELETE FROM updates WHERE id = ?",
                (update_id,)
            )

        target = (UPLOAD_DIR / row["storage_name"]).resolve()
        if UPLOAD_DIR.resolve() in target.parents:
            try:
                target.unlink(missing_ok=True)
            except OSError as error:
                print("[DELETE FILE]", repr(error))

        self.send_json(200, {
            "success": True,
            "message": "Update gelöscht."
        })


# ------------------------------------------------------------
# START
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
