// =====================================
// SINAN LAB ULTRA JAVASCRIPT
// =====================================

let chatHistory = [];

const API = "/api";


// =====================================
// LOGIN FENSTER
// =====================================

function showLogin() {
    document.getElementById("loginModal")
        .classList.remove("hidden");
}

function closeLogin() {
    document.getElementById("loginModal")
        .classList.add("hidden");
}


// =====================================
// MELDUNGEN
// =====================================

function showMessage(text, success = false) {

    const message = document.getElementById("message");

    message.textContent = text;

    message.style.color = success
        ? "#80eea7"
        : "#ff7777";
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

    const username =
        document.getElementById("username").value.trim();

    const password =
        document.getElementById("password").value;

    try {

        await apiRequest("/register", {
            username,
            password
        });

        showMessage(
            "Konto erstellt! Du kannst dich jetzt anmelden.",
            true
        );

    } catch (error) {

        showMessage(error.message);
    }
}


// =====================================
// LOGIN
// =====================================

async function login() {

    const username =
        document.getElementById("username").value.trim();

    const password =
        document.getElementById("password").value;

    try {

        await apiRequest("/login", {
            username,
            password
        });

        document.getElementById("loginModal")
            .classList.add("hidden");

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
            credentials: "same-origin"
        });

        if (!response.ok) {
            return;
        }

        const data = await response.json();

        showDashboard(data.username);

    } catch (error) {

        console.error(error);
    }
}


// =====================================
// DASHBOARD
// =====================================

function showDashboard(username) {

    document.getElementById("home")
        .classList.add("hidden");

    document.getElementById("features")
        .classList.add("hidden");

    document.getElementById("download")
        .classList.add("hidden");

    document.getElementById("dashboard")
        .classList.remove("hidden");

    document.getElementById("welcomeText")
        .textContent = "Angemeldet als " + username;

    chatHistory = [];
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

    document.getElementById("dashboard")
        .classList.add("hidden");

    document.getElementById("home")
        .classList.remove("hidden");

    document.getElementById("features")
        .classList.remove("hidden");

    document.getElementById("download")
        .classList.remove("hidden");
}


// =====================================
// CHAT
// =====================================

async function sendChat() {

    const input = document.getElementById("chatInput");

    const text = input.value.trim();

    if (!text) {
        return;
    }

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
// ENTER TASTE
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