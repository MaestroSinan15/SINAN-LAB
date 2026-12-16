                        INSERT INTO updates
                        (id, filename, storage_name, version,
                         description, file_size, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        update_id,
                        filename,
                        storage_name,
                        version,
                        description,
                        len(file_data),
                        created_at
                    ))
                    db.commit()

            except Exception:
                target.unlink(missing_ok=True)
                raise

            set_setting("version", version)

            self.send_json({
                "success": True,
                "message": "Update veröffentlicht.",
                "update_id": update_id,
                "filename": filename,
                "version": version
            })

        except ValueError as error:
            self.send_json({"error": str(error)}, 400)

        except Exception as error:
            print("Upload Fehler:", error)
            self.send_json({
                "error": "Upload fehlgeschlagen."
            }, 500)

    # ======================================
    # DELETE UPDATE
    # ======================================

    def admin_delete_update(self, data):
        if not self.require_creator():
            return

        update_id = str(data.get("update_id", ""))

        with connect_db() as db:
            update = db.execute("""
                SELECT storage_name FROM updates WHERE id=?
            """, (update_id,)).fetchone()

            if not update:
                self.send_json({
                    "error": "Update nicht gefunden."
                }, 404)
                return

            db.execute("DELETE FROM updates WHERE id=?", (update_id,))
            db.commit()

        target = (
            UPLOAD_DIR / update["storage_name"]
        ).resolve()

        if target.is_relative_to(UPLOAD_DIR.resolve()):
            target.unlink(missing_ok=True)

        self.send_json({"success": True})

    # ======================================
    # LOGGING
    # ======================================

    def log_message(self, fmt, *args):
        print(self.address_string(), "-", fmt % args)


# ==========================================
# START
# ==========================================

if __name__ == "__main__":
    setup_database()

    print("================================")
    print("       SINAN LAB ULTRA")
    print("       UPGRADE SYSTEM")
    print("================================")

    print("KI-Modell:", OLLAMA_MODEL)
    print("Ollama:", OLLAMA_URL)
    print("Port:", PORT)

    server = ThreadingHTTPServer(
        (HOST, PORT),
        SinanServer
    )

    print("SINAN LAB gestartet!")
    print(f"Website-Server läuft auf {HOST}:{PORT}")

    server.serve_forever()
