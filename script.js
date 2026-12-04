// =====================================
// SINAN LAB ULTRA - CREATOR EDITION
// =====================================

let chatHistory = [];

const API = "/api";


// =====================================
// LOGIN FENSTER
// =====================================

function showLogin() {
    document.getElementById("loginModal").classList.remove("hidden");
}

function closeLogin() {
    document.getElementById("loginModal").classList.add("hidden");
}


// =====================================
// MELDUNGEN
// =====================================

function showMessage(text, success = false) {
    const message = document.getElementById("message");

    message.textContent = text;
    message.style.color = success ? "#80eea7" : "#ff7777";
}


// =====================================
// API ANFRAGE
// =====================================

async function apiRequest(endpoint, data = {}) {
    const response = await fetch(API + endpoint, {
        method: "POST",
        headers: {
            "Content-Type": "application/json"
        },
        credentials: "same-origin",
        body: JSON.stringify(data)
    });

    const result = await response.json();

    if (!response.ok) {
        throw new Error(result.error || "Ein Fehler ist aufgetreten.");
    }

    return result;
}


// =====================================
// REGISTRIERUNG
// =====================================

async function register() {
    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value;

    try {
        await apiRequest("/register", { username, password });

        showMessage("Konto erfolgreich erstellt!", true);

    } catch (error) {
        showMessage(error.message);
    }
}


// =====================================
// LOGIN
// =====================================

async function login() {
    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value;

    try {
        await apiRequest("/login", { username, password });

        document.getElementById("loginModal").classList.add("hidden");

        await checkLogin();

    } catch (error) {
        showMessage(error.message);
    }
}


// =====================================
// LOGIN PRÜFEN
// =====================================

async function checkLogin() {
    try {
        const response = await fetch(API + "/me", {
            credentials: "same-origin",
            cache: "no-store"
        });

        if (!response.ok) return;

        const data = await response.json();

        if (data.logged_in) {
            showDashboard(data.username, data.is_creator);
        }

    } catch (error) {
        console.error(error);
    }
}


// =====================================
// DASHBOARD
// =====================================

function showDashboard(username, isCreator = false) {

    document.getElementById("home").classList.add("hidden");
    document.getElementById("features").classList.add("hidden");
    document.getElementById("download").classList.add("hidden");

    document.getElementById("dashboard").classList.remove("hidden");

    document.getElementById("welcomeText").textContent =
        "Angemeldet als " + username;

    const creatorPanel = document.getElementById("creatorDashboard");

    creatorPanel.classList.add("hidden");

    chatHistory = [];

    if (isCreator && username.toLowerCase() === "creator") {
        creatorPanel.classList.remove("hidden");
        loadCreatorDashboard();
    }
}


// =====================================
// LOGOUT
// =====================================

async function logout() {

    try {
        await apiRequest("/logout");
    } catch (error) {
        console.error(error);
    }

    chatHistory = [];

    document.getElementById("dashboard").classList.add("hidden");
    document.getElementById("creatorDashboard").classList.add("hidden");

    document.getElementById("home").classList.remove("hidden");
    document.getElementById("features").classList.remove("hidden");
    document.getElementById("download").classList.remove("hidden");
}


// =====================================
// CHAT
// =====================================

async function sendChat() {

    const input = document.getElementById("chatInput");
    const text = input.value.trim();

    if (!text) return;

    input.value = "";

    const messages = document.getElementById("chatMessages");

    const userMessage = document.createElement("div");
    userMessage.className = "user-message";
    userMessage.textContent = text;

    messages.appendChild(userMessage);

    chatHistory.push({
        role: "user",
        content: text
    });

    const loading = document.createElement("div");
    loading.className = "bot-message";
    loading.textContent = "SINAN.AI denkt nach...";

    messages.appendChild(loading);

    messages.scrollTop = messages.scrollHeight;

    try {

        const response = await fetch(API + "/chat", {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                messages: chatHistory
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.error || "Serverfehler.");
        }

        loading.textContent = data.reply;

        chatHistory.push({
            role: "assistant",
            content: data.reply
        });

    } catch (error) {
        loading.textContent = "Fehler: " + error.message;
    }

    messages.scrollTop = messages.scrollHeight;
}


// =====================================
// CREATOR DASHBOARD LADEN
// =====================================

async function loadCreatorDashboard() {

    const userList = document.getElementById("userList");

    userList.textContent = "Lade Benutzer ...";

    try {

        const data = await apiRequest("/admin/overview");

        document.getElementById("userCount").textContent =
            data.user_count;

        document.getElementById("currentVersion").textContent =
            data.settings.version;

        document.getElementById("ultimateStatus").textContent =
            data.settings.ultimate_mode ? "AKTIV" : "AUS";

        document.getElementById("siteLocked").checked =
            data.settings.site_locked;

        document.getElementById("maintenance").checked =
            data.settings.maintenance;

        document.getElementById("ultimateMode").checked =
            data.settings.ultimate_mode;

        document.getElementById("announcement").value =
            data.settings.announcement || "";

        document.getElementById("versionInput").value =
            data.settings.version;

        renderUsers(data.users);

        creatorMessage("Dashboard aktualisiert.", true);

    } catch (error) {

        userList.textContent = error.message;

        creatorMessage(error.message);
    }
}


// =====================================
// BENUTZER ANZEIGEN
// =====================================

function renderUsers(users) {

    const container = document.getElementById("userList");

    container.replaceChildren();

    if (!users.length) {
        container.textContent = "Keine Benutzer vorhanden.";
        return;
    }

    users.forEach(user => {

        const row = document.createElement("div");

        row.className = "creator-user";

        const name = document.createElement("span");

        name.textContent =
            user.username + (user.is_banned ? " (GESPERRT)" : "");

        const button = document.createElement("button");

        if (user.username.toLowerCase() === "creator") {

            button.textContent = "CREATOR";
            button.disabled = true;

        } else {

            button.textContent = user.is_banned
                ? "ENTSPERREN"
                : "SPERREN";

            button.addEventListener("click", () => {
                changeUserStatus(
                    user.id,
                    user.is_banned ? "unban" : "ban"
                );
            });
        }

        row.appendChild(name);
        row.appendChild(button);

        container.appendChild(row);
    });
}


// =====================================
// BENUTZER SPERREN / ENTSPERREN
// =====================================

async function changeUserStatus(userId, action) {

    try {

        await apiRequest("/admin/user-action", {
            user_id: userId,
            action: action
        });

        await loadCreatorDashboard();

    } catch (error) {

        creatorMessage(error.message);
    }
}


// =====================================
// EINSTELLUNGEN SPEICHERN
// =====================================

async function saveCreatorSettings() {

    const settings = {

        site_locked:
            document.getElementById("siteLocked").checked,

        maintenance:
            document.getElementById("maintenance").checked,

        ultimate_mode:
            document.getElementById("ultimateMode").checked,

        announcement:
            document.getElementById("announcement").value,

        version:
            document.getElementById("versionInput").value.trim()
    };

    try {

        await apiRequest("/admin/settings", settings);

        creatorMessage("Einstellungen gespeichert!", true);

        await loadCreatorDashboard();

    } catch (error) {

        creatorMessage(error.message);
    }
}


// =====================================
// CREATOR MELDUNGEN
// =====================================

function creatorMessage(text, success = false) {

    const element = document.getElementById("creatorMessage");

    element.textContent = text;

    element.style.color = success
        ? "#80eea7"
        : "#ff7777";
}


// =====================================
// START
// =====================================

document.addEventListener("DOMContentLoaded", () => {

    document.getElementById("chatInput")
        .addEventListener("keydown", event => {

            if (event.key === "Enter") {
                sendChat();
            }

        });

    checkLogin();
});
