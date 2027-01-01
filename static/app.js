document.addEventListener("DOMContentLoaded", () => {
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
