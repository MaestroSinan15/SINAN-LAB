// =====================================================
// SINAN LAB ULTRA
// LOGIN + OLLAMA + FREE + ULTIMATE + UPDATE CENTER
// =====================================================

const API = "/api";

let chatHistory = [];
let currentUser = null;
let isCreator = false;
let isUltimate = false;


// =====================================================
// HILFSFUNKTIONEN
// =====================================================

function byId(id) {
    return document.getElementById(id);
}

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#039;"
    })[char]);
}

async function request(endpoint, method = "POST", data = {}) {

    const options = {
        method,
        credentials: "same-origin",
        headers: {}
    };

    if (method !== "GET") {
        options.headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(data);
    }

    const response = await fetch(API + endpoint, options);

    let result;

    try {
        result = await response.json();
    } catch {
        throw new Error("Ungültige Serverantwort.");
    }

    if (!response.ok || result.success === false) {
        throw new Error(
            result.error ||
            result.message ||
            "Ein Fehler ist aufgetreten."
        );
    }

    return result;
}


// =====================================================
// LOGIN MODAL
// =====================================================

function showLogin() {
    byId("loginModal").classList.remove("hidden");
}

function closeLogin() {
    byId("loginModal").classList.add("hidden");
}


// =====================================================
// REGISTRIEREN
// =====================================================

async function register() {

    const username = byId("username").value.trim();
    const password = byId("password").value;

    if (!username || !password) {
        byId("message").textContent =
            "Bitte alle Felder ausfüllen.";
        return;
    }

    try {

        const result = await request("/register", "POST", {
            username,
            password
        });

        byId("message").textContent =
            result.message || "Konto erstellt!";

    } catch (error) {
        byId("message").textContent = error.message;
    }
}


// =====================================================
// LOGIN
// =====================================================

async function login() {

    const username = byId("username").value.trim();
    const password = byId("password").value;

    if (!username || !password) {
        byId("message").textContent =
            "Bitte Benutzername und Passwort eingeben.";
        return;
    }

    try {

        await request("/login", "POST", {
            username,
            password
        });

        await checkLogin();

        closeLogin();

    } catch (error) {
        byId("message").textContent = error.message;
    }
}


// =====================================================
// LOGIN STATUS
// =====================================================

async function checkLogin() {

    try {

        const result = await request("/me", "GET");

        if (!result.logged_in) {

            currentUser = null;
            isCreator = false;
            isUltimate = false;

            byId("dashboard").classList.add("hidden");

            return;
        }

        currentUser = result.username;
        isCreator = Boolean(result.is_creator);
        isUltimate = Boolean(result.is_ultimate);

        showDashboard();

    } catch (error) {

        console.error("Login-Prüfung:", error);

        currentUser = null;
        isCreator = false;
        isUltimate = false;

        byId("dashboard").classList.add("hidden");
    }
}


// =====================================================
// DASHBOARD
// =====================================================

function showDashboard() {

    byId("loginModal").classList.add("hidden");
    byId("dashboard").classList.remove("hidden");

    byId("welcomeText").textContent =
        "Willkommen, " + currentUser + "!";

    updateAccountStatus();

    if (isCreator) {
        byId("creatorPanel").classList.remove("hidden");
        loadCreatorPanel();
    } else {
        byId("creatorPanel").classList.add("hidden");
    }

    loadUpdates();
}


// =====================================================
// ACCOUNT STATUS
// =====================================================

function updateAccountStatus() {

    const status = byId("userUpgradeStatus");

    if (!status) return;

    if (isCreator) {
        status.textContent = "CREATOR";
    } else if (isUltimate) {
        status.textContent = "ULTIMATE";
    } else {
        status.textContent = "FREE";
    }

    if (byId("userVersionStatus")) {
        byId("userVersionStatus").textContent =
            "Angemeldet als: " + currentUser;
    }
}


// =====================================================
// LOGOUT
// =====================================================

async function logout() {

    try {
        await request("/logout", "POST", {});
    } catch (error) {
        console.error(error);
    }

    currentUser = null;
    isCreator = false;
    isUltimate = false;
    chatHistory = [];

    byId("dashboard").classList.add("hidden");
    byId("creatorPanel").classList.add("hidden");

    byId("chatMessages").innerHTML = `
        <div class="bot-message">
            Hallo! Ich bin SINAN.AI. Wie kann ich dir helfen?
        </div>
    `;
}


// =====================================================
// SINAN.AI CHAT - OLLAMA
// =====================================================

function addChatMessage(text, type) {

    const messages = byId("chatMessages");
    const message = document.createElement("div");

    message.className =
        type === "user" ? "user-message" : "bot-message";

    message.textContent = text;

    messages.appendChild(message);
    messages.scrollTop = messages.scrollHeight;
}


async function sendChat() {

    const input = byId("chatInput");
    const text = input.value.trim();

    if (!text) return;

    if (!currentUser) {
        addChatMessage("Bitte melde dich zuerst an.", "bot");
        return;
    }

    input.value = "";

    addChatMessage(text, "user");

    chatHistory.push({
        role: "user",
        content: text
    });

    try {

        const result = await request("/chat", "POST", {
            messages: chatHistory
        });

        const answer =
            result.reply ||
            result.response ||
            result.message ||
            result.content ||
            "Keine Antwort erhalten.";

        addChatMessage(answer, "bot");

        chatHistory.push({
            role: "assistant",
            content: answer
        });

    } catch (error) {

        addChatMessage(
            "Fehler: " + error.message,
            "bot"
        );
    }
}


// =====================================================
// CREATOR VERIFIZIEREN
// =====================================================

async function verifyCreator() {

    try {

        const result = await request("/me", "GET");

        return Boolean(
            result.logged_in && result.is_creator
        );

    } catch {
        return false;
    }
}


// =====================================================
// CREATOR PANEL LADEN
// =====================================================

async function loadCreatorPanel() {

    if (!await verifyCreator()) {
        alert("Keine Berechtigung!");
        return;
    }

    try {

        const result = await request(
            "/admin/overview",
            "POST",
            {}
        );

        const settings = result.settings || {};

        byId("siteLocked").checked =
            Boolean(settings.site_locked);

        byId("maintenance").checked =
            Boolean(settings.maintenance);

        byId("ultimateMode").checked =
            Boolean(settings.ultimate_mode);

        // NEU: FREE-MODUS
        if (byId("freeMode")) {
            byId("freeMode").checked =
                settings.free_mode !== false;
        }

        byId("announcement").value =
            settings.announcement || "";

        byId("siteVersion").value =
            settings.version || "1.0.0";

        renderUsers(result.users || []);
        renderAdminUpdates(result.updates || []);

        byId("creatorMessage").textContent =
            "Creator Panel geladen.";

    } catch (error) {

        byId("creatorMessage").textContent =
            "Fehler: " + error.message;
    }
}


// =====================================================
// BENUTZERVERWALTUNG
// =====================================================

function renderUsers(users) {

    const container = byId("userList");

    container.innerHTML = "";

    byId("userCount").textContent =
        users.length + " Benutzer";

    if (users.length === 0) {
        container.textContent =
            "Keine Benutzer vorhanden.";
        return;
    }

    users.forEach(user => {

        const row = document.createElement("div");

        row.className = "user-row";

        const name = escapeHTML(user.username);

        const status = user.is_banned
            ? "GESPERRT"
            : user.is_ultimate
                ? "ULTIMATE"
                : "FREE";

        row.innerHTML = `
            <div class="user-info">
                <strong>${name}</strong>
                <span>${status}</span>
            </div>

            <div class="user-actions">

                <button
                    onclick="changeUltimate(
                        ${Number(user.id)},
                        ${user.is_ultimate ? "false" : "true"}
                    )">
                    ${user.is_ultimate
                        ? "ULTIMATE ENTZIEHEN"
                        : "ULTIMATE GEBEN"}
                </button>

                <button
                    onclick="changeUserStatus(
                        ${Number(user.id)},
                        ${user.is_banned ? "false" : "true"}
                    )">
                    ${user.is_banned
                        ? "FREIGEBEN"
                        : "SPERREN"}
                </button>

            </div>
        `;

        container.appendChild(row);
    });
}


// =====================================================
// ULTIMATE VERGEBEN / ENTZIEHEN
// =====================================================

async function changeUltimate(userId, enable) {

    if (!await verifyCreator()) {
        alert("Keine Berechtigung!");
        return;
    }

    try {

        await request("/admin/ultimate", "POST", {
            user_id: userId,
            action: enable ? "enable" : "disable"
        });

        byId("creatorMessage").textContent =
            enable
                ? "Ultimate wurde vergeben."
                : "Ultimate wurde entzogen.";

        await loadCreatorPanel();

    } catch (error) {

        byId("creatorMessage").textContent =
            "Fehler: " + error.message;
    }
}


// =====================================================
// BENUTZER SPERREN / FREIGEBEN
// =====================================================

async function changeUserStatus(userId, banned) {

    if (!await verifyCreator()) {
        alert("Keine Berechtigung!");
        return;
    }

    try {

        await request("/admin/user-action", "POST", {
            user_id: userId,
            action: banned ? "ban" : "unban"
        });

        await loadCreatorPanel();

    } catch (error) {

        byId("creatorMessage").textContent =
            "Fehler: " + error.message;
    }
}


// =====================================================
// CREATOR EINSTELLUNGEN SPEICHERN
// =====================================================

async function saveCreatorSettings() {

    if (!await verifyCreator()) {
        alert("Keine Berechtigung!");
        return;
    }

    const settings = {

        site_locked:
            byId("siteLocked").checked,

        maintenance:
            byId("maintenance").checked,

        ultimate_mode:
            byId("ultimateMode").checked,

        // NEU: FREE-MODUS SPEICHERN
        free_mode:
            byId("freeMode")
                ? byId("freeMode").checked
                : true,

        announcement:
            byId("announcement").value,

        version:
            byId("siteVersion").value.trim()

    };

    try {

        await request(
            "/admin/settings",
            "POST",
            settings
        );

        byId("creatorMessage").textContent =
            "Alle Einstellungen wurden gespeichert!";

        await loadPublicStatus();

    } catch (error) {

        byId("creatorMessage").textContent =
            "Fehler: " + error.message;
    }
}


// =====================================================
// ÖFFENTLICHE UPDATES
// =====================================================

async function loadUpdates() {

    const container = byId("updatesList");

    if (!container) return;

    try {

        const result = await request("/updates", "GET");

        const updates = result.updates || [];

        container.innerHTML = "";

        if (updates.length === 0) {

            container.innerHTML = `
                <div class="feature-card">
                    <h3>KEINE UPDATES</h3>
                    <p>Aktuell sind keine Updates veröffentlicht.</p>
                </div>
            `;

            return;
        }

        updates.forEach(update => {

            const card = document.createElement("div");

            card.className = "feature-card";

            card.innerHTML = `
                <h3>VERSION ${escapeHTML(update.version)}</h3>

                <p>${escapeHTML(update.description)}</p>

                <p>DATEI: ${escapeHTML(update.filename)}</p>

                <a
                    class="download-button"
                    href="/downloads/${Number(update.id)}">
                    UPDATE HERUNTERLADEN
                </a>
            `;

            container.appendChild(card);
        });

    } catch (error) {

        container.innerHTML = `
            <div class="feature-card">
                <h3>UPDATE CENTER</h3>
                <p>${escapeHTML(error.message)}</p>
            </div>
        `;
    }
}


// =====================================================
// UPDATE HOCHLADEN
// =====================================================

async function uploadUpdate() {

    if (!await verifyCreator()) {
        alert("Keine Berechtigung!");
        return;
    }

    const fileInput = byId("updateFile");
    const version = byId("updateVersion").value.trim();
    const description =
        byId("updateDescription").value.trim();

    if (!version) {
        byId("uploadMessage").textContent =
            "Bitte eine Versionsnummer eingeben.";
        return;
    }

    if (!fileInput.files.length) {
        byId("uploadMessage").textContent =
            "Bitte eine EXE- oder ZIP-Datei auswählen.";
        return;
    }

    const file = fileInput.files[0];

    const allowed = [".exe", ".zip"];

    const extension = file.name
        .substring(file.name.lastIndexOf("."))
        .toLowerCase();

    if (!allowed.includes(extension)) {
        byId("uploadMessage").textContent =
            "Nur EXE- und ZIP-Dateien sind erlaubt.";
        return;
    }

    if (file.size > 100 * 1024 * 1024) {
        byId("uploadMessage").textContent =
            "Die Datei darf maximal 100 MB groß sein.";
        return;
    }

    const formData = new FormData();

    formData.append("file", file);
    formData.append("version", version);
    formData.append("description", description);

    const button = byId("uploadUpdateButton");

    button.disabled = true;

    byId("uploadMessage").textContent =
        "Update wird hochgeladen...";

    try {

        const response = await fetch(
            API + "/admin/upload",
            {
                method: "POST",
                credentials: "same-origin",
                body: formData
            }
        );

        const result = await response.json();

        if (!response.ok || result.success === false) {
            throw new Error(
                result.error || "Upload fehlgeschlagen."
            );
        }

        byId("uploadMessage").textContent =
            "Update erfolgreich veröffentlicht!";

        fileInput.value = "";
        byId("updateVersion").value = "";
        byId("updateDescription").value = "";

        await loadCreatorPanel();
        await loadUpdates();

    } catch (error) {

        byId("uploadMessage").textContent =
            "Fehler: " + error.message;

    } finally {

        button.disabled = false;
    }
}


// =====================================================
// CREATOR UPDATE LISTE
// =====================================================

function renderAdminUpdates(updates) {

    const container = byId("adminUpdatesList");

    container.innerHTML = "";

    if (updates.length === 0) {
        container.textContent =
            "Noch keine Updates veröffentlicht.";
        return;
    }

    updates.forEach(update => {

        const item = document.createElement("div");

        item.className = "update-admin-item";

        item.innerHTML = `
            <div>
                <strong>
                    Version ${escapeHTML(update.version)}
                </strong>

                <p>${escapeHTML(update.filename)}</p>

                <small>
                    ${escapeHTML(update.description)}
                </small>
            </div>

            <button onclick="deleteUpdate(${Number(update.id)})">
                LÖSCHEN
            </button>
        `;

        container.appendChild(item);
    });
}


// =====================================================
// UPDATE LÖSCHEN
// =====================================================

async function deleteUpdate(updateId) {

    if (!await verifyCreator()) {
        alert("Keine Berechtigung!");
        return;
    }

    if (!confirm("Möchtest du dieses Update wirklich löschen?")) {
        return;
    }

    try {

        await request("/admin/delete-update", "POST", {
            id: updateId
        });

        byId("creatorMessage").textContent =
            "Update gelöscht.";

        await loadCreatorPanel();
        await loadUpdates();

    } catch (error) {

        byId("creatorMessage").textContent =
            "Fehler: " + error.message;
    }
}


// =====================================================
// WEBSITE STATUS
// =====================================================

async function loadPublicStatus() {

    try {

        const result = await request(
            "/public-status",
            "GET"
        );

        const notice = byId("siteNotice");

        if (!notice) return;

        let messages = [];

        if (result.maintenance) {
            messages.push("Wartungsarbeiten aktiv.");
        }

        if (result.site_locked) {
            messages.push("Die Website ist gesperrt.");
        }

        if (result.announcement) {
            messages.push(result.announcement);
        }

        if (messages.length > 0) {

            notice.textContent = messages.join(" | ");
            notice.classList.remove("hidden");

        } else {

            notice.classList.add("hidden");
        }

    } catch (error) {

        console.error("Website-Status:", error);
    }
}


// =====================================================
// START
// =====================================================

document.addEventListener("DOMContentLoaded", () => {

    if (byId("creatorPanel")) {
        byId("creatorPanel").classList.add("hidden");
    }

    if (byId("dashboard")) {
        byId("dashboard").classList.add("hidden");
    }

    if (byId("loginModal")) {
        byId("loginModal").classList.add("hidden");
    }

    if (byId("chatInput")) {

        byId("chatInput").addEventListener(
            "keydown",
            event => {
                if (event.key === "Enter") {
                    sendChat();
                }
            }
        );
    }

    if (byId("password")) {

        byId("password").addEventListener(
            "keydown",
            event => {
                if (event.key === "Enter") {
                    login();
                }
            }
        );
    }

    loadPublicStatus();
    checkLogin();

});
