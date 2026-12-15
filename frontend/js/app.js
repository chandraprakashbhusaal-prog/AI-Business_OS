
document.addEventListener("DOMContentLoaded", () => {

    "use strict";

    // ==========================================
    // 1. APPLICATION STATE
    // ==========================================

    let currentUser = null;
    let currentRole = null;
    let initialized = false;

    const getElement = id => document.getElementById(id);

    const setText = (id, value) => {
        const element = getElement(id);
        if (element) element.textContent = value ?? "";
    };

    const ROLE_LABELS = {
        super_admin: "Super Admin",
        tenant_admin: "CEO",
        employee: "Employee"
    };

    const DEFAULT_PAGES = {
        super_admin: "admin-overview",
        tenant_admin: "overview",
        employee: "overview"
    };


    // ==========================================
    // 2. ROLE PERMISSION DEFINITIONS
    // ==========================================

    const PAGE_PERMISSIONS = {

        // Super Admin only
        "admin-overview": ["super_admin"],
        "tenant-approvals": ["super_admin"],
        "tenant-management": ["super_admin"],
        "user-management": ["super_admin"],
        "platform-audit": ["super_admin"],
        "subscriptions": ["super_admin"],
        "platform-settings": ["super_admin"],
        "database": ["super_admin"],

        // CEO only
        "company-overview": ["tenant_admin"],
        "employee-management": ["tenant_admin"],
        "company-audit": ["tenant_admin"],
        "company-settings": ["tenant_admin"],

        // Shared business workspace
        "overview": ["tenant_admin", "employee"],
        "assistant": ["tenant_admin", "employee"],
        "studio": ["tenant_admin", "employee"],
        "calendar": ["tenant_admin", "employee"],
        "analytics": ["tenant_admin", "employee"],
        "growth": ["tenant_admin", "employee"],
        "security": ["tenant_admin", "employee"],
        "settings": ["tenant_admin", "employee"],

        // CEO-only account integration management
        "social": ["tenant_admin"]
    };


    // ==========================================
    // 3. AUTHENTICATION RESPONSE
    // ==========================================

    async function getJSON(url, options = {}) {

        const response = await fetch(url, {
            credentials: "same-origin",
            ...options
        });

        let data;

        try {
            data = await response.json();
        } catch {
            throw new Error("Invalid server response.");
        }

        if (!response.ok) {
            throw new Error(
                data.message || `Request failed (${response.status}).`
            );
        }

        return data;
    }


    // ==========================================
    // 4. ROLE VALIDATION
    // ==========================================

    function isSupportedRole(role) {

        return Object.prototype.hasOwnProperty.call(
            ROLE_LABELS,
            role
        );
    }


    function canAccessPage(page) {

        if (!currentRole || !PAGE_PERMISSIONS[page]) {
            return false;
        }

        return PAGE_PERMISSIONS[page].includes(currentRole);
    }


    function isCEO() {
        return currentRole === "tenant_admin";
    }


    function isEmployee() {
        return currentRole === "employee";
    }


    function isSuperAdmin() {
        return currentRole === "super_admin";
    }


    // ==========================================
    // 5. ELEMENT PERMISSIONS
    // ==========================================

    function getAllowedRoles(element) {

        if (!element) return [];

        const customRoles = (element.dataset.role || "")
            .split(",")
            .map(role => role.trim())
            .filter(Boolean);

        if (customRoles.length > 0) {
            return customRoles;
        }

        const pageElement = element.closest(".page-view");

        if (pageElement) {

            const page = pageElement.id.replace(/^page-/, "");

            return PAGE_PERMISSIONS[page] || [];
        }

        return [];
    }


    function applyElementPermissions() {

        document.querySelectorAll("[data-role]").forEach(element => {

            const roles = getAllowedRoles(element);
            const allowed = roles.includes(currentRole);

            element.hidden = !allowed;
            element.setAttribute(
                "aria-hidden",
                String(!allowed)
            );

            if (!allowed) {
                element.style.display = "none";
            } else {
                element.style.removeProperty("display");
            }
        });


        // Explicitly restrict CEO-only controls.
        document.querySelectorAll("[data-ceo-only]").forEach(element => {

            const allowed = isCEO();

            element.hidden = !allowed;
            element.style.display = allowed ? "" : "none";
        });


        // Explicitly restrict employee controls.
        document.querySelectorAll("[data-employee-only]").forEach(element => {

            const allowed = isEmployee();

            element.hidden = !allowed;
            element.style.display = allowed ? "" : "none";
        });


        // Explicitly restrict Super Admin controls.
        document.querySelectorAll("[data-super-admin-only]").forEach(element => {

            const allowed = isSuperAdmin();

            element.hidden = !allowed;
            element.style.display = allowed ? "" : "none";
        });
    }


    // ==========================================
    // 6. USER INTERFACE INFORMATION
    // ==========================================

    function updateUserInterface(user) {

        const name = user.full_name || "User";
        const email = user.email || "";

        const initials = name
            .trim()
            .split(/\s+/)
            .map(part => part.charAt(0))
            .join("")
            .substring(0, 2)
            .toUpperCase();

        setText("userName", name);
        setText("userEmail", email);
        setText("userAvatar", initials);

        setText("welcomeName", name);

        setText("settingsName", name);
        setText("settingsEmail", email);
        setText("settingsAvatar", initials);

        setText(
            "userRole",
            ROLE_LABELS[currentRole]
        );

        setText(
            "settingsRole",
            ROLE_LABELS[currentRole]
        );

        const workspaceNames = {
            super_admin: "Platform Administration",
            tenant_admin: "CEO Workspace",
            employee: "Employee Workspace"
        };

        setText(
            "workspaceLabel",
            workspaceNames[currentRole]
        );

        if (user.company_name) {
            setText("companyNameDisplay", user.company_name);
        }

        const companyElements = document.querySelectorAll(
            "[data-company-name]"
        );

        companyElements.forEach(element => {
            element.textContent = user.company_name || "";
        });

        // Fill profile inputs if present.
        const fullNameInput = getElement("settingsFullName");
        const emailInput = getElement("settingsEmailInput");

        if (fullNameInput) {
            fullNameInput.value = name;
        }

        if (emailInput) {
            emailInput.value = email;
        }
    }


    // ==========================================
    // 7. PAGE ACCESS
    // ==========================================

    function hideAllPages() {

        document.querySelectorAll(".page-view").forEach(page => {

            page.classList.remove("active");
            page.hidden = true;
        });

        document.querySelectorAll(".nav-link[data-page]").forEach(link => {

            link.classList.remove("active");
        });
    }


    function showPage(page) {

        if (!canAccessPage(page)) {

            console.warn(
                "Access denied:",
                currentRole,
                page
            );

            return false;
        }

        const pageElement = getElement(`page-${page}`);

        if (!pageElement) {

            console.warn(
                `Page element not found: page-${page}`
            );

            return false;
        }

        hideAllPages();

        pageElement.hidden = false;
        pageElement.classList.add("active");

        // Activate navigation item.
        document.querySelectorAll(".nav-link[data-page]").forEach(link => {

            if (link.dataset.page === page) {
                link.classList.add("active");
            }
        });

        // Update headings if they exist.
        const heading = pageElement.querySelector(
            "[data-page-title]"
        );

        const subtitle = pageElement.querySelector(
            "[data-page-subtitle]"
        );

        if (heading) {
            setText("pageTitle", heading.textContent);
        }

        if (subtitle) {
            setText("pageSubtitle", subtitle.textContent);
        }

        history.replaceState(null, "", `#${page}`);

        document.dispatchEvent(
            new CustomEvent("aibsm:pagechanged", {
                detail: {
                    page,
                    role: currentRole,
                    user: currentUser
                }
            })
        );

        return true;
    }


    // ==========================================
    // 8. NAVIGATION EVENTS
    // ==========================================

    document.addEventListener("click", event => {

        const link = event.target.closest("[data-page]");

        if (!link) return;

        event.preventDefault();

        if (!currentUser) return;

        const page = link.dataset.page;

        showPage(page);
    });


    // Browser back/forward navigation.
    window.addEventListener("hashchange", () => {

        if (!currentUser) return;

        const requestedPage = location.hash.substring(1);

        if (canAccessPage(requestedPage)) {
            showPage(requestedPage);
        } else {
            showPage(DEFAULT_PAGES[currentRole]);
        }
    });


    // ==========================================
    // 9. SIDEBAR ROLE VISIBILITY
    // ==========================================

    function updateNavigation() {

        document.querySelectorAll(".nav-section").forEach(section => {

            const roles = (section.dataset.role || "")
                .split(",")
                .map(role => role.trim())
                .filter(Boolean);

            if (roles.length === 0) {
                return;
            }

            const allowed = roles.includes(currentRole);

            section.hidden = !allowed;
            section.style.display = allowed ? "" : "none";
        });

        document.querySelectorAll(".nav-link[data-page]").forEach(link => {

            const page = link.dataset.page;

            const allowed = canAccessPage(page);

            link.hidden = !allowed;
            link.style.display = allowed ? "" : "none";
        });
    }


    // ==========================================
    // 10. SESSION INITIALIZATION
    // ==========================================

    async function initializeApplication() {

        if (initialized) return;

        try {

            const response = await getJSON("/api/auth/me");

            if (!response.success || !response.user) {
                throw new Error("Authentication required.");
            }

            currentUser = response.user;
            currentRole = currentUser.role;

            if (!isSupportedRole(currentRole)) {
                throw new Error("Unsupported account role.");
            }

            // Do not display dashboard before authentication.
            initialized = true;

            updateUserInterface(currentUser);

            updateNavigation();

            applyElementPermissions();

            const requestedPage = location.hash.substring(1);

            const initialPage =
                canAccessPage(requestedPage)
                    ? requestedPage
                    : DEFAULT_PAGES[currentRole];

            showPage(initialPage);

            // Allow dashboard.js to react after session loading.
            document.dispatchEvent(
                new CustomEvent("aibsm:authenticated", {
                    detail: {
                        user: currentUser,
                        role: currentRole
                    }
                })
            );

        } catch (error) {

            console.error(
                "Application initialization failed:",
                error
            );

            currentUser = null;
            currentRole = null;

            window.location.replace("/login.html");
        }
    }


    // ==========================================
    // 11. LOGOUT
    // ==========================================

    const logoutButton = getElement("logoutBtn");

    if (logoutButton) {

        logoutButton.addEventListener("click", async () => {

            const confirmed = confirm(
                "Are you sure you want to log out?"
            );

            if (!confirmed) return;

            logoutButton.disabled = true;

            try {

                const response = await getJSON(
                    "/api/auth/logout",
                    {
                        method: "POST"
                    }
                );

                if (!response.success) {
                    throw new Error(
                        response.message || "Logout failed."
                    );
                }

                currentUser = null;
                currentRole = null;

                window.location.replace("/login.html");

            } catch (error) {

                console.error("Logout error:", error);

                alert(
                    error.message ||
                    "Unable to contact the server."
                );

                logoutButton.disabled = false;
            }
        });
    }


    // ==========================================
    // 12. APPLICATION STARTUP
    // ==========================================

    initializeApplication();


    // ==========================================
    // 13. EXPOSE SAFE APPLICATION INTERFACE
    // ==========================================

    window.AIBSM = Object.freeze({

        getCurrentUser() {
            return currentUser;
        },

        getCurrentRole() {
            return currentRole;
        },

        isCEO,
        isEmployee,
        isSuperAdmin,

        canAccessPage,

        showPage(page) {
            return showPage(page);
        }

    });

});
