document.addEventListener("DOMContentLoaded", () => {
    const themeButtons = document.querySelectorAll("[data-theme-toggle]");

    const applyTheme = (theme) => {
        const isDark = theme === "dark";
        document.documentElement.dataset.theme = isDark ? "dark" : "light";
        themeButtons.forEach((button) => {
            button.setAttribute("aria-label", `Switch to ${isDark ? "light" : "dark"} mode`);
            button.setAttribute("aria-pressed", String(isDark));
            button.querySelector("[data-theme-label]").textContent =
                isDark ? "Light mode" : "Dark mode";
        });
    };

    const savedTheme = localStorage.getItem("comlab-theme");
    applyTheme(savedTheme === "dark" ? "dark" : "light");

    themeButtons.forEach((button) => {
        button.addEventListener("click", () => {
            const nextTheme =
                document.documentElement.dataset.theme === "dark" ? "light" : "dark";
            localStorage.setItem("comlab-theme", nextTheme);
            applyTheme(nextTheme);
        });
    });

    document.querySelectorAll(".flash").forEach((message) => {
        window.setTimeout(() => {
            message.classList.add("is-dismissing");
            window.setTimeout(() => message.remove(), 200);
        }, 2000);
    });

    const toggle = document.querySelector("[data-password-toggle]");
    const password = document.getElementById("password");

    if (toggle && password) {
        toggle.addEventListener("click", () => {
            const showPassword = password.type === "password";
            password.type = showPassword ? "text" : "password";
            toggle.setAttribute("aria-label", showPassword ? "Hide password" : "Show password");
            toggle.setAttribute("aria-pressed", String(showPassword));
            toggle.classList.toggle("is-visible", showPassword);
        });
    }
});
