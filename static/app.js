document.addEventListener("DOMContentLoaded", () => {
    const themeButtons = document.querySelectorAll("[data-theme-toggle]");

    const showMessage = (message, category = "error") => {
        let list = document.querySelector(".flash-list");
        if (!list) {
            list = document.createElement("div");
            list.className = "flash-list";
            list.setAttribute("aria-live", "polite");
            document.querySelector("main").prepend(list);
        }

        const notice = document.createElement("div");
        notice.className = `flash flash-${category}`;
        notice.textContent = message;
        list.append(notice);
        window.setTimeout(() => {
            notice.classList.add("is-dismissing");
            window.setTimeout(() => notice.remove(), 200);
        }, 2000);
    };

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

    document.querySelectorAll("[data-export-format]").forEach((link) => {
        link.addEventListener("click", async (event) => {
            const api = window.pywebview && window.pywebview.api;
            if (!api) {
                return;
            }

            event.preventDefault();
            try {
                const response = await fetch(link.href, { credentials: "same-origin" });
                if (!response.ok) {
                    throw new Error(`Export request failed with status ${response.status}`);
                }

                const bytes = new Uint8Array(await response.arrayBuffer());
                let binary = "";
                const chunkSize = 0x8000;
                for (let offset = 0; offset < bytes.length; offset += chunkSize) {
                    binary += String.fromCharCode(
                        ...bytes.subarray(offset, offset + chunkSize)
                    );
                }
                const result = await api.save_export(
                    link.dataset.exportFormat,
                    btoa(binary)
                );
                if (result.status === "success") {
                    showMessage(`${result.filename} was exported.`, "success");
                } else if (result.status === "error") {
                    window.alert(result.message);
                }
            } catch (error) {
                console.error("Inventory export failed:", error);
                window.alert("Export failed. Please try again.");
            }
        });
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
