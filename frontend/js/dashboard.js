
document.addEventListener("DOMContentLoaded", () => {

    // ==========================================
    // 1. GLOBAL STATE AND HELPERS
    // ==========================================

    let currentUser = null;
    let currentRole = null;
    let currentGmailStatus = null;
    let gmailEmployeeRecipients = [];
    const maxGmailEmployeeRecipients = 500;

    const conversations = [];
    let currentChatId = null;
    let nextChatId = 1;

    const getElement = id => document.getElementById(id);

    const setText = (id, value) => {
        const element = getElement(id);
        if (element) element.textContent = value ?? "";
    };

    const setValue = (id, value) => {
        const element = getElement(id);
        if (element) element.value = value ?? "";
    };

    const addListener = (id, event, callback) => {
        const element = getElement(id);
        if (element) element.addEventListener(event, callback);
    };

    const setMobileNavigationOpen = isOpen => {
        document.body.classList.toggle("sidebar-open", isOpen);

        const button = getElement("mobileMenuBtn");
        if (button) {
            button.setAttribute("aria-expanded", String(isOpen));
            button.setAttribute(
                "aria-label",
                isOpen ? "Close navigation" : "Open navigation"
            );
        }
    };

    addListener("mobileMenuBtn", "click", () => {
        setMobileNavigationOpen(
            !document.body.classList.contains("sidebar-open")
        );
    });
    addListener("sidebarToggle", "click", () => {
        const hidden = document.body.classList.toggle("sidebar-hidden");
        const button = getElement("sidebarToggle");
        button?.setAttribute("aria-expanded", String(!hidden));
        button?.setAttribute("aria-label", hidden ? "Open sidebar" : "Hide sidebar");
        try {
            localStorage.setItem("aibsm-sidebar-hidden", hidden ? "1" : "0");
        } catch {}
    });
    if (window.matchMedia("(min-width: 761px)").matches) {
        try {
            if (localStorage.getItem("aibsm-sidebar-hidden") === "1") {
                document.body.classList.add("sidebar-hidden");
                getElement("sidebarToggle")?.setAttribute("aria-expanded", "false");
            }
        } catch {}
    }

    document.querySelectorAll(".nav-group-toggle").forEach(button => {
        const key = `aibsm-nav-group-${button.textContent.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
        let expanded = true;
        try {
            expanded = localStorage.getItem(key) !== "0";
        } catch {}
        button.setAttribute("aria-expanded", String(expanded));

        const applyExpandedState = isExpanded => {
            button.setAttribute("aria-expanded", String(isExpanded));
            let sibling = button.nextElementSibling;
            while (sibling && !sibling.classList.contains("nav-group-toggle")) {
                if (sibling.classList.contains("nav-link")) {
                    sibling.classList.toggle("nav-group-hidden", !isExpanded);
                }
                sibling = sibling.nextElementSibling;
            }
        };

        applyExpandedState(expanded);
        button.addEventListener("click", () => {
            const isExpanded = button.getAttribute("aria-expanded") !== "true";
            applyExpandedState(isExpanded);
            try {
                localStorage.setItem(key, isExpanded ? "1" : "0");
            } catch {}
        });
    });

    async function getJSON(url, options = {}) {
        const response = await fetch(url, {
            credentials: "same-origin",
            ...options
        });

        let data = {};

        try {
            data = await response.json();
        } catch {
            throw new Error(response.status === 405
                ? "This server process does not have the latest API routes loaded. Restart the Flask app, then refresh this page."
                : `The server returned an unexpected response (HTTP ${response.status}).`);
        }

        if (!response.ok) {
            throw new Error(
                data.message || `Request failed (${response.status}).`
            );
        }

        return data;
    }

    let uiDialogResolve = null;

    function showToast(message, type = "success", duration = 4200) {
        const container = getElement("toastContainer");
        if (!container) return;
        const toast = document.createElement("div");
        toast.className = `toast toast-${type}`;
        const icon = document.createElement("span");
        icon.className = "toast-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.textContent = type === "error" ? "!" : type === "warning" ? "!" : "✓";
        const text = document.createElement("p");
        text.textContent = message;
        toast.append(icon, text);
        container.appendChild(toast);
        window.setTimeout(() => {
            toast.classList.add("toast-out");
            window.setTimeout(() => toast.remove(), 240);
        }, duration);
    }

    function showUiDialog({
        title = "Confirm",
        message = "",
        confirmText = "Confirm",
        cancelText = "Cancel",
        tone = "primary",
        showInput = false,
        inputPlaceholder = "",
        inputValue = "",
    } = {}) {
        return new Promise(resolve => {
            const dialog = getElement("uiDialog");
            if (!dialog) {
                resolve(false);
                return;
            }
            const finish = value => {
                dialog.hidden = true;
                getElement("uiDialogInput").hidden = true;
                uiDialogResolve = null;
                resolve(value);
            };
            uiDialogResolve = finish;
            getElement("uiDialogTitle").textContent = title;
            getElement("uiDialogMessage").textContent = message;
            const input = getElement("uiDialogInput");
            input.hidden = !showInput;
            input.value = inputValue;
            input.placeholder = inputPlaceholder;
            const confirm = getElement("uiDialogConfirm");
            const cancel = getElement("uiDialogCancel");
            confirm.textContent = confirmText;
            confirm.className = tone === "danger" ? "danger-btn" : "primary-btn";
            cancel.textContent = cancelText;
            confirm.onclick = () => finish(true);
            cancel.onclick = () => finish(false);
            dialog.hidden = false;
            if (showInput) input.focus();
            else getElement("uiDialogCancel").focus();
        });
    }

    function confirmDialog(options = {}) {
        return showUiDialog({
            title: options.title || "Confirm",
            message: options.message || "",
            confirmText: options.confirmText || "Confirm",
            cancelText: options.cancelText || "Cancel",
            tone: options.tone || "primary",
        });
    }

    function promptDialog(options = {}) {
        return showUiDialog({
            title: options.title || "Enter a value",
            message: options.message || "",
            confirmText: options.confirmText || "Save",
            cancelText: options.cancelText || "Cancel",
            showInput: true,
            inputPlaceholder: options.placeholder || "",
            inputValue: options.value || "",
        }).then(value => value ? getElement("uiDialogInput").value : null);
    }

    document.addEventListener("keydown", event => {
        const dialog = getElement("uiDialog");
        if (!dialog || dialog.hidden) return;
        if (event.key === "Escape") {
            event.preventDefault();
            uiDialogResolve?.(false);
        }
        if (event.key === "Enter" && !getElement("uiDialogInput").hidden) {
            event.preventDefault();
            uiDialogResolve?.(true);
        }
    });

    function formatDate(value) {
        if (!value) return "—";

        const date = new Date(value);

        if (Number.isNaN(date.getTime())) {
            return String(value);
        }

        return date.toLocaleString();
    }

    function addTableCell(row, value) {
        const cell = document.createElement("td");
        cell.textContent = value ?? "—";
        row.appendChild(cell);
        return cell;
    }

    function showTableMessage(table, columnCount, message) {
        if (!table) return;

        table.replaceChildren();

        const row = document.createElement("tr");
        const cell = document.createElement("td");

        cell.colSpan = columnCount;
        cell.textContent = message;

        row.appendChild(cell);
        table.appendChild(row);
    }


    // ==========================================
    // 2. PAGE DEFINITIONS
    // ==========================================

    const pageNames = {

        // Super Admin
        "admin-overview": [
            "Platform Overview",
            "Manage the entire AI Business OS platform"
        ],
        "tenant-approvals": [
            "Tenant Approvals",
            "Review company registration requests"
        ],
        "tenant-management": [
            "Tenant Management",
            "Manage registered company workspaces"
        ],
        "user-management": [
            "User & Roles",
            "Manage platform users and account permissions"
        ],
        "platform-audit": [
            "Platform Audit Logs",
            "Monitor platform-wide administrative activity"
        ],
        "subscriptions": [
            "Subscriptions",
            "Manage tenant subscriptions and plans"
        ],
        "platform-settings": [
            "Platform Settings",
            "Configure global platform settings"
        ],

        // Tenant Admin
        "company-overview": [
            "Company Overview",
            "Manage your company's workspace"
        ],
        "employee-management": [
            "Employee Management",
            "Manage your company employees"
        ],
        "company-audit": [
            "Employee Activity",
            "Review activity within your company"
        ],
        "company-settings": [
            "Company Settings",
            "Manage company workspace preferences"
        ],
        "inbox": ["Unified Inbox", "Review and respond to assigned customer messages"],
        "campaigns": ["Campaigns", "Organize business marketing campaigns"],
        "tasks": ["My Tasks", "Review work assigned to your account"],
        "team-tasks": ["Team Tasks", "Assign and track employee work"],

        // Shared workspace
        overview: [
            "Overview",
            "Your social media command center"
        ],
        assistant: [
            "AI Assistant",
            "Your business conversation workspace"
        ],
        studio: [
            "Content Studio",
            "Create and prepare business content"
        ],
        "media-editor": [
            "Media Studio",
            "Edit and export images and videos in one workspace"
        ],
        "office-chat": [
            "Office Chat",
            "Internal tenant-only employee communication"
        ],
        leave: [
            "Leave Requests",
            "Create and review employee leave requests"
        ],
        calendar: [
            "Content Calendar",
            "Plan your publishing schedule"
        ],
        social: [
            "Social Accounts",
            "Manage your connected platforms"
        ],
        integrations: [
            "Connected Apps",
            "Review the status of configured external integrations"
        ],
        gmail: [
            "Gmail Integration",
            "Gmail requires OAuth configuration before it can connect"
        ],
        analytics: [
            "Analytics",
            "Understand your business performance"
        ],
        accounting: [
            "Accounting",
            "Track income, expenses, balances, and business profit"
        ],
        growth: [
            "AI Growth Advisor",
            "Plan your next business move"
        ],
        security: [
            "Security Center",
            "Monitor your workspace security"
        ],
        settings: [
            "My Account",
            "Manage your account information"
        ],
        database: [
            "Platform Database",
            "Database administration overview"
        ]
    };


    // ==========================================
    // 3. ROLE-BASED ACCESS CONTROL
    // ==========================================

    function userCanAccess(element) {

        if (!element || !currentRole) {
            return false;
        }

        const requiredRoles = (element.dataset.role || "")
            .split(",")
            .map(role => role.trim())
            .filter(Boolean);

        // Elements without data-role are unrestricted
        // by this frontend role check.
        if (requiredRoles.length === 0) {
            const feature = element.dataset.feature;
            return !feature || Boolean(currentUser?.permissions?.[feature]);
        }
        if (!requiredRoles.includes(currentRole)) return false;
        const feature = element.dataset.feature;
        return !feature || Boolean(currentUser?.permissions?.[feature]);
    }


    function applyRoleVisibility() {

        document.querySelectorAll("[data-role]").forEach(element => {

            const allowed = userCanAccess(element);

            element.hidden = !allowed;
            element.style.display = allowed ? "" : "none";
        });

        const roleLabels = {
            super_admin: "Super Admin",
            tenant_admin: "CEO",
            employee: "Employee"
        };

        const roleLabel = roleLabels[currentRole] || "User";

        setText("userRole", roleLabel);
        setText("settingsRole", roleLabel);

        if (currentRole === "super_admin") {
            setText("workspaceLabel", "Platform Administration");
        } else if (currentRole === "tenant_admin") {
            setText("workspaceLabel", "Company Workspace");
        } else {
            setText("workspaceLabel", "My Workspace");
        }
    }


    function getDefaultPage() {

        if (currentRole === "super_admin") {
            return "admin-overview";
        }

        if (currentRole === "tenant_admin") {
            return "overview";
        }

        return "overview";
    }


    function showPage(page) {

        const selectedPage = getElement(`page-${page}`);

        if (!selectedPage || !pageNames[page]) {
            console.warn("Unknown dashboard page:", page);
            return false;
        }

        if (!userCanAccess(selectedPage)) {
            console.warn(
                `Access denied: ${currentRole} cannot access ${page}`
            );
            return false;
        }

        // Hide every other page.
        document.querySelectorAll(".page-view").forEach(section => {

            const active = section === selectedPage;

            section.classList.toggle("active", active);
            section.hidden = !active;
        });
        window.scrollTo({ top: 0, behavior: "auto" });

        // Update sidebar navigation.
        document.querySelectorAll(".nav-link[data-page]").forEach(link => {

            const active =
                link.dataset.page === page &&
                userCanAccess(link);

            link.classList.toggle("active", active);
        });

        // Update page heading.
        setText("pageTitle", pageNames[page][0]);
        setText("pageSubtitle", pageNames[page][1]);

        // Update browser URL without reloading.
        history.replaceState(null, "", `#${page}`);

        // Load page data when required.
        if (currentRole === "super_admin") {

            if (page === "admin-overview") {
                loadAdminOverview();
                loadAuditLogs(true, "adminRecentActivity");
            }

            if (page === "tenant-approvals") {
                loadTenantApprovals();
            }

            if (page === "tenant-management") {
                loadTenantManagement();
            }

            if (page === "user-management") {
                loadPlatformUsers();
            }
        }

        if (page === "calendar") {
            loadCalendarPosts();
        }
        if (page === "media-editor") {
            getElement("mediaStudioLanding").hidden = false;
            getElement("mediaEditorWorkspace").hidden = true;
            getElement("mediaEditorSharePanel").hidden = true;
            loadMediaEditorProjects();
        }
        if (page === "studio") {
            loadMediaEditorProjects();
        }
        if (page === "gmail") {
            loadGmailStatus();
            if (currentRole === "tenant_admin") loadGmailEmployeeRecipients();
            if (currentRole === "tenant_admin") loadGmailInbox();
            loadGmailHistory();
        }

        if (page === "overview") {
            loadDashboardSummary();
        }

        if (page === "employee-management") {
            loadEmployees();
        }
        if (page === "security") {
            loadSecurityEvents();
        }
        if (page === "company-settings") {
            loadCompanySettings();
        }
        if (page === "company-audit" || page === "platform-audit") {
            loadAuditLogs(page === "platform-audit");
        }
        if (page === "subscriptions") loadSubscriptions();
        if (page === "platform-settings") loadPlatformSettings();
        if (page === "database") loadDatabaseHealth();
        if (page === "campaigns") loadCampaigns();
        if (page === "analytics") loadAnalytics();
        if (page === "accounting") loadAccounting();
        if (page === "office-chat") loadOfficeChat();
        if (page === "leave") loadLeaveRequests();
        if (page === "tasks" || page === "team-tasks") loadTasks();
        if (page === "team-tasks") loadTaskAssignees();

        return true;
    }


    // Handle all dashboard navigation clicks.
    document.addEventListener("click", event => {

        const pageLink = event.target.closest("[data-page]");

        if (!pageLink) {
            if (
                document.body.classList.contains("sidebar-open") &&
                !event.target.closest("#appSidebar") &&
                !event.target.closest("#mobileMenuBtn")
            ) {
                setMobileNavigationOpen(false);
            }
            return;
        }

        event.preventDefault();

        if (!currentRole) return;

        if (showPage(pageLink.dataset.page)) {
            setMobileNavigationOpen(false);
            if (pageLink.dataset.mediaMode) {
                window.setTimeout(() => {
                    if (typeof setEditorMode === "function") {
                        setEditorMode(pageLink.dataset.mediaMode);
                        getElement("contentMediaEditor")?.scrollIntoView({ block: "start" });
                    }
                }, 0);
            }
        }
    });


    // ==========================================
    // 4. AUTHENTICATED USER
    // ==========================================

    async function loadUser() {

        try {

            const data = await getJSON("/api/auth/me");

            if (!data.success || !data.user) {
                throw new Error("User information is unavailable.");
            }

            currentUser = data.user;
            currentRole = data.user.role;

            const supportedRoles = [
                "super_admin",
                "tenant_admin",
                "employee"
            ];

            if (!supportedRoles.includes(currentRole)) {
                throw new Error("Invalid or unsupported account role.");
            }

            const name = data.user.full_name || "User";
            const email = data.user.email || "";

            setText("userName", name);
            setText("userEmail", email);
            setText("welcomeName", name);

            const initials = name
                .trim()
                .split(/\s+/)
                .map(part => part[0])
                .join("")
                .substring(0, 2)
                .toUpperCase();

            setText("userAvatar", initials);
            setText("settingsAvatar", initials);

            setText("settingsName", name);
            setText("settingsEmail", email);

            setValue("settingsFullName", name);
            setValue("settingsEmailInput", email);

            // Apply the authenticated user's company name
            // when the backend provides it.
            if (data.user.company_name) {
                setText("workspaceLabel", data.user.company_name);
            }

            // Apply role restrictions before showing a page.
            applyRoleVisibility();

            const requestedPage = window.location.hash.substring(1);

            const requestedElement = getElement(
                `page-${requestedPage}`
            );

            const firstPage =
                requestedElement &&
                pageNames[requestedPage] &&
                userCanAccess(requestedElement)
                    ? requestedPage
                    : getDefaultPage();

            showPage(firstPage);

            if (currentRole === "tenant_admin") loadProviderConnections();

            if (currentRole === "super_admin") {
                loadPendingApprovalCount();
            }

            return true;

        } catch (error) {

            console.error("Unable to load authenticated user:", error);

            currentUser = null;
            currentRole = null;

            showToast(
                "Your session is not authenticated or your account role is unavailable. Please log in again.",
                "error"
            );

            window.location.replace("/login.html");

            return false;
        }
    }


    // ==========================================
    // 5. SUPER ADMIN: PLATFORM OVERVIEW
    // ==========================================

    async function loadAdminOverview() {

        if (currentRole !== "super_admin") return;

        const statIds = [
            "adminTotalTenants",
            "adminPendingTenants",
            "adminActiveTenants",
            "adminTotalUsers"
        ];

        statIds.forEach(id => setText(id, "Loading..."));

        try {

            const data = await getJSON("/api/admin/dashboard");

            if (!data.success || !data.stats) {
                throw new Error("Invalid platform dashboard response.");
            }

            setText(
                "adminTotalTenants",
                data.stats.total_tenants ?? 0
            );

            setText(
                "adminPendingTenants",
                data.stats.pending_tenants ?? 0
            );

            setText(
                "adminActiveTenants",
                data.stats.active_tenants ?? 0
            );

            setText(
                "adminTotalUsers",
                data.stats.total_users ?? 0
            );

        } catch (error) {

            console.warn("Platform overview:", error);

            statIds.forEach(id => setText(id, "—"));
        }
    }


    // ==========================================
    // 6. SUPER ADMIN: TENANT APPROVALS
    // ==========================================

    async function loadPendingApprovalCount() {

        if (currentRole !== "super_admin") return;

        try {

            const data = await getJSON(
                "/api/admin/approval-requests"
            );

            if (!data.success || !Array.isArray(data.requests)) {
                return;
            }

            const pending = data.requests.filter(
                request => request.status === "pending"
            ).length;

            const countElement = getElement("pendingTenantCount");

            if (countElement) {
                countElement.textContent = pending;
                countElement.hidden = pending === 0;
            }

        } catch (error) {

            console.warn("Approval count:", error);
        }
    }


    async function loadTenantApprovals() {

        if (currentRole !== "super_admin") return;

        const table = getElement("tenantApprovalsTable");

        if (!table) return;

        showTableMessage(
            table,
            7,
            "Loading tenant approval requests..."
        );

        setText("tenantApprovalMessage", "");

        try {

            const data = await getJSON(
                "/api/admin/approval-requests"
            );

            if (!data.success || !Array.isArray(data.requests)) {
                throw new Error("Invalid approval response.");
            }

            const requests = data.requests;

            const pending = requests.filter(
                item => item.status === "pending"
            ).length;

            const approved = requests.filter(
                item => item.status === "approved"
            ).length;

            const rejected = requests.filter(
                item => item.status === "rejected"
            ).length;

            setText("approvalPendingCount", pending);
            setText("approvalApprovedCount", approved);
            setText("approvalRejectedCount", rejected);
            setText("adminPendingTenants", pending);

            const countElement = getElement("pendingTenantCount");

            if (countElement) {
                countElement.textContent = pending;
                countElement.hidden = pending === 0;
            }

            table.replaceChildren();

            if (requests.length === 0) {

                showTableMessage(
                    table,
                    7,
                    "No tenant approval requests found."
                );

                setText(
                    "tenantApprovalMessage",
                    "There are currently no registration requests."
                );

                return;
            }

            requests.forEach(request => {

                const row = document.createElement("tr");

                addTableCell(
                    row,
                    request.company_name ||
                    request.requested_company_name ||
                    "Unknown"
                );

                addTableCell(
                    row,
                    request.full_name ||
                    request.requested_by ||
                    "Unknown"
                );

                addTableCell(row, request.email || "—");
                addTableCell(row, request.request_type || "—");
                addTableCell(row, formatDate(request.created_at));
                addTableCell(row, request.status || "unknown");

                const actionsCell = document.createElement("td");

                if (request.status === "pending") {

                    const approveButton =
                        document.createElement("button");

                    approveButton.type = "button";
                    approveButton.className = "primary-btn";
                    approveButton.textContent = "Approve";

                    approveButton.addEventListener("click", () => {
                        updateTenantApproval(request.id, "approve");
                    });

                    const rejectButton =
                        document.createElement("button");

                    rejectButton.type = "button";
                    rejectButton.className = "secondary-btn";
                    rejectButton.textContent = "Reject";

                    rejectButton.addEventListener("click", () => {
                        updateTenantApproval(request.id, "reject");
                    });

                    actionsCell.append(
                        approveButton,
                        rejectButton
                    );

                } else {

                    actionsCell.textContent = "No actions available";
                }

                row.appendChild(actionsCell);
                table.appendChild(row);
            });

            setText(
                "tenantApprovalMessage",
                `${requests.length} approval request(s) loaded.`
            );

        } catch (error) {

            console.error("Tenant approval error:", error);

            showTableMessage(
                table,
                7,
                "Unable to load approval requests. Check the backend API."
            );

            setText("approvalPendingCount", "—");
            setText("approvalApprovedCount", "—");
            setText("approvalRejectedCount", "—");

            setText("tenantApprovalMessage", error.message);
        }
    }


    async function updateTenantApproval(requestId, action) {

        if (currentRole !== "super_admin") {
            showToast("Only Super Admin can approve tenant requests.", "error");
            return;
        }

        if (!requestId || !["approve", "reject"].includes(action)) {
            showToast("Invalid tenant approval request.", "error");
            return;
        }

        const confirmed = await confirmDialog({
            title: action === "approve" ? "Approve tenant?" : "Reject tenant?",
            message: `Are you sure you want to ${action} this tenant request?`,
            confirmText: action === "approve" ? "Approve tenant" : "Reject tenant",
            tone: action === "approve" ? "primary" : "danger",
        });

        if (!confirmed) return;

        try {

            const data = await getJSON(
                `/api/admin/approval-requests/${encodeURIComponent(requestId)}/${action}`,
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({})
                }
            );

            if (!data.success) {
                throw new Error(
                    data.message || "Unable to update tenant approval."
                );
            }

            setText(
                "tenantApprovalMessage",
                `Tenant request ${action}d successfully.`
            );

            // Refresh only after the backend confirms success.
            await loadTenantApprovals();
            await loadAdminOverview();
            await loadPendingApprovalCount();

        } catch (error) {

            console.error("Tenant approval update:", error);

            setText("tenantApprovalMessage", error.message);
        }
    }


    addListener(
        "refreshTenantApprovals",
        "click",
        loadTenantApprovals
    );


    // ==========================================
    // 7. SUPER ADMIN: TENANT MANAGEMENT
    // ==========================================

    async function loadTenantManagement() {

        if (currentRole !== "super_admin") return;

        const table = getElement("tenantManagementTable");

        if (!table) return;

        showTableMessage(table, 5, "Loading tenant records...");
        setText("tenantManagementMessage", "");

        try {

            const data = await getJSON("/api/admin/tenants");

            if (!data.success || !Array.isArray(data.tenants)) {
                throw new Error("Invalid tenant response.");
            }

            table.replaceChildren();

            if (data.tenants.length === 0) {

                showTableMessage(table, 5, "No tenants found.");
                return;
            }

            data.tenants.forEach(tenant => {

                const row = document.createElement("tr");

                addTableCell(row, tenant.company_name || "Unknown");
                addTableCell(row, tenant.id ?? "—");
                addTableCell(row, tenant.status || "unknown");
                addTableCell(row, formatDate(tenant.created_at));

                const actionCell = document.createElement("td");
                const action = document.createElement("button");
                action.type = "button";
                action.className = "secondary-btn";
                action.textContent = tenant.status === "active" ? "Suspend" : "Activate";
                action.addEventListener("click", async () => {
                    action.disabled = true;
                    try {
                        await getJSON(`/api/admin/tenants/${tenant.id}`, {
                            method: "PATCH",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ status: tenant.status === "active" ? "suspended" : "active" })
                        });
                        await loadTenantManagement();
                        await loadAdminOverview();
                    } catch (error) {
                        setText("tenantManagementMessage", error.message);
                        action.disabled = false;
                    }
                });
                actionCell.appendChild(action);

                row.appendChild(actionCell);
                table.appendChild(row);
            });

        } catch (error) {

            console.warn("Tenant management:", error);

            showTableMessage(
                table,
                5,
                "Unable to load tenants. Check the backend API."
            );

            setText("tenantManagementMessage", error.message);
        }
    }


    addListener(
        "refreshTenants",
        "click",
        loadTenantManagement
    );


    // ==========================================
    // 8. SUPER ADMIN: PLATFORM USERS
    // ==========================================

    async function loadPlatformUsers() {

        if (currentRole !== "super_admin") return;

        const table = getElement("platformUsersTable");

        if (!table) return;

        showTableMessage(table, 6, "Loading platform users...");
        setText("platformUsersMessage", "");

        try {

            const data = await getJSON("/api/admin/users");

            if (!data.success || !Array.isArray(data.users)) {
                throw new Error("Invalid platform user response.");
            }

            table.replaceChildren();

            if (data.users.length === 0) {

                showTableMessage(table, 6, "No platform users found.");
                return;
            }

            data.users.forEach(user => {

                const row = document.createElement("tr");

                addTableCell(row, user.full_name || "Unknown");
                addTableCell(row, user.email || "—");
                addTableCell(row, user.company_name || "Platform");
                addTableCell(row, user.role || "—");
                addTableCell(row, user.account_status || "—");

                const actionCell = document.createElement("td");
                if (user.role === "super_admin") {
                    actionCell.textContent = "Protected platform account";
                } else {
                    const action = document.createElement("button");
                    action.type = "button";
                    action.className = "secondary-btn";
                    action.textContent = user.account_status === "active" ? "Suspend" : "Activate";
                    action.addEventListener("click", async () => {
                        action.disabled = true;
                        try {
                            await getJSON(`/api/admin/users/${user.id}`, {
                                method: "PATCH",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ account_status: user.account_status === "active" ? "suspended" : "active" })
                            });
                            await loadPlatformUsers();
                        } catch (error) {
                            setText("platformUsersMessage", error.message);
                            action.disabled = false;
                        }
                    });
                    actionCell.appendChild(action);
                }

                row.appendChild(actionCell);
                table.appendChild(row);
            });

        } catch (error) {

            console.warn("Platform users:", error);

            showTableMessage(
                table,
                6,
                "Unable to load platform users. Check the backend API."
            );

            setText("platformUsersMessage", error.message);
        }
    }


    addListener(
        "refreshPlatformUsers",
        "click",
        loadPlatformUsers
    );

    async function loadDashboardSummary() {
        try {
            const data = await getJSON("/api/dashboard/summary");
            const summary = data.summary || {};

            setText("companyPublishedPosts", summary.published ?? 0);
            setText("companyConnectedAccounts", summary.social_accounts ?? 0);
            setText("employeeDraftCount", summary.drafts ?? 0);
            setText("employeeApprovedCount", summary.pending_approval ?? 0);
            setText("employeeTaskCount", summary.scheduled ?? 0);
            setText("companyEmployeeCount", summary.employees ?? 0);
        } catch (error) {
            console.error("Unable to load dashboard summary:", error);
        }
    }

    async function loadEmployees() {
        const table = getElement("companyEmployeesTable");
        if (!table) return;
        showTableMessage(table, 7, "Loading employees…");
        try {
            const data = await getJSON("/api/employees");
            const allEmployees = data.employees || [];
            const query = (getElement("employeeSearch")?.value || "").trim().toLowerCase();
            const positionFilter = getElement("employeePositionFilter")?.value || "";
            const employees = allEmployees.filter(employee =>
                (!query || `${employee.full_name} ${employee.email}`.toLowerCase().includes(query)) &&
                (!positionFilter || employee.position === positionFilter)
            );
            const summary = data.summary || {};
            setText("employeeTotalCount", summary.total ?? 0);
            setText("employeeActiveCount", summary.active ?? 0);
            setText("employeePendingCount", summary.inactive ?? 0);
            table.replaceChildren();
            if (!employees.length) {
                showTableMessage(table, 7, allEmployees.length ? "No employees match these filters." : "No employees yet. Add your first employee record.");
                return;
            }
            employees.forEach(employee => {
                const row = document.createElement("tr");
                addTableCell(row, employee.full_name);
                addTableCell(row, employee.email);
                addTableCell(row, employee.department);
                addTableCell(row, employee.position);
                addTableCell(row, employee.status);
                const emailAccessCell = document.createElement("td");
                const emailAccess = document.createElement("button");
                emailAccess.type = "button";
                emailAccess.className = "secondary-btn";
                emailAccess.textContent = employee.user_id
                    ? (employee.gmail_can_send ? "Allowed" : "Not allowed")
                    : "Needs login";
                emailAccess.disabled = !employee.user_id || employee.status !== "active";
                emailAccess.title = employee.user_id ? "Toggle permission to create and send email using company Gmail" : "Link an active employee login first";
                emailAccess.addEventListener("click", async () => {
                    emailAccess.disabled = true;
                    try {
                        await getJSON(`/api/employees/${employee.id}/permissions/email`, {
                            method: "PATCH", headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ can_send: !employee.gmail_can_send })
                        });
                        await loadEmployees();
                    } catch (error) {
                        setText("employeeManagementMessage", error.message);
                        emailAccess.disabled = false;
                    }
                });
                emailAccessCell.appendChild(emailAccess);
                row.appendChild(emailAccessCell);

                const accessCell = document.createElement("td");
                const accessBadges = document.createElement("div");
                accessBadges.className = "access-badges";
                const addAccessBadge = (text, tone) => {
                    const badge = document.createElement("span");
                    badge.className = `access-badge ${tone}`;
                    badge.textContent = text;
                    accessBadges.appendChild(badge);
                };
                addAccessBadge(
                    employee.can_publish ? "Publish allowed" : "No publish",
                    employee.can_publish ? "access-green" : "access-red"
                );
                if (employee.require_approval) addAccessBadge("Approval required", "access-amber");
                if (!employee.can_create_content) addAccessBadge("No create", "access-red");
                const editAccess = document.createElement("button");
                editAccess.type = "button";
                editAccess.className = "secondary-btn small-btn";
                editAccess.textContent = "Edit access";
                editAccess.disabled = employee.status !== "active";
                editAccess.title = employee.status !== "active"
                    ? "Activate the employee before editing permissions."
                    : "Edit content creation, publishing, approval, and platform permissions.";
                editAccess.addEventListener("click", () => openEmployeePermissions(employee));
                accessCell.append(accessBadges, editAccess);
                row.appendChild(accessCell);

                const actions = document.createElement("td");
                const edit = document.createElement("button");
                edit.type = "button";
                edit.className = "secondary-btn";
                edit.textContent = "Edit";
                edit.addEventListener("click", () => {
                    const values = {
                        employeeFullName: employee.full_name,
                        employeeEmail: employee.email,
                        employeePhone: employee.phone || "",
                        employeePosition: employee.position,
                        employeeDepartment: employee.department,
                        employeeType: employee.employment_type,
                        employeeJoiningDate: employee.joining_date || "",
                        employeeCode: employee.employee_code || ""
                    };
                    Object.entries(values).forEach(([id, value]) => setValue(id, value));
                    employeeForm.dataset.employeeId = employee.id;
                    setEmployeeLoginFields(true);
                    setText("employeeDialogTitle", "Edit employee record");
                    setEmployeeDialog(true);
                });
                actions.appendChild(edit);
                const toggle = document.createElement("button");
                toggle.type = "button";
                toggle.className = "secondary-btn";
                toggle.textContent = employee.status === "active" ? "Deactivate" : "Reactivate";
                toggle.addEventListener("click", async () => {
                    toggle.disabled = true;
                    try {
                        await getJSON(`/api/employees/${employee.id}`, {
                            method: "PATCH",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ status: employee.status === "active" ? "inactive" : "active" })
                        });
                        await loadEmployees();
                    } catch (error) {
                        setText("employeeManagementMessage", error.message);
                        toggle.disabled = false;
                    }
                });
                actions.appendChild(toggle);
                row.appendChild(actions);
                table.appendChild(row);
            });
            setText("employeeManagementMessage", "");
        } catch (error) {
            showTableMessage(table, 7, "Could not load employee records.");
            setText("employeeManagementMessage", error.message);
        }
    }

    async function loadSecurityEvents() {
        const feed = getElement("securityAlerts");
        try {
            const data = await getJSON("/api/security/events");
            const summary = data.summary || {};
            setText("securityAccountStatus", Number(summary.alerts) ? "Review" : "Active");
            setText("securityAlertCount", summary.alerts ?? 0);
            setText("securityLoginCount", summary.logins ?? 0);
            setText("securityConnectedApps", summary.connected_apps ?? 0);
            setText("securityMonitoring", "Security events are recorded for this workspace. Activity shown covers the last 30 days.");
            if (!feed) return;
            feed.replaceChildren();
            const events = data.events || [];
            if (!events.length) {
                feed.textContent = "No security events recorded in the last 30 days.";
                return;
            }
            events.forEach(item => {
                const entry = document.createElement("article");
                entry.className = "security-event";
                const title = document.createElement("strong");
                title.textContent = `${item.severity.toUpperCase()} · ${item.event_type.replaceAll("_", " ")}`;
                const description = document.createElement("p");
                description.textContent = item.description;
                const time = document.createElement("small");
                time.textContent = formatDate(item.created_at);
                entry.append(title, description, time);
                feed.appendChild(entry);
            });
        } catch (error) {
            setText("securityAccountStatus", "Unavailable");
            if (feed) feed.textContent = error.message;
        }
    }

    async function loadCompanySettings() {
        try {
            const data = await getJSON("/api/company/settings");
            const settings = data.settings || {};
            setValue("companyNameInput", settings.company_name);
            setValue("companyDescriptionInput", settings.description);
            setValue("companyWebsiteInput", settings.website);
            setText("companySettings", "Company profile values are stored in this tenant's PostgreSQL workspace.");
        } catch (error) {
            setText("companySettingsMessage", error.message);
        }
    }

    addListener("companySettingsForm", "submit", async event => {
        event.preventDefault();
        const button = event.currentTarget.querySelector('[type="submit"]');
        button.disabled = true;
        try {
            const result = await getJSON("/api/company/settings", {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    company_name: getElement("companyNameInput").value.trim(),
                    description: getElement("companyDescriptionInput").value.trim(),
                    website: getElement("companyWebsiteInput").value.trim()
                })
            });
            setText("companySettingsMessage", result.message);
            document.querySelectorAll("[data-company-name]").forEach(node => node.textContent = getElement("companyNameInput").value.trim());
        } catch (error) {
            setText("companySettingsMessage", error.message);
        } finally {
            button.disabled = false;
        }
    });
    addListener("useGeneratedImageInPoster", "click", () => {
        if (!generatedPosterMediaId) return;
        posterBackgroundMediaId = generatedPosterMediaId;
        posterBackgroundName = null;
        showPage("studio");
        getElement("useGeneratedImageAsPosterBackground").hidden = false;
        setText("posterGeneratorStatus", "AI-generated image selected as the poster background.");
        document.querySelector(".poster-generator-panel")?.scrollIntoView({ block: "start" });
    });

    async function loadAuditLogs(platformWide, targetId = null) {
        const container = getElement(targetId || (platformWide ? "platformAuditLogs" : "companyAuditLogs"));
        if (!container) return;
        container.textContent = "Loading audit activity…";
        try {
            const data = await getJSON("/api/audit-logs?limit=100");
            container.replaceChildren();
            const logs = data.logs || [];
            setText("employeeRecentActions", logs.length);
            if (!platformWide) {
                try {
                    const employeeData = await getJSON("/api/employees");
                    const employees = employeeData.employees || [];
                    const directory = getElement("employeeActivityDirectory");
                    if (directory) {
                        directory.replaceChildren();
                        employees.forEach(employee => {
                            const card = document.createElement("article");
                            card.className = "employee-activity-row";
                            const avatar = document.createElement("span");
                            avatar.className = "employee-activity-avatar";
                            avatar.textContent = (employee.full_name || "?").slice(0, 2).toUpperCase();
                            const details = document.createElement("div");
                            const title = document.createElement("strong");
                            title.textContent = employee.full_name;
                            const meta = document.createElement("small");
                            meta.textContent = `${employee.position || "Employee"} · ${employee.department || "No department"}`;
                            const status = document.createElement("span");
                            const active = Boolean(employee.last_login_at) && employee.login_account_status === "active";
                            status.className = `employee-presence ${active ? "active" : "inactive"}`;
                            status.textContent = active ? "Active" : "Inactive";
                            details.append(title, meta);
                            card.append(avatar, details, status);
                            directory.appendChild(card);
                        });
                    }
                    setText("employeeMonitorTotal", employees.length);
                    const activeCount = employees.filter(employee =>
                        Boolean(employee.last_login_at) && employee.login_account_status === "active"
                    ).length;
                    setText("employeeActiveNow", activeCount);
                    setText("employeeInactiveCount", employees.length - activeCount);
                } catch (error) {
                    setText("employeeActivityDirectory", error.message);
                }
            }
            if (!logs.length) {
                container.textContent = "No audit events are recorded yet.";
                return;
            }
            logs.forEach(log => {
                const item = document.createElement("article");
                item.className = "security-event";
                const title = document.createElement("strong");
                title.textContent = log.action;
                const detail = document.createElement("p");
                detail.textContent = log.description || `${log.resource_type || "record"} ${log.resource_id || ""}`;
                const stamp = document.createElement("small");
                stamp.textContent = `${formatDate(log.created_at)} · ${log.actor_role || "system"}`;
                item.append(title, detail, stamp);
                container.appendChild(item);
            });
        } catch (error) {
            container.textContent = error.message;
        }
    }

    async function loadDatabaseHealth() {
        const status = getElement("databaseConnectionStatus");
        if (!status) return;
        status.textContent = "Checking…";
        try {
            const response = await fetch("/healthz", { credentials: "same-origin" });
            const data = await response.json();
            status.textContent = response.ok ? "Connected" : "Unavailable";
            status.setAttribute("aria-label", data.database || "unknown");
        } catch {
            status.textContent = "Unavailable";
        }
    }

    async function loadSubscriptions() {
        const container = getElement("subscriptionManagement");
        if (!container) return;
        try {
            const data = await getJSON("/api/admin/subscriptions");
            container.replaceChildren();
            const heading = document.createElement("h4");
            heading.textContent = "Available plans";
            container.appendChild(heading);
            (data.plans || []).forEach(plan => {
                const item = document.createElement("p");
                item.textContent = `${plan.name} · ${plan.billing_cycle} · ${plan.max_users ?? "unlimited"} users · ${plan.description || ""}`;
                container.appendChild(item);
            });
            const assigned = document.createElement("p");
            assigned.textContent = (data.subscriptions || []).length
                ? `${data.subscriptions.length} subscription record(s) are assigned.`
                : "No subscription records are assigned to tenants yet.";
            container.appendChild(assigned);
        } catch (error) { container.textContent = error.message; }
    }

    async function loadPlatformSettings() {
        const container = getElement("globalPlatformSettings");
        if (!container) return;
        try {
            const data = await getJSON("/api/admin/platform-settings");
            container.replaceChildren();
            const rows = data.settings || [];
            if (!rows.length) {
                container.textContent = "No database-backed platform settings are configured. Secrets are not displayed here.";
                return;
            }
            rows.forEach(setting => {
                const item = document.createElement("p");
                item.textContent = `${setting.key} · ${setting.description || "No description"} · updated ${formatDate(setting.updated_at)}`;
                container.appendChild(item);
            });
        } catch (error) { container.textContent = error.message; }
    }

    async function loadCampaigns() {
        const list = getElement("campaignList");
        if (!list) return;
        try {
            const data = await getJSON("/api/campaigns");
            const summary = data.summary || {};
            setText("campaignTotalCount", summary.total ?? 0);
            setText("campaignActiveCount", summary.active ?? 0);
            setText("campaignCompletedCount", summary.completed ?? 0);
            list.replaceChildren();
            if (!(data.campaigns || []).length) {
                const empty = document.createElement("p");
                empty.className = "empty-message";
                empty.textContent = "No campaigns created yet.";
                list.appendChild(empty);
                return;
            }
            data.campaigns.forEach(campaign => {
                const card = document.createElement("article");
                card.className = "security-event";
                const title = document.createElement("strong");
                title.textContent = `${campaign.name} · ${campaign.status}`;
                const objective = document.createElement("p");
                objective.textContent = campaign.objective;
                const dates = document.createElement("small");
                dates.textContent = `${campaign.start_date} to ${campaign.end_date}`;
                card.append(title, objective, dates);
                list.appendChild(card);
            });
        } catch (error) {
            list.textContent = error.message;
        }
    }

    async function loadTasks() {
        const isCEO = currentRole === "tenant_admin";
        const container = getElement(isCEO ? "teamTaskList" : "myTaskList");
        if (!container) return;
        try {
            const data = await getJSON("/api/tasks");
            const tasks = data.tasks || [];
            const summary = data.summary || {};
            setText(isCEO ? "teamTaskTotal" : "myTaskTotal", summary.total ?? 0);
            setText(isCEO ? "teamTaskProgress" : "myTaskProgress", summary.in_progress ?? 0);
            setText(isCEO ? "teamTaskCompleted" : "myTaskCompleted", summary.completed ?? 0);
            container.replaceChildren();
            if (!tasks.length) {
                container.textContent = "No tasks assigned yet.";
                return;
            }
            tasks.forEach(task => {
                const card = document.createElement("article");
                card.className = "security-event";
                const title = document.createElement("strong");
                title.textContent = `${task.title} · ${task.status.replaceAll("_", " ")}`;
                const detail = document.createElement("p");
                detail.textContent = `${task.description || "No additional details."}${isCEO ? ` · Assigned to ${task.assignee}` : ""}`;
                const due = document.createElement("small");
                due.textContent = task.due_date ? `Due ${task.due_date}` : "No due date";
                card.append(title, detail, due);
                const statuses = isCEO
                    ? ["todo", "in_progress", "completed", "cancelled"]
                    : task.status === "todo" ? ["in_progress", "completed"] : task.status === "in_progress" ? ["completed"] : [];
                statuses.filter(status => status !== task.status).forEach(status => {
                    const button = document.createElement("button");
                    button.type = "button";
                    button.className = "secondary-btn";
                    button.textContent = status.replaceAll("_", " ");
                    button.addEventListener("click", async () => {
                        button.disabled = true;
                        try {
                            await getJSON(`/api/tasks/${task.id}`, {
                                method: "PATCH",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ status })
                            });
                            await loadTasks();
                        } catch (error) { button.disabled = false; showToast(error.message, "error"); }
                    });
                    card.appendChild(button);
                });
                container.appendChild(card);
            });
        } catch (error) { container.textContent = error.message; }
    }

    async function loadTaskAssignees() {
        const select = getElement("teamTaskAssignee");
        if (!select) return;
        try {
            const data = await getJSON("/api/employees");
            const employees = (data.employees || []).filter(employee => employee.status === "active" && employee.user_id);
            select.replaceChildren(new Option("Select an active employee account", ""));
            employees.forEach(employee => select.add(new Option(`${employee.full_name} · ${employee.position}`, employee.user_id)));
            if (!employees.length) setText("teamTaskMessage", "No active employee login accounts are available for assignment.");
        } catch (error) { setText("teamTaskMessage", error.message); }
    }

    addListener("teamTaskForm", "submit", async event => {
        event.preventDefault();
        const button = event.currentTarget.querySelector('[type="submit"]');
        button.disabled = true;
        try {
            const result = await getJSON("/api/tasks", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    title: getElement("teamTaskTitle").value.trim(),
                    description: getElement("teamTaskDescription").value.trim(),
                    assigned_to: Number(getElement("teamTaskAssignee").value),
                    due_date: getElement("teamTaskDueDate").value
                })
            });
            setText("teamTaskMessage", result.message);
            event.currentTarget.reset();
            await loadTasks();
        } catch (error) { setText("teamTaskMessage", error.message); }
        finally { button.disabled = false; }
    });

    async function loadAnalytics() {
        try {
            const data = await getJSON("/api/analytics/summary");
            const summary = data.summary || {};
            setText("analyticsFollowers", summary.drafts ?? 0);
            setText("analyticsReach", summary.scheduled ?? 0);
            setText("analyticsEngagement", summary.pending_approval ?? 0);
            setText("analyticsPublishedPosts", summary.published ?? 0);
            const performance = getElement("analyticsPerformanceChart");
            const breakdown = getElement("analyticsPlatformBreakdown");
            if (performance) performance.textContent = "Live follower reach and engagement are unavailable until social platform APIs are configured.";
            if (breakdown) {
                breakdown.replaceChildren();
                const platforms = summary.platforms || [];
                if (!platforms.length) breakdown.textContent = "No scheduled or published posts are recorded yet.";
                platforms.forEach(item => {
                    const row = document.createElement("p");
                    row.textContent = `${item.platform}: ${item.published} published · ${item.scheduled} scheduled`;
                    breakdown.appendChild(row);
                });
            }
            const postTable = getElement("analyticsPostTable");
            if (postTable) {
                postTable.replaceChildren();
                const posts = summary.posts || [];
                if (!posts.length) {
                    const row = document.createElement("tr");
                    const cell = document.createElement("td");
                    cell.colSpan = 7;
                    cell.textContent = "No published or scheduled posts yet.";
                    row.appendChild(cell);
                    postTable.appendChild(row);
                } else {
                    posts.forEach(post => {
                        const row = document.createElement("tr");
                        addTableCell(row, post.title);
                        addTableCell(row, post.platform);
                        addTableCell(row, post.published_at ? formatDate(post.published_at) : "Not published");
                        addTableCell(row, String(post.likes ?? 0));
                        addTableCell(row, String(post.comments ?? 0));
                        addTableCell(row, String(post.shares ?? 0));
                        addTableCell(row, post.status);
                        postTable.appendChild(row);
                    });
                }
            }
            setText("analyticsReports", `Workspace records: ${summary.drafts ?? 0} drafts, ${summary.scheduled ?? 0} scheduled posts, ${summary.pending_approval ?? 0} awaiting approval, and ${summary.published ?? 0} published posts.`);
        } catch (error) {
            ["analyticsPerformanceChart", "analyticsPlatformBreakdown", "analyticsReports"].forEach(id => setText(id, error.message));
        }
    }

    let officeConversationId = null;
    let officeSocket = null;
    let officePeerConnection = null;
    let officeLocalStream = null;
    let officeIncomingCall = null;
    let officeCallTargetUserId = null;
    let officePendingOffer = null;
    let officePendingIceCandidates = [];
    const officeSelectedEmployeeIds = new Set();

    async function loadOfficeEmployees(query = "") {
        const container = getElement("officeEmployeeDirectory");
        if (!container) return;
        container.textContent = "Loading employees…";
        try {
            const data = await getJSON(`/api/office/employees?q=${encodeURIComponent(query)}`);
            container.replaceChildren();
            (data.employees || []).forEach(employee => {
                if (employee.id === currentUser?.id) return;
                const card = document.createElement("div");
                card.className = "office-employee-card";
                const checkbox = document.createElement("input");
                checkbox.type = "checkbox";
                checkbox.className = "office-employee-checkbox";
                checkbox.value = String(employee.id);
                checkbox.checked = officeSelectedEmployeeIds.has(employee.id);
                checkbox.addEventListener("change", () => {
                    if (checkbox.checked) officeSelectedEmployeeIds.add(employee.id);
                    else officeSelectedEmployeeIds.delete(employee.id);
                });
                const openButton = document.createElement("button");
                openButton.type = "button";
                openButton.className = "office-employee-open";
                const name = document.createElement("strong");
                name.textContent = `${employee.name}${employee.online ? " · Online" : ""}`;
                const detail = document.createElement("small");
                detail.textContent = [employee.department, employee.position, employee.email].filter(Boolean).join(" · ");
                openButton.append(name, detail);
                openButton.addEventListener("click", async () => {
                    try {
                        const result = await getJSON("/api/office/conversations", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ kind: "direct", participant_ids: [employee.id] })
                        });
                        await loadOfficeConversations(result.conversation_id);
                    } catch (error) {
                        setText("officeChatStatus", error.message);
                    }
                });
                card.append(checkbox, openButton);
                container.appendChild(card);
            });
            if (!container.children.length) container.textContent = "No eligible employees found.";
        } catch (error) {
            container.textContent = error.message;
        }
    }

    async function loadOfficeMessages(conversationId) {
        officeConversationId = Number(conversationId) || null;
        if (!officeConversationId) return;
        getElement("officeVoiceCall").disabled = false;
        getElement("officeVideoCall").disabled = false;
        try {
            const data = await getJSON(`/api/office/conversations/${officeConversationId}/messages`);
            const list = getElement("officeMessageList");
            const wasNearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
            const previousScrollTop = list.scrollTop;
            list.replaceChildren();
            (data.messages || []).forEach(message => {
                const card = document.createElement("article");
                card.className = `office-message${message.sender_id === currentUser?.id ? " mine" : ""}`;
                const sender = document.createElement("strong");
                sender.textContent = message.sender_name;
                const time = document.createElement("small");
                time.textContent = formatDate(message.created_at);
                const body = document.createElement("p");
                body.textContent = message.deleted_for_everyone ? "This message was deleted." : message.body || "";
                card.append(sender, time, body);
                list.appendChild(card);
            });
            if (wasNearBottom || previousScrollTop === 0) {
                list.scrollTop = list.scrollHeight;
            } else {
                list.scrollTop = previousScrollTop;
            }
        } catch (error) {
            setText("officeChatStatus", error.message);
        }
    }

    async function loadOfficeConversations(selectId = null) {
        try {
            const data = await getJSON("/api/office/conversations");
            const select = getElement("officeConversationSelect");
            select.replaceChildren();
            const placeholder = document.createElement("option");
            placeholder.value = "";
            placeholder.textContent = "Choose a conversation";
            select.appendChild(placeholder);
            (data.conversations || []).forEach(conversation => {
                const option = document.createElement("option");
                option.value = conversation.id;
                option.textContent = conversation.title || `${conversation.kind} conversation`;
                select.appendChild(option);
            });
            if (selectId) {
                select.value = String(selectId);
                await loadOfficeMessages(selectId);
            } else if (data.conversations?.length) {
                select.value = String(data.conversations[0].id);
                await loadOfficeMessages(data.conversations[0].id);
            }
        } catch (error) {
            setText("officeChatStatus", error.message);
        }
    }

    async function loadOfficeChat() {
        await loadOfficeEmployees();
        await loadOfficeConversations();
    }

    addListener("officeEmployeeSearch", "input", event => {
        loadOfficeEmployees(event.currentTarget.value);
    });
    addListener("officeSelectAllEmployees", "change", async event => {
        try {
            const data = await getJSON(`/api/office/employees?q=${encodeURIComponent(getElement("officeEmployeeSearch").value)}`);
            data.employees?.forEach(employee => {
                if (employee.id === currentUser?.id) return;
                if (event.currentTarget.checked) officeSelectedEmployeeIds.add(employee.id);
                else officeSelectedEmployeeIds.delete(employee.id);
            });
            await loadOfficeEmployees(getElement("officeEmployeeSearch").value);
        } catch (error) {
            setText("officeChatStatus", error.message);
        }
    });
    addListener("officeConversationSelect", "change", event => {
        if (event.currentTarget.value) loadOfficeMessages(event.currentTarget.value);
    });
    addListener("newOfficeGroup", "click", () => {
        const form = getElement("officeGroupForm");
        form.hidden = !form.hidden;
    });
    getElement("officeGroupForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        const participantIds = Array.from(officeSelectedEmployeeIds);
        const manualIds = getElement("officeGroupMembers").value
            .split(",")
            .map(value => Number(value.trim()))
            .filter(value => Number.isInteger(value) && value > 0);
        manualIds.forEach(id => participantIds.push(id));
        const uniqueParticipantIds = Array.from(new Set(participantIds));
        if (!uniqueParticipantIds.length) {
            setText("officeChatStatus", "Select at least one employee or enter participant IDs.");
            return;
        }
        try {
            const result = await getJSON("/api/office/conversations", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    kind: "group",
                    title: getElement("officeGroupTitle").value.trim(),
                    participant_ids: uniqueParticipantIds
                })
            });
            event.currentTarget.reset();
            event.currentTarget.hidden = true;
            officeSelectedEmployeeIds.clear();
            getElement("officeSelectAllEmployees").checked = false;
            await loadOfficeConversations(result.conversation_id);
        } catch (error) {
            setText("officeChatStatus", error.message);
        }
    });

    getElement("officeMessageBody")?.addEventListener("keydown", event => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            getElement("officeMessageForm")?.requestSubmit();
        }
    });

    getElement("officeMessageForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        if (!officeConversationId) {
            setText("officeChatStatus", "Choose or start a conversation first.");
            return;
        }
        const body = getElement("officeMessageBody").value.trim();
        if (!body) return;
        try {
            await getJSON(`/api/office/conversations/${officeConversationId}/messages`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ body })
            });
            getElement("officeMessageBody").value = "";
            await loadOfficeMessages(officeConversationId);
        } catch (error) {
            setText("officeChatStatus", error.message);
        }
    });

    function showOfficeCallModal(statusText, incoming) {
        const overlay = getElement("officeCallOverlay");
        if (!overlay) return;
        overlay.hidden = false;
        setText("officeCallStatus", statusText);
        getElement("officeCallAnswer").hidden = !incoming;
        getElement("officeCallDecline").hidden = !incoming;
        getElement("officeCallEnd").hidden = incoming;
    }

    async function startOfficeMedia(callType) {
        if (!navigator.mediaDevices?.getUserMedia) {
            throw new Error("This browser does not support camera or microphone access.");
        }
        try {
            officeLocalStream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true,
                },
                video: callType === "video" ? {
                    width: { ideal: 1280 },
                    height: { ideal: 720 },
                    frameRate: { ideal: 30 },
                    facingMode: "user",
                } : false,
            });
        } catch (error) {
            if (error?.name === "NotAllowedError" || error?.name === "SecurityError") {
                throw new Error("Permission denied. Allow microphone and camera in the browser site permissions, then try the call again.");
            }
            if (error?.name === "NotFoundError") {
                throw new Error(callType === "video"
                    ? "No camera or microphone was found. Connect a device and try again."
                    : "No microphone was found. Connect a microphone and try again.");
            }
            throw new Error(error?.message || "The browser could not access the microphone or camera.");
        }
        const localVideo = getElement("officeLocalVideo");
        localVideo.srcObject = officeLocalStream;
        localVideo.hidden = callType !== "video";
    }

    function createOfficePeerConnection() {
        const peer = new RTCPeerConnection({
            iceServers: [
                { urls: "stun:stun.l.google.com:19302" },
            ],
        });
        officeLocalStream?.getTracks().forEach(track => peer.addTrack(track, officeLocalStream));
        peer.onicecandidate = event => {
            if (event.candidate) {
                officeSocket?.emit("office_call_signal", {
                    conversation_id: officeConversationId,
                    type: "ice",
                    call_id: officeIncomingCall?.call_id,
                    payload: event.candidate,
                });
            }
        };
        peer.ontrack = event => {
            const remoteVideo = getElement("officeRemoteVideo");
            remoteVideo.srcObject = event.streams[0];
            remoteVideo.hidden = false;
        };
        return peer;
    }

    function endOfficeCall() {
        officePeerConnection?.close();
        officePeerConnection = null;
        officeLocalStream?.getTracks().forEach(track => track.stop());
        officeLocalStream = null;
        getElement("officeLocalVideo").hidden = true;
        getElement("officeRemoteVideo").hidden = true;
        getElement("officeCallOverlay").hidden = true;
        officeIncomingCall = null;
    }

    async function answerOfficeCall() {
        if (!officeIncomingCall) return;
        try {
            await startOfficeMedia(officeIncomingCall.call_type);
            showOfficeCallModal("Connected", false);
            getElement("officeCallAnswer").hidden = true;
            getElement("officeCallDecline").hidden = true;
            getElement("officeCallEnd").hidden = false;
            officePeerConnection = createOfficePeerConnection();
            if (officePendingOffer) {
                await officePeerConnection.setRemoteDescription(officePendingOffer);
                const answer = await officePeerConnection.createAnswer();
                await officePeerConnection.setLocalDescription(answer);
                officeSocket?.emit("office_call_signal", {
                    conversation_id: officeConversationId,
                    type: "answer",
                    call_id: officeIncomingCall.call_id,
                    payload: answer,
                });
                officePendingOffer = null;
                for (const candidate of officePendingIceCandidates) {
                    await officePeerConnection.addIceCandidate(candidate);
                }
                officePendingIceCandidates = [];
            }
        } catch (error) {
            setText("officeCallStatus", error.message);
        }
    }

    function initializeOfficeSocket() {
        if (officeSocket || typeof io !== "function") return;
        officeSocket = io({ transports: ["websocket", "polling"] });
        officeSocket.on("office_message", data => {
            if (!officeConversationId || data.conversation_id !== officeConversationId) return;
            loadOfficeMessages(officeConversationId);
        });
        officeSocket.on("office_message_deleted", data => {
            if (!officeConversationId || data.conversation_id !== officeConversationId) return;
            loadOfficeMessages(officeConversationId);
        });
        officeSocket.on("office_call_ringing", data => {
            if (data.initiator_id === currentUser?.id) return;
            officeConversationId = data.conversation_id;
            officeIncomingCall = {
                call_id: data.call_id,
                call_type: data.call_type,
                incoming: true,
                initiator_id: data.initiator_id,
            };
            setText("officeCallTitle", `${data.initiator_name} is calling`);
            showOfficeCallModal(data.call_type === "video" ? "Incoming video call" : "Incoming voice call", true);
        });
        officeSocket.on("office_call_signal", async data => {
            if (data.sender_id === currentUser?.id) return;
            if (!officeConversationId || data.conversation_id !== officeConversationId) return;
            if (!officePeerConnection) {
                if (data.type === "offer") {
                    officePendingOffer = data.payload;
                    return;
                } else {
                    return;
                }
            }
            try {
                if (data.type === "offer") {
                    if (!officeLocalStream) {
                        officePendingOffer = data.payload;
                    } else {
                        await officePeerConnection.setRemoteDescription(data.payload);
                        const answer = await officePeerConnection.createAnswer();
                        await officePeerConnection.setLocalDescription(answer);
                        officeSocket.emit("office_call_signal", {
                            conversation_id: officeConversationId,
                            type: "answer",
                            call_id: officeIncomingCall?.call_id,
                            payload: answer,
                        });
                    }
                } else if (data.type === "answer") {
                    await officePeerConnection.setRemoteDescription(data.payload);
                    setText("officeCallStatus", "Connected");
                    getElement("officeCallEnd").hidden = false;
                } else if (data.type === "ice" && data.payload) {
                    if (officePeerConnection?.remoteDescription) {
                        await officePeerConnection.addIceCandidate(data.payload);
                    } else {
                        officePendingIceCandidates.push(data.payload);
                    }
                }
            } catch (error) {
                setText("officeCallStatus", error.message);
            }
        });
    }

    initializeOfficeSocket();
    addListener("officeCallAnswer", "click", answerOfficeCall);
    addListener("officeCallDecline", "click", endOfficeCall);
    addListener("officeCallEnd", "click", endOfficeCall);

    async function startOfficeCall(callType) {
        if (!officeConversationId) return;
        try {
            const callResult = await getJSON(`/api/office/conversations/${officeConversationId}/calls`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ call_type: callType })
            });
            officeIncomingCall = { call_id: callResult.call.id, call_type: callType, incoming: false };
            await startOfficeMedia(callType);
            showOfficeCallModal(callType === "video" ? "Starting video call…" : "Starting voice call…", false);
            officePeerConnection = createOfficePeerConnection();
            const offer = await officePeerConnection.createOffer();
            await officePeerConnection.setLocalDescription(offer);
            officeSocket?.emit("office_call_signal", {
                conversation_id: officeConversationId,
                type: "offer",
                call_id: callResult.call.id,
                payload: offer
            });
            setText("officeChatStatus", `${callType === "video" ? "Video" : "Voice"} call is ringing.`);
        } catch (error) {
            setText("officeChatStatus", error.message);
        }
    }
    addListener("officeVoiceCall", "click", () => startOfficeCall("voice"));
    addListener("officeVideoCall", "click", () => startOfficeCall("video"));

    async function loadLeaveRequests() {
        try {
            const data = await getJSON("/api/leave/requests");
            const list = getElement("leaveRequestList");
            list.replaceChildren();
            if (!(data.leave_requests || []).length) {
                list.textContent = "No leave requests.";
                return;
            }
            data.leave_requests.forEach(requestItem => {
                const card = document.createElement("article");
                card.className = "security-event";
                const title = document.createElement("strong");
                title.textContent = `${requestItem.employee_name} · ${requestItem.leave_type} · ${requestItem.status}`;
                const detail = document.createElement("p");
                detail.textContent = `${requestItem.start_date} to ${requestItem.end_date}: ${requestItem.reason}`;
                card.append(title, detail);
                if (currentRole === "tenant_admin" && requestItem.status === "pending") {
                    const buttons = document.createElement("div");
                    buttons.className = "button-group";
                    ["approved", "rejected"].forEach(decision => {
                        const button = document.createElement("button");
                        button.type = "button";
                        button.className = decision === "approved" ? "primary-btn" : "secondary-btn";
                        button.textContent = decision === "approved" ? "Approve" : "Reject";
                        button.addEventListener("click", async () => {
                            const reason = await promptDialog({
                                title: decision === "rejected" ? "Reject leave request?" : "Decision note",
                                message: decision === "rejected"
                                    ? "Enter a reason for rejecting this request."
                                    : "Add an optional note to the decision.",
                                placeholder: decision === "rejected" ? "Reason required" : "Optional note",
                                confirmText: decision === "rejected" ? "Reject request" : "Save decision",
                            });
                            if (decision === "rejected" && !reason?.trim()) return;
                            try {
                                await getJSON(`/api/leave/requests/${requestItem.id}/decision`, {
                                    method: "POST",
                                    headers: { "Content-Type": "application/json" },
                                    body: JSON.stringify({ decision, reason: reason || "" })
                                });
                                await loadLeaveRequests();
                            } catch (error) {
                                setText("leaveRequestStatus", error.message);
                            }
                        });
                        buttons.appendChild(button);
                    });
                    card.appendChild(buttons);
                }
                if (currentRole === "employee" &&
                    requestItem.employee_user_id === currentUser?.id &&
                    requestItem.status === "pending") {
                    const cancelButton = document.createElement("button");
                    cancelButton.type = "button";
                    cancelButton.className = "secondary-btn";
                    cancelButton.textContent = "Cancel request";
                    cancelButton.addEventListener("click", async () => {
                        if (!(await confirmAction("Cancel this pending leave request?"))) return;
                        try {
                            await getJSON(`/api/leave/requests/${requestItem.id}/cancel`, {
                                method: "POST",
                            });
                            setText("leaveRequestStatus", "Leave request cancelled.");
                            await loadLeaveRequests();
                        } catch (error) {
                            setText("leaveRequestStatus", error.message);
                        }
                    });
                    card.appendChild(cancelButton);
                }
                list.appendChild(card);
            });
        } catch (error) {
            setText("leaveRequestStatus", error.message);
            setText("leaveRequestList", error.message);
        }
    }

    addListener("generateLeaveDraft", "click", async () => {
        try {
            const data = await getJSON("/api/leave/draft", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    leave_type: getElement("leaveType").value,
                    start_date: getElement("leaveStartDate").value,
                    end_date: getElement("leaveEndDate").value,
                    reason: getElement("leaveReason").value
                })
            });
            setValue("leaveDraft", data.draft);
        } catch (error) {
            setText("leaveRequestStatus", error.message);
        }
    });
    getElement("leaveRequestForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        try {
            await getJSON("/api/leave/requests", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    leave_type: getElement("leaveType").value,
                    start_date: getElement("leaveStartDate").value,
                    end_date: getElement("leaveEndDate").value,
                    reason: getElement("leaveReason").value,
                    ai_draft: getElement("leaveDraft").value
                })
            });
            event.currentTarget.reset();
            setText("leaveRequestStatus", "Leave request submitted.");
            await loadLeaveRequests();
        } catch (error) {
            setText("leaveRequestStatus", error.message);
        }
    });

    let accountingAccounts = [];

    function addAccountingEntryLine() {
        const container = getElement("accountingEntryLines");
        if (!container) return;

        const row = document.createElement("div");
        row.className = "accounting-entry-line";

        const account = document.createElement("select");
        account.setAttribute("aria-label", "Journal account");
        account.required = true;
        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "Select account";
        account.appendChild(placeholder);
        accountingAccounts.filter(item => item.is_active).forEach(item => {
            const option = document.createElement("option");
            option.value = item.id;
            option.textContent = `${item.account_code} · ${item.account_name}`;
            account.appendChild(option);
        });

        const debit = document.createElement("input");
        debit.type = "number";
        debit.min = "0";
        debit.step = "0.01";
        debit.placeholder = "Debit";
        debit.setAttribute("aria-label", "Debit amount");

        const credit = document.createElement("input");
        credit.type = "number";
        credit.min = "0";
        credit.step = "0.01";
        credit.placeholder = "Credit";
        credit.setAttribute("aria-label", "Credit amount");

        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "secondary-btn";
        remove.textContent = "Remove";
        remove.setAttribute("aria-label", "Remove journal line");
        remove.addEventListener("click", () => {
            if (container.children.length > 2) row.remove();
        });

        row.append(account, debit, credit, remove);
        container.appendChild(row);
    }

    async function loadAccountingAccounts() {
        const data = await getJSON("/api/accounting/accounts");
        accountingAccounts = data.accounts || [];

        const table = getElement("accountingAccountsTable");
        if (table) {
            table.replaceChildren();
            if (!accountingAccounts.length) {
                showTableMessage(table, 4, "No accounts are configured.");
            } else {
                accountingAccounts.forEach(account => {
                    const row = document.createElement("tr");
                    addTableCell(row, account.account_code);
                    addTableCell(row, account.account_name);
                    addTableCell(row, account.account_type);
                    addTableCell(row, account.is_active ? "Active" : "Inactive");
                    table.appendChild(row);
                });
            }
        }

        const lines = getElement("accountingEntryLines");
        if (lines && !lines.children.length) {
            addAccountingEntryLine();
            addAccountingEntryLine();
        } else if (lines) {
            const existingLines = Array.from(lines.children, row => ({
                account: row.querySelector("select")?.value,
                debit: row.querySelectorAll("input")[0]?.value,
                credit: row.querySelectorAll("input")[1]?.value
            }));
            lines.replaceChildren();
            existingLines.forEach(item => {
                addAccountingEntryLine();
                const row = lines.lastElementChild;
                row.querySelector("select").value = item.account || "";
                row.querySelectorAll("input")[0].value = item.debit || "";
                row.querySelectorAll("input")[1].value = item.credit || "";
            });
        }
    }

    function accountingReportUrl(extension = "") {
        const query = new URLSearchParams({
            from: getElement("accountingReportFrom").value,
            to: getElement("accountingReportTo").value
        });
        return `/api/accounting/reports/profit-and-loss${extension}?${query}`;
    }

    function localDateInputValue() {
        const now = new Date();
        return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    }

    function drawAccountingProfitChart(revenue, expenses, profit) {
        const canvas = getElement("accountingProfitChart");
        if (!canvas) return;
        const context = canvas.getContext("2d");
        const width = canvas.width;
        const height = canvas.height;
        context.clearRect(0, 0, width, height);
        const values = [Number(revenue), Number(expenses), Number(profit)];
        const labels = ["Revenue", "Expenses", "Net profit"];
        const max = Math.max(...values.map(value => Math.abs(value)), 1);
        const left = 70;
        const bottom = height - 35;
        const chartWidth = width - left - 20;
        const chartHeight = bottom - 20;
        context.font = "12px system-ui";
        context.textAlign = "right";
        labels.forEach((label, index) => {
            const barWidth = chartWidth / 3 - 20;
            const x = left + index * (chartWidth / 3) + 10;
            const barHeight = chartHeight * (Math.abs(values[index]) / max);
            context.fillStyle = index === 0 ? "#22a06b" : index === 1 ? "#d64545" : values[index] >= 0 ? "#476de5" : "#d64545";
            context.fillRect(x, bottom - barHeight, barWidth, barHeight);
            context.fillStyle = "#172338";
            context.textAlign = "center";
            context.fillText(label, x + barWidth / 2, height - 10);
            context.fillText(values[index].toFixed(2), x + barWidth / 2, bottom - barHeight - 8);
        });
    }

    async function loadAccountingReport() {
        const output = getElement("accountingProfitAndLoss");
        if (!output) return;
        output.textContent = "Loading report…";
        getElement("accountingCsvDownload").removeAttribute("href");
        getElement("accountingPdfDownload").removeAttribute("href");
        const query = new URLSearchParams({
            from: getElement("accountingReportFrom").value,
            to: getElement("accountingReportTo").value
        });
        try {
            const data = await getJSON(`/api/accounting/reports/profit-and-loss?${query}`);
            const report = data.report;
            output.replaceChildren();
            const table = document.createElement("table");
            table.className = "admin-table";
            const head = document.createElement("thead");
            const header = document.createElement("tr");
            ["Type", "Code", "Account", "Amount"].forEach(label => {
                const cell = document.createElement("th");
                cell.textContent = label;
                header.appendChild(cell);
            });
            head.appendChild(header);
            const body = document.createElement("tbody");
            const addRows = (label, rows) => rows.forEach(item => {
                const row = document.createElement("tr");
                addTableCell(row, label);
                addTableCell(row, item.account_code);
                addTableCell(row, item.account_name);
                addTableCell(row, Number(item.amount).toLocaleString(undefined, {
                    minimumFractionDigits: 2, maximumFractionDigits: 2
                }));
                body.appendChild(row);
            });
            addRows("Revenue", report.revenue);
            addRows("Expense", report.expenses);
            [
                ["Total revenue", report.total_revenue],
                ["Total expenses", report.total_expenses],
                ["Net profit", report.net_profit]
            ].forEach(([label, amount]) => {
                const row = document.createElement("tr");
                const title = addTableCell(row, label);
                title.colSpan = 3;
                addTableCell(row, Number(amount).toLocaleString(undefined, {
                    minimumFractionDigits: 2, maximumFractionDigits: 2
                }));
                body.appendChild(row);
            });
            table.append(head, body);
            output.appendChild(table);
            drawAccountingProfitChart(
                report.total_revenue,
                report.total_expenses,
                report.net_profit
            );
            setText("accountingReportMessage", `Report period: ${report.from_date} to ${report.to_date}`);
            setText("accountingTotalIncome", Number(report.total_revenue).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
            setText("accountingTotalExpenses", Number(report.total_expenses).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
            setText("accountingNetProfit", Number(report.net_profit).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
            getElement("accountingCsvDownload").href = accountingReportUrl(".csv");
            getElement("accountingPdfDownload").href = accountingReportUrl(".pdf");
        } catch (error) {
            output.textContent = "";
            setText("accountingReportMessage", error.message);
        }
    }

    async function loadAccountingTransactions() {
        const table = getElement("accountingTransactionsTable");
        if (!table) return;
        table.innerHTML = '<tr><td colspan="6">Loading transactions…</td></tr>';
        try {
            const data = await getJSON("/api/accounting/transactions");
            table.replaceChildren();
            if (!data.transactions?.length) {
                const row = document.createElement("tr");
                const cell = document.createElement("td");
                cell.colSpan = 6;
                cell.textContent = "No transactions yet.";
                row.appendChild(cell);
                table.appendChild(row);
                return;
            }
            data.transactions.forEach(transaction => {
                const row = document.createElement("tr");
                const values = [
                    transaction.entry_date,
                    transaction.direction === "money_in" ? "Money In"
                        : transaction.direction === "money_out" ? "Money Out" : "Transfer",
                    transaction.description,
                    transaction.amount,
                    transaction.category_code || "—",
                ];
                values.forEach(value => {
                    const cell = document.createElement("td");
                    cell.textContent = value;
                    row.appendChild(cell);
                });
                const actionCell = document.createElement("td");
                const deleteButton = document.createElement("button");
                deleteButton.type = "button";
                deleteButton.className = "secondary-btn";
                deleteButton.textContent = "Delete";
                deleteButton.addEventListener("click", async () => {
                    if (!(await confirmAction("Delete this transaction and its journal entry?"))) return;
                    try {
                        await getJSON(`/api/accounting/transactions/${transaction.id}`, { method: "DELETE" });
                        setText("accountingTransactionMessage", "Transaction deleted.");
                        await loadAccountingTransactions();
                        await loadAccountingReport();
                    } catch (error) {
                        setText("accountingTransactionMessage", error.message);
                    }
                });
                actionCell.appendChild(deleteButton);
                row.appendChild(actionCell);
                table.appendChild(row);
            });
        } catch (error) {
            table.innerHTML = "";
            const row = document.createElement("tr");
            const cell = document.createElement("td");
            cell.colSpan = 6;
            cell.textContent = error.message;
            row.appendChild(cell);
            table.appendChild(row);
        }
    }

    async function loadAccounting() {
        const today = localDateInputValue();
        const startDate = `${today.slice(0, 4)}-01-01`;
        const entryDate = getElement("accountingEntryDate");
        if (entryDate && !entryDate.value) setValue("accountingEntryDate", today);
        const reportFrom = getElement("accountingReportFrom");
        if (reportFrom && !reportFrom.value) setValue("accountingReportFrom", startDate);
        const reportTo = getElement("accountingReportTo");
        if (reportTo && !reportTo.value) setValue("accountingReportTo", today);
        const transactionDate = getElement("accountingTransactionDate");
        if (transactionDate && !transactionDate.value) setValue("accountingTransactionDate", today);

        try {
            await loadAccountingAccounts();
            await loadAccountingReport();
            await loadAccountingTransactions();
        } catch (error) {
            setText("accountingAccountMessage", error.message);
            setText("accountingProfitAndLoss", error.message);
        }
    }

    addListener("suggestAccountingCategory", "click", async () => {
        const button = getElement("suggestAccountingCategory");
        button.disabled = true;
        setText("accountingTransactionSuggestion", "Analyzing description…");
        try {
            const data = await getJSON("/api/accounting/transactions/classify", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    direction: getElement("accountingTransactionDirection").value,
                    description: getElement("accountingTransactionDescription").value,
                    category: getElement("accountingTransactionCategory").value,
                }),
            });
            const suggestion = data.suggestion;
            setValue("accountingTransactionCategory", suggestion.account_code);
            setText(
                "accountingTransactionSuggestion",
                `${suggestion.account_name}: ${suggestion.explanation} (confidence: ${suggestion.confidence})`
            );
        } catch (error) {
            setText("accountingTransactionSuggestion", error.message);
        } finally {
            button.disabled = false;
        }
    });

    getElement("accountingTransactionForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        const button = event.currentTarget.querySelector('[type="submit"]');
        button.disabled = true;
        setText("accountingTransactionMessage", "Saving transaction…");
        try {
            await getJSON("/api/accounting/transactions", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    direction: getElement("accountingTransactionDirection").value,
                    description: getElement("accountingTransactionDescription").value,
                    amount: getElement("accountingTransactionAmount").value,
                    entry_date: getElement("accountingTransactionDate").value,
                    payment_method: getElement("accountingTransactionPayment").value,
                    counterparty: getElement("accountingTransactionCounterparty").value,
                    category_code: getElement("accountingTransactionCategory").value,
                    notes: getElement("accountingTransactionNotes").value,
                }),
            });
            event.currentTarget.reset();
            setValue("accountingTransactionDate", localDateInputValue());
            setText("accountingTransactionSuggestion", "");
            setText("accountingTransactionMessage", "Transaction saved.");
            await loadAccountingTransactions();
            await loadAccountingReport();
        } catch (error) {
            setText("accountingTransactionMessage", error.message);
        } finally {
            button.disabled = false;
        }
    });

    addListener("accountingAddLine", "click", addAccountingEntryLine);
    getElement("accountingAccountForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        const button = event.currentTarget.querySelector('[type="submit"]');
        button.disabled = true;
        setText("accountingAccountMessage", "");
        try {
            await getJSON("/api/accounting/accounts", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    account_code: getElement("accountingAccountCode").value,
                    account_name: getElement("accountingAccountName").value,
                    account_type: getElement("accountingAccountType").value
                })
            });
            event.currentTarget.reset();
            await loadAccountingAccounts();
            setText("accountingAccountMessage", "Account added.");
        } catch (error) {
            setText("accountingAccountMessage", error.message);
        } finally {
            button.disabled = false;
        }
    });

    getElement("accountingEntryForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        const button = event.currentTarget.querySelector('[type="submit"]');
        button.disabled = true;
        setText("accountingEntryMessage", "");
        const lines = Array.from(getElement("accountingEntryLines").children, row => ({
            account_id: Number(row.querySelector("select").value),
            debit: row.querySelectorAll("input")[0].value || "0",
            credit: row.querySelectorAll("input")[1].value || "0"
        }));
        try {
            await getJSON("/api/accounting/journal-entries", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    entry_date: getElement("accountingEntryDate").value,
                    description: getElement("accountingEntryDescription").value,
                    lines
                })
            });
            event.currentTarget.reset();
            setValue("accountingEntryDate", localDateInputValue());
            const lineContainer = getElement("accountingEntryLines");
            lineContainer.replaceChildren();
            addAccountingEntryLine();
            addAccountingEntryLine();
            setText("accountingEntryMessage", "Journal entry saved.");
            await loadAccountingReport();
        } catch (error) {
            setText("accountingEntryMessage", error.message);
        } finally {
            button.disabled = false;
        }
    });
    addListener("sendAccountingDailySummary", "click", async event => {
        const button = event.currentTarget;
        button.disabled = true;
        setText("accountingReportMessage", "Sending today's summary…");
        try {
            const data = await getJSON("/api/accounting/daily-summary/send-to-ceo", { method: "POST" });
            setText("accountingReportMessage", `Daily summary emailed to ${data.recipient_count} CEO account(s).`);
        } catch (error) {
            setText("accountingReportMessage", error.message);
        } finally {
            button.disabled = false;
        }
    });
    addListener("runAccountingAi", "click", async event => {
        const button = event.currentTarget;
        button.disabled = true;
        const result = getElement("accountingAiResult");
        if (!result) {
            button.disabled = false;
            return;
        }
        result.textContent = "Analyzing ledger entries…";
        try {
            const data = await getJSON("/api/accounting/ai-analysis", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ period: getElement("accountingAiPeriod").value })
            });
            const escaped = String(data.analysis || "")
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;");
            result.innerHTML = escaped
                .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
                .replace(/^#{1,3}\s*(.+)$/gm, "<strong>$1</strong>")
                .replace(/\n/g, "<br>");
        } catch (error) {
            result.textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });
    addListener("accountingReportPreset", "change", event => {
        const preset = event.currentTarget.value;
        const today = localDateInputValue();
        if (preset === "today") {
            setValue("accountingReportFrom", today);
            setValue("accountingReportTo", today);
        } else if (preset === "month") {
            setValue("accountingReportFrom", `${today.slice(0, 7)}-01`);
            setValue("accountingReportTo", today);
        } else if (preset === "year") {
            setValue("accountingReportFrom", `${today.slice(0, 4)}-01-01`);
            setValue("accountingReportTo", today);
        }
        if (preset !== "custom") loadAccountingReport();
    });
    getElement("accountingReportForm")?.addEventListener("submit", event => {
        event.preventDefault();
        loadAccountingReport();
    });

    async function loadContentApprovals() {
        const list = getElement("contentApprovalList");
        if (!list) return;
        list.textContent = "Loading approval requests…";
        try {
            const data = await getJSON("/api/content/drafts?status=pending_approval");
            const drafts = data.drafts || [];
            list.replaceChildren();
            if (!drafts.length) {
                list.textContent = "No drafts are awaiting approval.";
                return;
            }
            drafts.forEach(draft => {
                const card = document.createElement("article");
                card.className = "security-event";
                const title = document.createElement("strong");
                title.textContent = `${draft.title} · ${draft.platform}`;
                const content = document.createElement("p");
                content.textContent = draft.content;
                const mediaRow = document.createElement("div");
                (draft.media || []).forEach(media => {
                    const visual = media.mime_type?.startsWith("video/") ? document.createElement("video") : document.createElement("img");
                    visual.src = media.url;
                    visual.alt = media.name || "Attached draft media";
                    if (visual.tagName === "VIDEO") visual.controls = true;
                    visual.className = "draft-media-preview";
                    mediaRow.appendChild(visual);
                });
                const actions = document.createElement("div");
                actions.className = "button-group";
                for (const decision of ["approved", "rejected"]) {
                    const button = document.createElement("button");
                    button.type = "button";
                    button.className = decision === "approved" ? "primary-btn" : "secondary-btn";
                    button.textContent = decision === "approved" ? "Approve draft" : "Reject draft";
                    button.addEventListener("click", async () => {
                        button.disabled = true;
                        try {
                            await getJSON(`/api/content/drafts/${draft.id}/decision`, {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ decision })
                            });
                            await loadContentApprovals();
                        } catch (error) {
                            setText("contentApprovalMessage", error.message);
                            button.disabled = false;
                        }
                    });
                    actions.appendChild(button);
                }
                card.append(title, content, mediaRow, actions);
                list.appendChild(card);
            });
        } catch (error) { list.textContent = error.message; }
    }
    addListener("refreshContentApprovals", "click", loadContentApprovals);

    function applyGmailStatus(status) {
        currentGmailStatus = status;
        const state = status?.status || "unavailable";
        const connected = state === "connected";
        const labels = {
            connected: "Connected",
            not_connected: "Not Connected",
            authorization_expired: "Authorization expired",
            missing_permission: "Missing permission",
            unavailable: "Could not verify"
        };
        const canManageGmail = currentRole === "tenant_admin";
        const messages = {
            connected: `Connected: ${status.sender_email || "authorized Gmail account"} is authorized for sending.`,
            not_connected: canManageGmail
                ? "Gmail is not connected. Connect Gmail to enable sending."
                : "Gmail is not connected. Ask your company administrator to connect Gmail.",
            authorization_expired: canManageGmail
                ? "Gmail authorization expired or was revoked. Reconnect Gmail to continue."
                : "Gmail authorization expired or was revoked. Ask your company administrator to reconnect it.",
            missing_permission: canManageGmail
                ? `Missing Gmail permission: ${(status.missing_permissions || ["gmail.send"]).join(", ")}. Reconnect and approve it.`
                : `Missing Gmail permission: ${(status.missing_permissions || ["gmail.send"]).join(", ")}. Ask your company administrator to reconnect and approve it.`,
            unavailable: status.message || "Could not verify Gmail authorization. Try again shortly."
        };
        const label = labels[state] || labels.unavailable;
        setText("gmailStatus", label);
        setText("gmailConnectedEmail", connected ? status.sender_email : "—");
        setText(
            "gmailPermissions",
            connected ? (status.permissions || []).join(", ") || "Authorized" :
                state === "missing_permission" ? `Missing ${(status.missing_permissions || ["gmail.send"]).join(", ")}` : "—"
        );
        setText("gmailConnectionMessage", messages[state] || messages.unavailable);
        const statusElement = getElement("gmailConnectionStatus");
        if (statusElement) {
            statusElement.textContent = label;
            statusElement.classList.toggle("connected", connected);
            statusElement.classList.toggle("disconnected", state === "not_connected");
            statusElement.classList.toggle("error", !connected && state !== "not_connected");
        }
        const connectButton = getElement("connectGmailBtn");
        if (connectButton) {
            connectButton.disabled = connected;
            connectButton.textContent = connected ? "Gmail connected" :
                state === "not_connected" ? "Connect Gmail" : "Reconnect Gmail";
        }
        const sendButton = getElement("sendGmailMessage");
        if (sendButton) sendButton.disabled = !connected;
    }

    function selectedGmailEmployeeIds() {
        return Array.from(document.querySelectorAll('input[name="gmailEmployeeRecipient"]:checked'))
            .map(input => Number(input.value))
            .filter(id => Number.isSafeInteger(id) && id > 0);
    }

    function updateGmailRecipientMode() {
        const selectedIds = selectedGmailEmployeeIds();
        const bulkMode = selectedIds.length > 0;
        const toInput = getElement("gmailTo");
        const recipientName = getElement("gmailRecipientName");
        if (toInput) {
            toInput.disabled = false;
            toInput.readOnly = bulkMode;
            toInput.required = !bulkMode;
            if (bulkMode) {
                const emails = gmailEmployeeRecipients
                    .filter(employee => selectedIds.includes(Number(employee.id)))
                    .map(employee => employee.email)
                    .filter(Boolean);
                toInput.value = emails.join(", ");
            } else if (toInput.readOnly) {
                toInput.value = "";
            }
        }
        if (recipientName) recipientName.disabled = bulkMode;

        const selectAll = getElement("gmailSelectAllEmployees");
        if (selectAll) {
            selectAll.disabled = gmailEmployeeRecipients.length === 0 ||
                gmailEmployeeRecipients.length > maxGmailEmployeeRecipients;
            selectAll.checked = gmailEmployeeRecipients.length > 0 &&
                selectedIds.length === gmailEmployeeRecipients.length;
            selectAll.indeterminate = selectedIds.length > 0 &&
                selectedIds.length < gmailEmployeeRecipients.length;
        }
        const count = getElement("gmailEmployeeRecipientCount");
        if (count) {
            count.textContent = selectedIds.length > maxGmailEmployeeRecipients
                ? `Select no more than ${maxGmailEmployeeRecipients} employees per email.`
                : bulkMode
                ? `${selectedIds.length} employee${selectedIds.length === 1 ? "" : "s"} selected. They will receive one BCC email and will not see each other's addresses.`
                : "Select employees to send one email with recipients hidden in BCC.";
        }
    }

    function renderGmailEmployeeRecipients(selectedIds = []) {
        const list = getElement("gmailEmployeeRecipients");
        if (!list) return;
        list.replaceChildren();
        const selected = new Set(selectedIds.map(id => String(id)));
        if (!gmailEmployeeRecipients.length) {
            const empty = document.createElement("p");
            empty.className = "empty-message";
            empty.textContent = "No active employees with valid email addresses were found.";
            list.appendChild(empty);
            updateGmailRecipientMode();
            return;
        }
        gmailEmployeeRecipients.forEach(employee => {
            const label = document.createElement("label");
            label.className = "gmail-employee-recipient";
            const checkbox = document.createElement("input");
            checkbox.type = "checkbox";
            checkbox.name = "gmailEmployeeRecipient";
            checkbox.value = String(employee.id);
            checkbox.checked = selected.has(String(employee.id));
            checkbox.addEventListener("change", updateGmailRecipientMode);
            const details = document.createElement("span");
            details.textContent = employee.name || "Employee";
            const secondary = document.createElement("small");
            secondary.textContent = [
                employee.email,
                employee.department,
                employee.position
            ].filter(Boolean).join(" · ");
            details.appendChild(secondary);
            label.append(checkbox, details);
            list.appendChild(label);
        });
        updateGmailRecipientMode();
    }

    async function loadGmailEmployeeRecipients(selectedIds = selectedGmailEmployeeIds()) {
        const list = getElement("gmailEmployeeRecipients");
        if (!list || currentRole !== "tenant_admin") return;
        list.textContent = "Loading employee addresses…";
        try {
            const result = await getJSON("/api/gmail/employee-recipients");
            if (!Array.isArray(result.employees)) {
                throw new Error("The employee recipient list returned an unexpected response.");
            }
            gmailEmployeeRecipients = result.employees;
            renderGmailEmployeeRecipients(selectedIds);
            const availableIds = new Set(gmailEmployeeRecipients.map(employee => Number(employee.id)));
            if (selectedIds.some(id => !availableIds.has(Number(id)))) {
                setText("gmailComposeMessage", "Some saved employee recipients are no longer active or do not have a valid email. Review the selection before sending.");
            }
        } catch (error) {
            gmailEmployeeRecipients = [];
            list.textContent = error.message;
            updateGmailRecipientMode();
        }
    }

    function selectGmailEmployeeIds(employeeIds) {
        const requested = new Set(employeeIds.map(id => String(id)));
        document.querySelectorAll('input[name="gmailEmployeeRecipient"]').forEach(input => {
            input.checked = requested.has(input.value);
        });
        updateGmailRecipientMode();
    }

    addListener("gmailSelectAllEmployees", "change", event => {
        const checked = event.currentTarget.checked;
        document.querySelectorAll('input[name="gmailEmployeeRecipient"]').forEach(input => {
            input.checked = checked;
        });
        updateGmailRecipientMode();
    });
    addListener("reloadGmailEmployeeRecipients", "click", () => loadGmailEmployeeRecipients());

    async function loadGmailStatus() {
        if (!getElement("gmailConnectionMessage")) return;
        setText("gmailConnectionMessage", "Checking Gmail authorization…");
        try {
            const status = await getJSON("/api/gmail/status");
            applyGmailStatus(status);
            return status;
        } catch (error) {
            const status = { status: "unavailable", message: `Could not verify Gmail authorization: ${error.message}` };
            applyGmailStatus(status);
            return status;
        }
    }

    async function loadProviderConnections() {
        const notice = getElement("integrationNotice");
        const params = new URLSearchParams(window.location.search);
        const result = params.get("connection");
        const oauthHost = params.get("oauth_host");
        const callbackProvider = params.get("provider");
        const callbackReason = params.get("reason");
        if (result && notice) {
            const providerKey = callbackProvider;
            const provider = ({ gmail: "Gmail", google: "Gmail", meta: "Facebook", instagram: "Instagram", tiktok: "TikTok" })[providerKey] || "Meta";
            const reason = callbackReason;
            const metaFailure = {
                invalid_scope: "Meta rejected a Facebook permission. Check Facebook Login and the Page permissions enabled for this app.",
                redirect_uri_mismatch: "Meta reports that the callback URL does not match. Copy META_REDIRECT_URI from backend/.env exactly into Valid OAuth Redirect URIs.",
                origin_mismatch: "Facebook connection must start from the same HTTPS website address configured for META_REDIRECT_URI. Open that address, sign in there, and connect again.",
                no_pages: "Meta returned no Facebook Pages. Confirm that a Page exists and your Meta account has Page access in Business Suite, then reconnect with pages_show_list.",
                page_credentials: "Meta returned Pages but no usable Page access token. Confirm your Page task access and reconnect with the required Page permission.",
                missing_pages_permission: "Meta did not grant pages_show_list, so no Facebook Pages were available. Enable this permission for Facebook Login, reconnect, and confirm the signed-in user has Page access.",
                oauth_state: "The sign-in session expired or changed. Restart the connection from the same app URL and browser.",
                token_expired: "The Meta user token expired. Start Facebook Login again to get a fresh token.",
                token_exchange: "Meta did not complete the authorization code exchange. Check the app credentials and exact callback URL.",
                permissions: "Meta rejected the requested Page permissions. Check app roles, Page access, and App Review or Advanced Access settings.",
                provider_error: "Meta could not finish authorization. Check Facebook Login settings and the backend logs for Meta’s response."
            };
            const instagramFailure = {
                invalid_scope: "Instagram rejected a permission. Enable Instagram API with Instagram Login and request instagram_business_basic.",
                redirect_uri_mismatch: "Instagram reports a callback mismatch. Match INSTAGRAM_REDIRECT_URI exactly in the Instagram Login settings.",
                oauth_state: "The Instagram sign-in session expired or changed. Restart from this same website address.",
                token_exchange: "Instagram could not exchange the authorization code. Check the Instagram app credentials and callback URL.",
                permissions: "Instagram rejected the requested permission. Check Instagram API with Instagram Login and the account’s professional status.",
                provider_error: "Instagram could not finish authorization. Check Instagram Login settings and the backend logs."
            };
            notice.textContent = result === "connected" ? `${provider} account connected.` : result === "cancelled" ? `${provider} authorization was cancelled.` : providerKey === "meta" ? (metaFailure[reason] || metaFailure.provider_error) : providerKey === "instagram" ? (instagramFailure[reason] || instagramFailure.provider_error) : `${provider} could not connect. Check the app credentials, callback URL, permissions and backend logs.`;
            window.history.replaceState({}, "", `${window.location.pathname}#integrations`);
        } else if (oauthHost && notice) {
            notice.textContent = "Continue from this HTTPS address for the provider connection. Sign in here if prompted, then choose Connect again.";
            window.history.replaceState({}, "", `${window.location.pathname}#integrations`);
        }
        try {
            const data = await getJSON("/api/integrations");
            let gmailStatus;
            try {
                gmailStatus = await getJSON("/api/gmail/status");
            } catch (error) {
                gmailStatus = { status: "unavailable", message: `Could not verify Gmail authorization: ${error.message}` };
            }
            applyGmailStatus(gmailStatus);
            const accounts = data.integrations || [];
            const pages = accounts.filter(item => item.provider === "meta");
            const instagram = accounts.filter(item => item.provider === "instagram");
            const google = accounts.filter(item => item.provider === "google");
            const tiktok = accounts.filter(item => item.provider === "tiktok");
            const platformState = {
                facebook: pages.length > 0,
                instagram: instagram.length > 0,
                gmail: gmailStatus.status === "connected",
                tiktok: tiktok.length > 0
            };
            Object.entries(platformState).forEach(([platform, connected]) => {
                const cards = document.querySelectorAll(`.social-card[data-platform="${platform}"], .integration-card[data-platform="${platform}"]`);
                const providerAccounts = platform === "gmail" ? google : platform === "facebook" ? pages : platform === "instagram" ? instagram : platform === "tiktok" ? tiktok : [];
                const pageConnectionError = platform === "facebook" && callbackProvider === "meta" && result === "error";
                const instagramConnectionError = platform === "instagram" && callbackProvider === "instagram" && result === "error";
                const failureLabel = pageConnectionError
                    ? (callbackReason === "no_pages" ? "No Facebook Pages" : callbackReason === "missing_pages_permission" ? "Page permission needed" : "Connection failed")
                    : instagramConnectionError ? "Connection failed" : "";
                cards.forEach(card => {
                    const status = card.querySelector(".connection-status");
                    if (status) {
                        const gmailLabel = {
                            connected: "Connected",
                            not_connected: "Not connected",
                            authorization_expired: "Authorization expired",
                            missing_permission: "Missing permission",
                            unavailable: "Could not verify"
                        }[gmailStatus.status] || "Could not verify";
                        status.textContent = platform === "gmail"
                            ? gmailLabel
                            : connected ? "Connected" : failureLabel || "Not connected";
                        status.classList.toggle("connected", connected);
                        status.classList.toggle("disconnected", !connected && (platform === "gmail"
                            ? gmailStatus.status === "not_connected"
                            : !failureLabel));
                        status.classList.toggle("error", !connected && (platform === "gmail"
                            ? gmailStatus.status !== "not_connected"
                            : Boolean(failureLabel)));
                    }
                    const connectButton = card.querySelector("[data-connect]");
                    if (connectButton) {
                        if (!connectButton.dataset.connectLabel) {
                            connectButton.dataset.connectLabel = connectButton.textContent.trim();
                        }
                        connectButton.disabled = connected;
                        connectButton.classList.toggle("is-connected", connected);
                        connectButton.textContent = connected
                            ? `${platform === "facebook" ? "Facebook Pages" : platform[0].toUpperCase() + platform.slice(1)} connected`
                            : platform === "gmail" && ["authorization_expired", "missing_permission"].includes(gmailStatus.status)
                                ? "Reconnect Gmail"
                            : failureLabel ? `Retry ${platform === "facebook" ? "Facebook Pages" : platform[0].toUpperCase() + platform.slice(1)} connection` : connectButton.dataset.connectLabel;
                    }
                    card.querySelectorAll("[data-disconnect]").forEach(button => button.remove());
                    providerAccounts.forEach(account => {
                        const button = document.createElement("button");
                        button.type = "button";
                        button.className = "secondary-btn integration-disconnect-btn";
                        button.dataset.disconnect = account.provider;
                        button.dataset.accountId = account.account_id;
                        button.textContent = `Disconnect ${account.account_name}`;
                        button.addEventListener("click", async () => {
                            if (!await confirmDialog({
                                title: "Disconnect account?",
                                message: `Disconnect ${account.account_name}? This will remove the company connection.`,
                                confirmText: "Disconnect",
                                tone: "danger",
                            })) return;
                            try {
                                await getJSON(`/api/integrations/${account.provider}/${encodeURIComponent(account.account_id)}`, { method: "DELETE" });
                                await loadProviderConnections();
                            } catch (error) { if (notice) notice.textContent = error.message; }
                        });
                        card.appendChild(button);
                    });
                });
            });
            const gmailDisconnect = getElement("disconnectGmailBtn");
            if (gmailDisconnect) {
                gmailDisconnect.hidden = google.length === 0;
                gmailDisconnect.onclick = async () => {
                    if (!await confirmDialog({
                        title: "Disconnect account?",
                        message: `Disconnect ${google[0].account_name}? This will remove the company Gmail connection.`,
                        confirmText: "Disconnect",
                        tone: "danger",
                    })) return;
                    try {
                        await getJSON(`/api/integrations/google/${encodeURIComponent(google[0].account_id)}`, { method: "DELETE" });
                        await loadProviderConnections();
                    } catch (error) { if (notice) notice.textContent = error.message; }
                };
            }
            const count = pages.length + instagram.length + (gmailStatus.status === "connected" ? 1 : 0) + tiktok.length;
            setText("accountCount", `${count} Connected`);
        } catch (error) {
            if (notice && !notice.textContent) notice.textContent = `Could not load integrations: ${error.message}`;
        }
    }

    document.querySelectorAll("[data-connect]").forEach(button => {
        button.addEventListener("click", () => {
            const requested = button.dataset.connect;
            const provider = requested === "gmail" || requested === "google" ? "google" : ["facebook", "meta"].includes(requested) ? "meta" : ["instagram", "tiktok"].includes(requested) ? requested : null;
            if (!provider) {
                setText("integrationNotice", `${requested} connection is not implemented yet.`);
                return;
            }
            window.location.assign(`/api/integrations/${provider}/connect`);
        });
    });

    addListener("generateGmailDraft", "click", async () => {
        const button = getElement("generateGmailDraft");
        const prompt = getElement("gmailPrompt")?.value.trim();
        const employeeIds = selectedGmailEmployeeIds();
        if (employeeIds.length > maxGmailEmployeeRecipients) {
            setText("gmailComposeMessage", `Select no more than ${maxGmailEmployeeRecipients} employees per email.`);
            return;
        }
        const to = employeeIds.length ? "" : getElement("gmailTo")?.value.trim();
        if (!employeeIds.length && (!to || !getElement("gmailTo").checkValidity())) { setText("gmailComposeMessage", "Enter a valid recipient email or select employees to receive the email."); getElement("gmailTo")?.focus(); return; }
        if (!prompt) { setText("gmailComposeMessage", "Describe what you want the email to say first."); return; }
        button.disabled = true;
        button.textContent = "Writing draft…";
        setText("gmailComposeMessage", "");
        try {
            const result = await getJSON("/api/gmail/draft", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt, to, employee_ids: employeeIds, recipient_name: employeeIds.length ? "" : getElement("gmailRecipientName")?.value.trim() || "" }) });
            if (result.subject && !getElement("gmailSubject").value) setValue("gmailSubject", result.subject);
            if (result.recipient_name) setValue("gmailRecipientName", result.recipient_name);
            setValue("gmailBody", result.body || "");
            getElement("gmailComposeForm").dataset.emailId = result.email_id;
            setText("gmailComposeMessage", employeeIds.length
                ? `Draft ready for ${employeeIds.length} selected employee${employeeIds.length === 1 ? "" : "s"} (BCC). Review it before sending.`
                : "Draft ready. Review and edit it before sending.");
        } catch (error) { setText("gmailComposeMessage", error.message); }
        finally { button.disabled = false; button.textContent = "Generate email draft"; }
    });

    async function saveCurrentGmailDraft() {
        const form = getElement("gmailComposeForm");
        const body = getElement("gmailBody")?.value.trim();
        if (!body) throw new Error("Write or generate the email content before saving.");
        const saved = await getJSON("/api/gmail/drafts", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email_id: form.dataset.emailId || null,
                to: selectedGmailEmployeeIds().length ? "" : getElement("gmailTo").value.trim(),
                employee_ids: selectedGmailEmployeeIds(),
                subject: getElement("gmailSubject").value.trim(), body })
        });
        form.dataset.emailId = saved.email_id;
        return saved;
    }

    addListener("saveGmailDraft", "click", async () => {
        const button = getElement("saveGmailDraft"); button.disabled = true;
        try {
            const saved = await saveCurrentGmailDraft();
            setText("gmailComposeMessage", `Draft saved to the database (${saved.status}).`);
            loadGmailHistory();
        } catch (error) { setText("gmailComposeMessage", error.message); }
        finally { button.disabled = false; }
    });

    addListener("gmailComposeForm", "submit", async event => {
        event.preventDefault();
        const button = getElement("sendGmailMessage");
        try { await saveCurrentGmailDraft(); }
        catch (error) { setText("gmailComposeMessage", error.message); return; }
        const employeeIds = selectedGmailEmployeeIds();
        const recipientLabel = employeeIds.length
            ? `${employeeIds.length} selected employee${employeeIds.length === 1 ? "" : "s"} via BCC`
            : getElement("gmailTo").value.trim();
        const confirmation = employeeIds.length
            ? `Send one email to ${recipientLabel}? The selected employees will not see each other's addresses.`
            : `Send this email to ${recipientLabel}? Review the recipient, subject, and content before confirming.`;
        const confirmed = await confirmDialog({
            title: "Confirm sending email?",
            message: confirmation,
            confirmText: "Send email",
            tone: "primary",
        });
        if (!confirmed) return;
        button.disabled = true;
        setText("gmailComposeMessage", "Sending…");
        try {
            const result = await getJSON("/api/gmail/send", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email_id: getElement("gmailComposeForm").dataset.emailId, to: employeeIds.length ? "" : getElement("gmailTo").value.trim(), subject: getElement("gmailSubject").value.trim(), body: getElement("gmailBody").value }) });
            setText("gmailComposeMessage", result.message || "Email sent successfully.");
            if (result.status === "SENT") {
                delete getElement("gmailComposeForm").dataset.emailId;
                loadGmailHistory();
            }
        } catch (error) {
            setText("gmailComposeMessage", error.message);
            loadGmailHistory();
            loadGmailStatus();
        }
        finally { button.disabled = currentGmailStatus?.status !== "connected"; }
    });

    async function loadGmailHistory() {
        const list = getElement("gmailHistoryList");
        if (!list) return;
        try {
            const result = await getJSON("/api/gmail/history");
            list.replaceChildren();
            if (!result.emails?.length) {
                const empty = document.createElement("p"); empty.className = "empty-message"; empty.textContent = "No saved email activity yet."; list.appendChild(empty); return;
            }
            result.emails.forEach(item => {
                const row = document.createElement("article"); row.className = "gmail-history-row";
                const details = document.createElement("div");
                const title = document.createElement("strong"); title.textContent = item.subject || "(no subject)";
                const meta = document.createElement("small"); meta.textContent = `To ${item.to || "recipient not set"} · ${item.sender_identity || "Company"} · ${item.sent_at ? new Date(item.sent_at).toLocaleString() : new Date(item.created_at).toLocaleString()}`;
                details.append(title, meta);
                const status = document.createElement("span"); status.className = `email-status email-status-${item.status.toLowerCase()}`; status.textContent = item.status;
                row.append(details, status);
                if (["DRAFT", "FAILED"].includes(item.status)) {
                    const edit = document.createElement("button"); edit.type = "button"; edit.className = "secondary-btn"; edit.textContent = "Review draft";
                    edit.addEventListener("click", async () => {
                        edit.disabled = true;
                        try {
                            const response = await getJSON(`/api/gmail/drafts/${item.id}`);
                            setValue("gmailTo", response.draft.to);
                            setValue("gmailSubject", response.draft.subject);
                            setValue("gmailBody", response.draft.body);
                            getElement("gmailComposeForm").dataset.emailId = response.draft.id;
                            if (currentRole === "tenant_admin" && response.draft.employee_ids?.length) {
                                await loadGmailEmployeeRecipients(response.draft.employee_ids);
                                selectGmailEmployeeIds(response.draft.employee_ids);
                            } else {
                                selectGmailEmployeeIds([]);
                            }
                        } catch (error) { setText("gmailHistoryMessage", error.message); }
                        finally { edit.disabled = false; }
                    });
                    row.appendChild(edit);
                }
                list.appendChild(row);
            });
        } catch (error) { setText("gmailHistoryMessage", error.message); }
    }
    addListener("refreshGmailHistory", "click", loadGmailHistory);

    async function loadGmailInbox() {
        const list = getElement("gmailInboxList");
        const button = getElement("refreshGmailInbox");
        if (!list) return;
        if (button) { button.disabled = true; button.textContent = "Loading…"; }
        setText("gmailInboxMessage", "");
        try {
            const result = await getJSON("/api/gmail/messages");
            list.replaceChildren();
            if (!result.messages?.length) {
                const empty = document.createElement("p"); empty.className = "empty-message"; empty.textContent = "No recent messages found."; list.appendChild(empty); return;
            }
            result.messages.forEach(message => {
                const card = document.createElement("article"); card.className = "gmail-message-card";
                const title = document.createElement("strong"); title.textContent = message.subject || "(no subject)";
                const meta = document.createElement("small"); meta.textContent = `${message.from || "Unknown sender"} · ${message.date ? new Date(Number(message.date)).toLocaleString() : ""}`;
                const body = document.createElement("p"); body.textContent = message.body || "Message body unavailable.";
                const reply = document.createElement("button"); reply.type = "button"; reply.className = "secondary-btn"; reply.textContent = "Reply";
                const form = document.createElement("form"); form.className = "gmail-reply-form"; form.hidden = true;
                const textarea = document.createElement("textarea"); textarea.required = true; textarea.rows = 4; textarea.maxLength = 20000; textarea.placeholder = "Write a reply…";
                const send = document.createElement("button"); send.type = "submit"; send.className = "primary-btn"; send.textContent = "Send reply";
                reply.addEventListener("click", () => { form.hidden = !form.hidden; textarea.focus(); });
                form.append(textarea, send);
                form.addEventListener("submit", async event => {
                    event.preventDefault(); send.disabled = true;
                    try {
                        const replyTo = (message.from.match(/<([^>]+)>/) || [])[1] || message.from;
                        const result = await getJSON("/api/gmail/reply", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ thread_id: message.thread_id, to: replyTo, subject: message.subject, body: textarea.value }) });
                        setText("gmailInboxMessage", result.message); form.reset(); form.hidden = true;
                    } catch (error) { setText("gmailInboxMessage", error.message); }
                    finally { send.disabled = false; }
                });
                card.append(title, meta, body, reply, form); list.appendChild(card);
            });
        } catch (error) { setText("gmailInboxMessage", error.message); }
        finally { if (button) { button.disabled = false; button.textContent = "Refresh inbox"; } }
    }
    addListener("refreshGmailInbox", "click", loadGmailInbox);

    addListener("metaTokenForm", "submit", async event => {
        event.preventDefault();
        const form = event.currentTarget;
        const input = getElement("metaAccessToken");
        const button = getElement("connectMetaTokenBtn");
        const token = input?.value.trim() || "";
        if (!token) return;
        button.disabled = true;
        button.textContent = "Validating with Meta…";
        setText("integrationNotice", "");
        try {
            const result = await getJSON("/api/integrations/meta/token", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ access_token: token })
            });
            form.reset();
            setText("integrationNotice", `Connected ${result.pages_connected} Meta Page(s).`);
            await loadProviderConnections();
        } catch (error) {
            if (input) input.value = "";
            setText("integrationNotice", error.message || "Meta token validation failed.");
        } finally {
            button.disabled = false;
            button.textContent = "Validate and connect Pages";
        }
    });

    const campaignPanel = getElement("createCampaignPanel");
    addListener("createCampaignBtn", "click", () => { if (campaignPanel) campaignPanel.hidden = false; });
    addListener("closeCampaignPanelBtn", "click", () => { if (campaignPanel) campaignPanel.hidden = true; });
    addListener("campaignForm", "submit", async event => {
        event.preventDefault();
        const form = event.currentTarget;
        const button = form.querySelector('[type="submit"]');
        button.disabled = true;
        try {
            const response = await getJSON("/api/campaigns", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    name: getElement("campaignName").value.trim(),
                    objective: getElement("campaignGoal").value.trim(),
                    start_date: getElement("campaignStartDate").value,
                    end_date: getElement("campaignEndDate").value
                })
            });
            setText("campaignMessage", response.message);
            form.reset();
            if (campaignPanel) campaignPanel.hidden = true;
            await loadCampaigns();
        } catch (error) {
            setText("campaignMessage", error.message);
        } finally {
            button.disabled = false;
        }
    });

    const employeeForm = getElement("createEmployeeForm");
    const employeePanel = getElement("createEmployeePanel");
    const employeePage = getElement("page-employee-management");
    const openEmployeeButton = getElement("openCreateEmployeeBtn");
    const closeEmployeeButton = getElement("closeCreateEmployeeBtn");
    const employeeLoginToggle = getElement("employeeCreateLogin");
    const employeePasswordFields = getElement("employeePasswordFields");
    const employeeInitialPassword = getElement("employeeInitialPassword");
    const employeeConfirmPassword = getElement("employeeConfirmPassword");

    function setEmployeeDialog(open) {
        if (!employeePanel || !employeePage) return;
        employeePanel.hidden = !open;
        employeePage.classList.toggle("employee-dialog-open", open);
        if (open) {
            employeePanel.scrollTop = 0;
            getElement("employeeFullName")?.focus();
        }
        else openEmployeeButton?.focus();
    }

    function setEmployeeLoginFields(isEditing = false) {
        const loginOption = employeeLoginToggle?.closest(".employee-login-option");
        if (loginOption) loginOption.hidden = isEditing;
        const canCreateLogin = !isEditing && Boolean(employeeLoginToggle?.checked);
        if (employeePasswordFields) employeePasswordFields.hidden = !canCreateLogin;
        [employeeInitialPassword, employeeConfirmPassword].forEach(input => {
            if (!input) return;
            input.required = canCreateLogin;
            if (!canCreateLogin) input.value = "";
        });
        const submitButton = getElement("createEmployeeBtn");
        if (submitButton) {
            submitButton.textContent = isEditing
                ? "Save Employee"
                : canCreateLogin ? "Create Employee & Login" : "Save Employee Record";
        }
    }

    function resetEmployeeForm() {
        employeeForm?.reset();
        if (employeeForm) delete employeeForm.dataset.employeeId;
        setEmployeeLoginFields();
    }

    function closeEmployeeForm() {
        resetEmployeeForm();
        setEmployeeDialog(false);
    }

    openEmployeeButton?.addEventListener("click", () => {
        resetEmployeeForm();
        setText("employeeDialogTitle", "Add employee record");
        setEmployeeDialog(true);
    });
    closeEmployeeButton?.addEventListener("click", closeEmployeeForm);
    employeeLoginToggle?.addEventListener("change", () => setEmployeeLoginFields());
    employeePage?.addEventListener("click", event => {
        if (event.target === employeePage && employeePanel && !employeePanel.hidden) {
            closeEmployeeForm();
        }
    });
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && employeePanel && !employeePanel.hidden) closeEmployeeForm();
    });
    getElement("refreshCompanyEmployees")?.addEventListener("click", loadEmployees);
    getElement("employeeSearch")?.addEventListener("input", loadEmployees);
    getElement("employeePositionFilter")?.addEventListener("change", loadEmployees);

    employeeForm?.addEventListener("submit", async event => {
        event.preventDefault();
        const employeeId = employeeForm.dataset.employeeId;
        const createLoginAccount = !employeeId && Boolean(employeeLoginToggle?.checked);
        const password = employeeInitialPassword?.value || "";
        const confirmPassword = employeeConfirmPassword?.value || "";
        const button = getElement("createEmployeeBtn");
        const message = getElement("createEmployeeMessage");
        if (createLoginAccount && password !== confirmPassword) {
            message.textContent = "The initial passwords do not match.";
            employeeConfirmPassword?.focus();
            return;
        }
        button.disabled = true;
        button.textContent = "Saving…";
        message.textContent = "";
        const payload = {
            full_name: getElement("employeeFullName").value.trim(),
            email: getElement("employeeEmail").value.trim(),
            phone: getElement("employeePhone").value.trim(),
            position: getElement("employeePosition").value,
            department: getElement("employeeDepartment").value,
            employment_type: getElement("employeeType").value,
            joining_date: getElement("employeeJoiningDate").value,
            employee_code: getElement("employeeCode").value.trim(),
            create_login_account: createLoginAccount
        };
        if (createLoginAccount) {
            payload.password = password;
            payload.confirm_password = confirmPassword;
        }
        try {
            const result = await getJSON(employeeId ? `/api/employees/${employeeId}` : "/api/employees", {
                method: employeeId ? "PATCH" : "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            const successMessage = result.login_id
                ? `Employee saved. Login ID: ${result.login_id}. Share the password securely; it cannot be viewed again.`
                : result.message || "Employee saved.";
            if (result.employee_code) {
                setValue("employeeCode", result.employee_code);
            }
            employeeForm.reset();
            delete employeeForm.dataset.employeeId;
            setEmployeeLoginFields();
            setText("employeeDialogTitle", "Add employee record");
            setEmployeeDialog(false);
            await loadEmployees();
            setText("employeeManagementMessage", successMessage);
        } catch (error) {
            message.textContent = error.message || "Could not save employee.";
        } finally {
            button.disabled = false;
            setEmployeeLoginFields(Boolean(employeeForm.dataset.employeeId));
        }
    });

    const permissionsPanel = getElement("employeePermissionsPanel");
    const permissionsForm = getElement("employeePermissionsForm");
    let permissionsEmployeeId = null;

    function setEmployeePermissionsDialog(open, employee) {
        if (!permissionsPanel || !employeePage) return;
        permissionsPanel.hidden = !open;
        if (open) {
            permissionsEmployeeId = employee ? employee.id : null;
            getElement("employeePermissionsEmployeeId").value = employee ? employee.id : "";
            getElement("permCanCreate").checked = Boolean(employee.can_create_content);
            getElement("permCanEdit").checked = Boolean(employee.can_edit_drafts);
            getElement("permCanPublish").checked = Boolean(employee.can_publish);
            getElement("permRequireApproval").checked = Boolean(employee.require_approval);
            getElement("permCanApprove").checked = Boolean(employee.can_approve_content);
            const assigned = (employee.assigned_social_accounts || []).map(item =>
                typeof item === "string" ? item : item.platform
            );
            const platforms = new Set(assigned);
            const restrictToAssigned = platforms.size > 0;
            ["facebook", "instagram", "tiktok"].forEach(platform => {
                const input = permissionsPanel.querySelector(`input[value="${platform}"]`);
                if (input) input.checked = !restrictToAssigned || platforms.has(platform);
            });
            setText("employeePermissionsDescription",
                employee ? `Editing permissions for ${employee.full_name}.` :
                    "Control what this employee can create, edit, publish, and approve.");
            getElement("employeePermissionsMessage").textContent = "";
            permissionsPanel.scrollTop = 0;
        } else {
            permissionsForm?.reset();
            permissionsEmployeeId = null;
        }
    }

    function openEmployeePermissions(employee) {
        setEmployeePermissionsDialog(true, employee);
    }

    getElement("closeEmployeePermissionsBtn")?.addEventListener("click", () => {
        setEmployeePermissionsDialog(false);
    });
    employeePage?.addEventListener("click", event => {
        if (event.target === permissionsPanel && permissionsPanel && !permissionsPanel.hidden) {
            setEmployeePermissionsDialog(false);
        }
    });
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && permissionsPanel && !permissionsPanel.hidden) {
            setEmployeePermissionsDialog(false);
        }
    });

    permissionsForm?.addEventListener("submit", async event => {
        event.preventDefault();
        if (!permissionsEmployeeId) return;
        const button = permissionsForm.querySelector('button[type="submit"]');
        const message = getElement("employeePermissionsMessage");
        const assigned = Array.from(
            permissionsPanel.querySelectorAll("#permissionPlatforms input[type=checkbox]:checked")
        ).map(input => input.value).filter(value =>
            ["facebook", "instagram", "tiktok"].includes(value)
        );
        if (!assigned.length && getElement("permCanPublish").checked) {
            message.textContent = "Select at least one social platform, or turn off publish permission.";
            return;
        }
        button.disabled = true;
        button.textContent = "Saving…";
        message.textContent = "";
        try {
            const result = await getJSON(
                `/api/employees/${permissionsEmployeeId}/permissions/content`,
                {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        can_create_content: getElement("permCanCreate").checked,
                        can_edit_drafts: getElement("permCanEdit").checked,
                        can_publish: getElement("permCanPublish").checked,
                        require_approval: getElement("permRequireApproval").checked,
                        can_approve_content: getElement("permCanApprove").checked,
                        assigned_social_accounts: assigned,
                    })
                }
            );
            message.textContent = "Content permissions saved.";
            setEmployeePermissionsDialog(false);
            await loadEmployees();
            setText("employeeManagementMessage",
                `Permissions updated for ${result.employee_id ? "the employee" : ""}.`);
        } catch (error) {
            message.textContent = error.message || "Could not save permissions.";
        } finally {
            button.disabled = false;
            button.textContent = "Save content permissions";
        }
    });
// ==========================================

const chatForm = getElement("chatForm");
const chatInput = getElement("chatInput");
const chatMessages = getElement("chatMessages");
const chatWelcome = getElement("chatWelcome");
const chatHistory = getElement("chatHistory");
const newChatBtn = getElement("newChatBtn");
const deleteCurrentChatBtn = getElement("deleteCurrentChatBtn");


function createMessageElement(message, sender) {

    const messageRow = document.createElement("div");
    messageRow.className = `message-row ${sender}-row`;

    const bubble = document.createElement("div");
    bubble.className = `message-bubble ${sender}-bubble`;

    const escaped = String(message || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;");
    bubble.innerHTML = escaped
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/^#{1,3}\s*(.+)$/gm, "<strong>$1</strong>")
        .replace(/\n/g, "<br>");

    messageRow.appendChild(bubble);

    return messageRow;
}


function getCurrentConversation() {

    return conversations.find(
        conversation => conversation.id === currentChatId
    );
}


function renderConversation(conversation) {

    if (!chatMessages || !chatWelcome) return;

    const wasNearBottom = chatMessages.scrollHeight - chatMessages.scrollTop - chatMessages.clientHeight < 80;
    const previousScrollTop = chatMessages.scrollTop;
    chatMessages.replaceChildren();

    if (!conversation || conversation.messages.length === 0) {

        chatWelcome.style.display = "flex";
        return;
    }

    chatWelcome.style.display = "none";

    conversation.messages.forEach(message => {
        const row = createMessageElement(message.text, message.sender);
        if (message.actionResult?.tool === "gmail_draft") {
            const review = document.createElement("button");
            review.type = "button";
            review.className = "chat-action-button";
            review.textContent = "Review email draft in Gmail";
            review.addEventListener("click", async () => {
                review.disabled = true;
                try {
                    const response = await getJSON(`/api/gmail/drafts/${message.actionResult.record_id}`);
                    const draft = response.draft;
                    showPage("gmail");
                    setValue("gmailTo", draft.to);
                    setValue("gmailSubject", draft.subject);
                    setValue("gmailBody", draft.body);
                    getElement("gmailComposeForm").dataset.emailId = draft.id;
                } catch (error) { showToast(error.message, "error"); }
                finally { review.disabled = false; }
            });
            row.appendChild(review);
        }
        chatMessages.appendChild(row);
    });

    if (wasNearBottom || previousScrollTop === 0) {
        chatMessages.scrollTop = chatMessages.scrollHeight;
    } else {
        chatMessages.scrollTop = previousScrollTop;
    }
}


function renderChatHistory() {

    if (!chatHistory) return;

    chatHistory.replaceChildren();

    if (conversations.length === 0) {

        const emptyMessage = document.createElement("p");

        emptyMessage.className = "chat-history-empty";
        emptyMessage.textContent =
            "Your conversations will appear here.";

        chatHistory.appendChild(emptyMessage);
        if (deleteCurrentChatBtn) deleteCurrentChatBtn.hidden = true;
        return;
    }

    conversations.forEach(conversation => {

        const historyButton = document.createElement("button");

        historyButton.type = "button";
        historyButton.className = "chat-history-item";
        historyButton.textContent = conversation.title;

        if (conversation.id === currentChatId) {
            historyButton.classList.add("selected");
        }

        historyButton.addEventListener("click", () => {
            loadConversation(conversation.id);
        });

        chatHistory.appendChild(historyButton);
    });
    if (deleteCurrentChatBtn) deleteCurrentChatBtn.hidden = !currentChatId;
}


async function loadConversation(conversationId) {

    try {
        const data = await getJSON(`/api/conversations/${conversationId}`);

        if (!data.success) return;

        let conversation = getCurrentConversation();

        if (!conversation) {
            conversation = {
                id: conversationId,
                title: data.conversation.title,
                messages: [],
                backendId: conversationId
            };
            conversations.push(conversation);
        }

        conversation.title = data.conversation.title;
        conversation.backendId = conversationId;
        conversation.messages = (data.messages || []).map(message => ({
            sender: message.sender,
            text: message.text
        }));

        currentChatId = conversationId;
        renderConversation(conversation);
        renderChatHistory();

    } catch (error) {
        console.error("Unable to load conversation:", error);
    }
}


async function loadChatHistory() {

    try {
        const data = await getJSON("/api/conversations");

        conversations.splice(0, conversations.length);

        (data.conversations || []).forEach(item => {
            conversations.push({
                id: item.id,
                title: item.title,
                messages: [],
                backendId: item.id
            });
        });

        renderChatHistory();

        if (conversations.length > 0) {
            await loadConversation(conversations[0].id);
        }

    } catch (error) {
        console.error("Unable to load chat history:", error);
    }
}


function startNewChat() {

    currentChatId = null;

    if (chatMessages) {
        chatMessages.replaceChildren();
    }

    if (chatInput) {
        chatInput.value = "";
        chatInput.style.height = "auto";
        chatInput.focus();
    }

    if (chatWelcome) {
        chatWelcome.style.display = "flex";
    }

    renderChatHistory();
}


function addMessage(message, sender) {

    const conversation = getCurrentConversation();

    if (!conversation) return;

    conversation.messages.push({
        sender,
        text: message
    });

    renderConversation(conversation);
}


async function sendChatMessage(message) {

    const cleanMessage = String(message || "").trim();

    if (!cleanMessage) return;

    if (!currentChatId) {

        const newConversation = {
            id: nextChatId++,
            title: cleanMessage.substring(0, 35),
            messages: [],
            backendId: null
        };

        conversations.unshift(newConversation);
        currentChatId = newConversation.id;
    }

    const conversation = getCurrentConversation();

    if (!conversation) return;

    // Add user's message.
    conversation.messages.push({
        sender: "user",
        text: cleanMessage
    });

    // Add temporary assistant response.
    const assistantMessage = {
        sender: "assistant",
        text: "Thinking..."
    };

    conversation.messages.push(assistantMessage);

    renderConversation(conversation);
    renderChatHistory();

    try {

        // Send the command to Flask.
        // Flask should:
        // 1. Run the trained NumPy ML classifier.
        // 2. Detect the user's intent.
        // 3. Send the command to the local Qwen model.
        // 4. Return Qwen's generated answer.

        const data = await getJSON("/api/ai/predict-intent", {

            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({
                command: cleanMessage,
                conversation_id: conversation.backendId || undefined
            })
        });

        if (!data.success) {

            throw new Error(
                data.message || "The AI assistant could not process your request."
            );
        }

        // IMPORTANT:
        // Display the actual generated response from Qwen.
        // Do not display the old classifier-only message.

        const generatedResponse =
            data.assistant_response ||
            data.response ||
            data.reply;

        if (
            typeof generatedResponse !== "string" ||
            !generatedResponse.trim()
        ) {

            throw new Error(
                "The backend returned the ML classification but no generated AI response. Check the /api/ai/predict-intent route in app.py and connect it to generate_with_qwen()."
            );
        }

        assistantMessage.text = generatedResponse.trim();
        assistantMessage.actionResult = data.action_result || null;

        if (Number.isInteger(data.conversation_id)) {
            conversation.backendId = data.conversation_id;
            conversation.title = conversation.title || cleanMessage.substring(0, 35);
            currentChatId = data.conversation_id;
        }

        // Keep the intent information in the browser console
        // for development, without replacing the AI answer.

        console.log("AI Assistant response:", {
            intent: data.intent || "UNKNOWN",
            confidence: data.confidence ?? null,
            model: data.model || "Unknown",
            response: generatedResponse
        });

    } catch (error) {

        console.error("AI assistant error:", error);

        assistantMessage.text =
            `Sorry, I couldn't generate a response. ${error.message}`;
    }

    // Update the original conversation even if the user
    // switched to another conversation while waiting.

    if (currentChatId === conversation.id) {
        renderConversation(conversation);
    }

    renderChatHistory();
}


// Chat form submission.
if (chatForm && chatInput) {
    chatInput.addEventListener("keydown", event => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            chatForm.requestSubmit();
        }
    });

    chatForm.addEventListener("submit", event => {

        event.preventDefault();

        const message = chatInput.value.trim();

        if (!message) return;

        sendChatMessage(message);

        chatInput.value = "";
        chatInput.style.height = "auto";
        chatInput.focus();
    });
}


// Auto-resize chat input.
if (chatInput) {

    chatInput.addEventListener("input", () => {

        chatInput.style.height = "auto";

        chatInput.style.height =
            `${Math.min(chatInput.scrollHeight, 150)}px`;
    });
}


// Prompt cards.
document.querySelectorAll(".prompt-card").forEach(button => {

    button.addEventListener("click", () => {

        sendChatMessage(button.dataset.prompt || "");
    });
});


// New chat button.
if (newChatBtn) {
    newChatBtn.addEventListener("click", startNewChat);
}

deleteCurrentChatBtn?.addEventListener("click", async () => {
    if (!currentChatId) return;
    const selectedId = currentChatId;
    deleteCurrentChatBtn.disabled = true;
    try {
        await getJSON(`/api/conversations/${selectedId}`, { method: "DELETE" });
        const index = conversations.findIndex(item => item.id === selectedId);
        if (index >= 0) conversations.splice(index, 1);
        currentChatId = null;
        startNewChat();
    } catch (error) {
        showToast(error.message || "Unable to delete this conversation.", "error");
    } finally {
        deleteCurrentChatBtn.disabled = false;
        renderChatHistory();
    }
});

loadChatHistory();


    
    // ==========================================
    // 10. CONTENT STUDIO
    // ==========================================

    const contentForm = getElement("contentForm");
    const contentMediaInput = getElement("contentMedia");
    const contentMediaPreview = getElement("contentMediaPreview");
    contentMediaInput?.addEventListener("change", () => {
        contentMediaPreview?.replaceChildren();
        const files = Array.from(contentMediaInput.files || []);
        if (files.length > 8) {
            contentMediaInput.value = "";
            setText("publishStatus", "Choose no more than 8 files.");
            return;
        }
        files.forEach(file => {
            const card = document.createElement("div");
            card.className = "content-media-item";
            const preview = file.type.startsWith("image/") ? document.createElement("img") : document.createElement("video");
            preview.src = URL.createObjectURL(file);
            preview.alt = file.name;
            if (preview.tagName === "VIDEO") preview.controls = true;
            const name = document.createElement("span");
            name.textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB`;
            card.append(preview, name);
            contentMediaPreview?.append(card);
        });
    });

    if (contentForm) {

        contentForm.addEventListener("submit", async event => {

            event.preventDefault();

            const type =
                getElement("contentType")?.value || "social media post";

            const prompt =
                getElement("contentPrompt")?.value.trim() || "";

            const selectedPlatforms = Array.from(
                document.querySelectorAll(
                    'input[name="contentPlatforms"]:checked'
                )
            ).map(input => input.value);

            // Validate user input.
            if (!prompt) {

                setText(
                    "publishStatus",
                    "Please enter a description for your content."
                );

                return;
            }

            if (selectedPlatforms.length === 0) {

                setText(
                    "platformSelectionMessage",
                    "Please select at least one publishing platform."
                );

                return;
            }

            const selectedFiles = Array.from(contentMediaInput?.files || []);
            if (selectedFiles.length > 8 || selectedFiles.some(file => file.size > 50 * 1024 * 1024)) {
                setText("publishStatus", "Choose up to 8 files, each 50 MB or smaller.");
                return;
            }

            setText("platformSelectionMessage", "");
            setText("publishStatus", "");

            const emptyState = getElement("studioEmptyState");
            const loadingState = getElement("studioLoading");
            const results = getElement("studioResults");
            const drafts = getElement("platformDrafts");

            const publishButton = getElement("publishContentBtn");

            const submitButton = contentForm.querySelector(
                'button[type="submit"], input[type="submit"]'
            );

            if (!drafts) {

                setText(
                    "publishStatus",
                    "Content Studio draft container was not found."
                );

                return;
            }

            if (publishButton) {
                publishButton.disabled = false;
            }

            // Show loading state.
            if (emptyState) emptyState.hidden = true;
            if (results) results.hidden = true;
            if (loadingState) loadingState.hidden = false;

            if (submitButton) {
                submitButton.disabled = true;
            }

            drafts.replaceChildren();
            const uploadedMedia = [];

            setText(
                "draftCount",
                "Generating..."
            );

            try {

                for (const file of selectedFiles) {
                    setText("draftCount", `Uploading ${uploadedMedia.length + 1} of ${selectedFiles.length}…`);
                    const formData = new FormData();
                    formData.append("file", file);
                    const upload = await getJSON("/api/media/upload", { method: "POST", body: formData });
                    uploadedMedia.push(upload.media);
                }

                // Send the request to our Flask backend.
                // Flask uses the trained ML classifier and local Qwen model.
                const data = await getJSON(
                    "/api/ai/generate-content",
                    {
                        method: "POST",

                        headers: {
                            "Content-Type": "application/json"
                        },

                        body: JSON.stringify({
                            content_type: type,
                            prompt: prompt,
                            platforms: selectedPlatforms,
                            scheduled_at: getElement("contentScheduleAt")?.value ? new Date(getElement("contentScheduleAt").value).toISOString() : null,
                            media_ids: uploadedMedia.map(item => item.id),
                            media_description: getElement("mediaDescription")?.value.trim() || ""
                        })
                    }
                );

                if (!data.success) {

                    throw new Error(
                        data.message || "Content generation failed."
                    );
                }

                // Support either an array of drafts or an object.
                const rawDrafts = data.drafts;

                let draftItems = [];

                if (Array.isArray(rawDrafts)) {

                    draftItems = rawDrafts.map((item, index) => {

                        if (typeof item === "string") {
                            return {
                                platform: selectedPlatforms[index] || "Platform",
                                content: item
                            };
                        }

                        return {
                            id: item.id,
                            media: item.media || uploadedMedia,
                            platform:
                                item.platform ||
                                selectedPlatforms[index] ||
                                "Platform",

                            content:
                                item.content ||
                                item.text ||
                                item.draft ||
                                ""
                        };
                    });

                } else if (
                    rawDrafts &&
                    typeof rawDrafts === "object"
                ) {

                    draftItems = Object.entries(rawDrafts).map(
                        ([platform, content]) => ({
                            platform,
                            content:
                                typeof content === "string"
                                    ? content
                                    : content?.content ||
                                      content?.text ||
                                      content?.draft ||
                                      ""
                        })
                    );
                }

                // Reject an empty or invalid response.
                draftItems = draftItems.filter(
                    item =>
                        typeof item.content === "string" &&
                        item.content.trim().length > 0
                );

                if (draftItems.length === 0) {

                    throw new Error(
                        "The AI returned no usable drafts. Please try again."
                    );
                }

                // Display generated drafts.
                draftItems.forEach(item => {

                    const card = document.createElement("article");

                    card.className = "platform-draft-card";

                    const heading = document.createElement("h4");

                    heading.textContent =
                        item.platform.charAt(0).toUpperCase() +
                        item.platform.slice(1);

                    const content = document.createElement("textarea");

                    content.className = "draft-content";
                    content.value = item.content;
                    content.rows = 8;

                    // Allow the user to edit the generated content.
                    content.setAttribute(
                        "aria-label",
                        `${item.platform} content draft`
                    );

                    content.dataset.draftId = item.id || "";

                    card.append(heading);
                    (item.media || []).forEach(media => {
                        const visual = media.mime_type?.startsWith("video/") ? document.createElement("video") : document.createElement("img");
                        visual.src = media.url;
                        visual.alt = media.name || "Attached content media";
                        if (visual.tagName === "VIDEO") visual.controls = true;
                        visual.className = "draft-media-preview";
                        card.append(visual);
                    });
                    card.append(content);

                    drafts.appendChild(card);
                });

                // Update the Content Studio interface.
                if (loadingState) loadingState.hidden = true;
                if (results) results.hidden = false;

                setText(
                    "draftCount",
                    `${draftItems.length} draft(s) generated`
                );

                if (publishButton) {
                    publishButton.disabled = false;
                }

                setText(
                    "publishStatus",
                    "AI drafts generated successfully using your local Qwen model. Review and edit them, then publish or schedule directly."
                );

                console.log(
                    "Content generation completed:",
                    {
                        intent: data.intent,
                        confidence: data.confidence,
                        model: data.model,
                        drafts: draftItems.length
                    }
                );

            } catch (error) {

                await Promise.all(uploadedMedia.map(media =>
                    getJSON(`/api/media/${media.id}`, { method: "DELETE" }).catch(() => {})
                ));

                console.error(
                    "Content generation error:",
                    error
                );

                if (loadingState) loadingState.hidden = true;

                if (results) results.hidden = true;

                if (emptyState) emptyState.hidden = false;

                setText(
                    "draftCount",
                    "Generation failed"
                );

                setText(
                    "publishStatus",
                    error.message || "Unable to generate content."
                );

                // Never enable publishing after a failed generation.

                if (publishButton) {
                    publishButton.disabled = true;
                }

            } finally {

                if (submitButton) {
                    submitButton.disabled = false;
                }
            }
        });
    }

    let posterBrief = null;
    let posterBackgroundMediaId = null;
    let posterLogoMediaId = null;
    let posterBackgroundName = null;
    let generatedPosterMediaId = null;

    function fillPosterTextEditor(poster) {
        posterBrief = poster;
        setValue("posterHeadline", poster.headline || "");
        setValue("posterSubtitle", poster.subtitle || "");
        setValue("posterDescriptionText", poster.description || "");
        setValue("posterCTA", poster.call_to_action || "");
        setValue("posterCompanyNameText", poster.company_name || "");
        setValue("posterLocationText", poster.location || "");
        setValue("posterContactText", poster.contact || "");
        getElement("renderPosterBtn").disabled = false;
    }

    function collectPosterBrief() {
        if (!posterBrief) posterBrief = {};
        return {
            ...posterBrief,
            headline: getElement("posterHeadline").value,
            subtitle: getElement("posterSubtitle").value,
            description: getElement("posterDescriptionText").value,
            call_to_action: getElement("posterCTA").value,
            company_name: getElement("posterCompanyNameText").value,
            location: getElement("posterLocationText").value,
            contact: getElement("posterContactText").value,
        };
    }

    async function uploadPosterAsset(file) {
        if (!file) return null;
        const formData = new FormData();
        formData.append("file", file);
        const result = await getJSON("/api/media/upload", { method: "POST", body: formData });
        return result.media?.id || null;
    }

    async function loadPosterBackgrounds() {
        const container = getElement("posterBackgroundChoices");
        if (!container) return;
        try {
            const result = await getJSON("/api/posters/backgrounds");
            container.replaceChildren();
            (result.backgrounds || []).forEach(background => {
                const button = document.createElement("button");
                button.type = "button";
                button.className = "poster-background-choice";
                const image = document.createElement("img");
                image.src = background.url;
                image.alt = background.name;
                const label = document.createElement("span");
                label.textContent = background.name;
                button.append(image, label);
                button.addEventListener("click", () => {
                    posterBackgroundMediaId = null;
                    posterBackgroundName = background.key;
                    container.querySelectorAll(".selected").forEach(item => item.classList.remove("selected"));
                    button.classList.add("selected");
                    setText("posterGeneratorStatus", `Built-in background selected: ${background.name}`);
                });
                container.appendChild(button);
            });
        } catch (error) {
            setText("posterGeneratorStatus", error.message);
        }
    }

    addListener("refreshPosterBackgrounds", "click", loadPosterBackgrounds);
    addListener("useGeneratedImageAsPosterBackground", "click", () => {
        if (!generatedPosterMediaId) return;
        posterBackgroundMediaId = generatedPosterMediaId;
        posterBackgroundName = null;
        setText("posterGeneratorStatus", "AI-generated image selected as the poster background.");
        getElement("useGeneratedImageAsPosterBackground").hidden = false;
    });

    getElement("posterGeneratorForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        const button = getElement("generatePosterBtn");
        button.disabled = true;
        setText("posterGeneratorStatus", "Writing poster copy with local Qwen…");
        try {
            posterLogoMediaId = await uploadPosterAsset(getElement("posterLogoFile").files?.[0]);
            posterBackgroundMediaId = await uploadPosterAsset(getElement("posterBackgroundFile").files?.[0]);
            const result = await getJSON("/api/posters/generate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    category: getElement("posterCategory").value,
                    description: getElement("posterDescription").value,
                    company_name: getElement("posterCompanyName").value,
                    location: getElement("posterLocation").value,
                    contact: getElement("posterContact").value,
                }),
            });
            fillPosterTextEditor(result.poster);
            setText("posterGeneratorStatus", "Poster copy ready. Review and edit the text, then render.");
            await loadPosterBackgrounds();
        } catch (error) {
            setText("posterGeneratorStatus", error.message);
        } finally {
            button.disabled = false;
        }
    });

    getElement("posterTextEditor")?.addEventListener("submit", async event => {
        event.preventDefault();
        const button = getElement("renderPosterBtn");
        button.disabled = true;
        setText("posterGeneratorStatus", "Rendering finished poster locally…");
        try {
            const result = await getJSON("/api/posters/render", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    poster: collectPosterBrief(),
                    layout: getElement("posterLayout").value,
                    size: getElement("posterSize").value,
                    format: getElement("posterFormat").value,
                    background_media_id: posterBackgroundMediaId,
                    background_name: posterBackgroundName,
                    logo_media_id: posterLogoMediaId,
                }),
            });
            const preview = getElement("posterPreview");
            preview.src = result.media.url;
            preview.hidden = false;
            getElement("posterPreviewEmpty").hidden = true;
            const download = getElement("downloadPosterLink");
            download.href = result.media.url;
            download.download = result.media.name;
            download.textContent = `Download ${getElement("posterFormat").value.toUpperCase()}`;
            getElement("posterDownloadActions").hidden = false;
            setText("posterGeneratorStatus", "Poster rendered and saved to the media library.");
        } catch (error) {
            setText("posterGeneratorStatus", error.message);
        } finally {
            button.disabled = !posterBrief;
        }
    });

    const editorCanvas = getElement("editorImageCanvas");
    const editorContext = editorCanvas?.getContext("2d");
    const editorVideo = getElement("editorVideoPreview");
    let editorProjectId = null;
    let editorMediaType = "image";
    let editorSourceMediaId = null;
    let editorOutputMediaId = null;
    let editorSourceImage = null;
    let editorImageState = null;
    let editorImageUndo = [];
    let editorImageRedo = [];
    let lastEditorImageField = null;
    let editorVideoClips = [];
    let editorBGMAudioId = null;

    function defaultEditorImageState(image = editorSourceImage) {
        return {
            brightness: 100,
            contrast: 100,
            saturation: 100,
            rotation: 0,
            flip_x: false,
            crop_x: 0,
            crop_y: 0,
            crop_width: image?.naturalWidth || 1,
            crop_height: image?.naturalHeight || 1,
            overlay_text: "",
            overlay_color: "#ffffff",
            overlay_x: 50,
            overlay_y: 92,
            background_color: "",
            filter_preset: "none",
            aspect_preset: "original",
            resize_width: 0,
            resize_height: 0,
            watermark_text: "",
            shapes: []
        };
    }

    function syncEditorImageControls() {
        if (!editorImageState) return;
        ["brightness", "contrast", "saturation"].forEach(name => {
            const input = getElement(`editor${name[0].toUpperCase()}${name.slice(1)}`);
            if (input) input.value = String(editorImageState[name]);
            setText(`editor${name[0].toUpperCase()}${name.slice(1)}Value`, `${editorImageState[name]}%`);
        });
        const filterPreset = getElement("editorFilterPreset");
        if (filterPreset) filterPreset.value = editorImageState.filter_preset || "none";
        const aspectPreset = getElement("editorAspectPreset");
        if (aspectPreset) aspectPreset.value = editorImageState.aspect_preset || "original";
        setValue("editorResizeWidth", editorImageState.resize_width || "");
        setValue("editorResizeHeight", editorImageState.resize_height || "");
        setValue("editorWatermarkText", editorImageState.watermark_text || "");
        const shapesStatus = getElement("editorShapesStatus");
        if (shapesStatus) {
            const count = (editorImageState.shapes || []).length;
            shapesStatus.textContent = count
                ? `${count} shape(s) applied. Shapes are included in the exported image.`
                : "No shapes.";
        }
        setValue("editorOverlayText", editorImageState.overlay_text || "");
        setValue("editorCropX", editorImageState.crop_x);
        setValue("editorCropY", editorImageState.crop_y);
        setValue("editorCropWidth", editorImageState.crop_width);
        setValue("editorCropHeight", editorImageState.crop_height);
        setValue("editorOverlayColor", editorImageState.overlay_color || "#ffffff");
        setValue("editorOverlayX", editorImageState.overlay_x ?? 50);
        setValue("editorOverlayY", editorImageState.overlay_y ?? 92);
        setText("editorOverlayXValue", `${editorImageState.overlay_x ?? 50}%`);
        setText("editorOverlayYValue", `${editorImageState.overlay_y ?? 92}%`);
        setValue("editorBackgroundColor", editorImageState.background_color || "#ffffff");
        getElement("editorBackgroundColor").disabled = !editorImageState.background_color;
        getElement("useEditorBackground").disabled = !editorSourceImage || Boolean(editorImageState.background_color);
        getElement("clearEditorBackground").disabled = !editorImageState.background_color;
        getElement("removeEditorBackground").disabled = !editorSourceMediaId;
        const undo = getElement("undoEditorImage");
        const redo = getElement("redoEditorImage");
        if (undo) undo.disabled = !editorImageUndo.length;
        if (redo) redo.disabled = !editorImageRedo.length;
    }

    const IMAGE_FILTER_PRESETS = {
        none: "",
        grayscale: "grayscale(1)",
        sepia: "sepia(1)",
        vivid: "saturate(1.8) contrast(1.1)",
        noir: "grayscale(1) contrast(1.45)",
        blur: "blur(2px)",
    };

    function renderEditorImage() {
        if (!editorSourceImage || !editorCanvas || !editorContext || !editorImageState) return;
        const cropX = Math.floor(Number(editorImageState.crop_x));
        const cropY = Math.floor(Number(editorImageState.crop_y));
        const cropWidth = Math.floor(Number(editorImageState.crop_width));
        const cropHeight = Math.floor(Number(editorImageState.crop_height));
        const sourceWidth = editorSourceImage.naturalWidth;
        const sourceHeight = editorSourceImage.naturalHeight;
        if (cropX < 0 || cropY < 0 || cropWidth < 1 || cropHeight < 1 ||
            cropX + cropWidth > sourceWidth || cropY + cropHeight > sourceHeight) {
            setText("editorImageStatus", "Crop dimensions must stay within the original image.");
            return;
        }
        if (cropWidth > 16384 || cropHeight > 16384 || cropWidth * cropHeight > 30000000) {
            setText("editorImageStatus", "The selected image area is too large to edit in this browser.");
            return;
        }
        const rotation = ((Number(editorImageState.rotation) % 360) + 360) % 360;
        const swapped = rotation === 90 || rotation === 270;
        let outputWidth = swapped ? cropHeight : cropWidth;
        let outputHeight = swapped ? cropWidth : cropHeight;
        const resizeWidth = Number(editorImageState.resize_width || 0);
        const resizeHeight = Number(editorImageState.resize_height || 0);
        if (resizeWidth > 0) outputWidth = Math.min(16384, resizeWidth);
        if (resizeHeight > 0) outputHeight = Math.min(16384, resizeHeight);
        const aspect = editorImageState.aspect_preset || "original";
        if (aspect !== "original" && !resizeWidth && !resizeHeight) {
            const ratios = { "1:1": 1, "4:5": 4 / 5, "16:9": 16 / 9, "9:16": 9 / 16 };
            if (ratios[aspect]) {
                if (outputWidth / outputHeight > ratios[aspect]) {
                    outputWidth = Math.round(outputHeight * ratios[aspect]);
                } else {
                    outputHeight = Math.round(outputWidth / ratios[aspect]);
                }
            }
        }
        editorCanvas.width = Math.max(1, outputWidth);
        editorCanvas.height = Math.max(1, outputHeight);
        editorContext.clearRect(0, 0, editorCanvas.width, editorCanvas.height);
        if (editorImageState.background_color) {
            editorContext.fillStyle = editorImageState.background_color;
            editorContext.fillRect(0, 0, editorCanvas.width, editorCanvas.height);
        }
        editorContext.save();
        editorContext.translate(editorCanvas.width / 2, editorCanvas.height / 2);
        editorContext.rotate(rotation * Math.PI / 180);
        editorContext.scale(editorImageState.flip_x ? -1 : 1, 1);
        editorContext.filter = [
            IMAGE_FILTER_PRESETS[editorImageState.filter_preset] || "",
            `brightness(${editorImageState.brightness}%)`,
            `contrast(${editorImageState.contrast}%)`,
            `saturate(${editorImageState.saturation}%)`,
        ].filter(Boolean).join(" ");
        const drawWidth = editorCanvas.width;
        const drawHeight = editorCanvas.height;
        editorContext.drawImage(
            editorSourceImage, cropX, cropY, cropWidth, cropHeight,
            -drawWidth / 2, -drawHeight / 2, drawWidth, drawHeight
        );
        editorContext.restore();
        for (const shape of editorImageState.shapes || []) {
            const x = editorCanvas.width * (Number(shape.x) / 100);
            const y = editorCanvas.height * (Number(shape.y) / 100);
            const width = editorCanvas.width * (Number(shape.width) / 100);
            const height = editorCanvas.height * (Number(shape.height) / 100);
            editorContext.fillStyle = shape.color;
            if (shape.type === "circle") {
                editorContext.beginPath();
                editorContext.ellipse(
                    x + width / 2,
                    y + height / 2,
                    Math.abs(width) / 2,
                    Math.abs(height) / 2,
                    0,
                    0,
                    Math.PI * 2
                );
                editorContext.fill();
            } else {
                editorContext.fillRect(x, y, width, height);
            }
        }
        const overlayText = String(editorImageState.overlay_text || "").trim();
        if (overlayText) {
            const fontSize = Math.max(20, Math.round(editorCanvas.width * 0.045));
            editorContext.font = `700 ${fontSize}px system-ui, sans-serif`;
            editorContext.textAlign = "center";
            editorContext.textBaseline = "middle";
            editorContext.lineWidth = Math.max(3, fontSize * 0.12);
            editorContext.strokeStyle = "rgba(0, 0, 0, .72)";
            editorContext.fillStyle = editorImageState.overlay_color || "#ffffff";
            const textX = editorCanvas.width * (editorImageState.overlay_x ?? 50) / 100;
            const textY = editorCanvas.height * (editorImageState.overlay_y ?? 92) / 100;
            editorContext.strokeText(overlayText, textX, textY, editorCanvas.width * 0.9);
            editorContext.fillText(overlayText, textX, textY, editorCanvas.width * 0.9);
        }
        const watermark = String(editorImageState.watermark_text || "").trim();
        if (watermark) {
            const watermarkSize = Math.max(14, Math.round(editorCanvas.width * 0.025));
            editorContext.save();
            editorContext.font = `700 ${watermarkSize}px system-ui, sans-serif`;
            editorContext.textAlign = "right";
            editorContext.textBaseline = "bottom";
            editorContext.fillStyle = "rgba(255,255,255,.72)";
            editorContext.strokeStyle = "rgba(0,0,0,.35)";
            editorContext.lineWidth = Math.max(2, watermarkSize * .08);
            const x = editorCanvas.width - watermarkSize;
            const y = editorCanvas.height - watermarkSize;
            editorContext.strokeText(watermark, x, y, editorCanvas.width * .5);
            editorContext.fillText(watermark, x, y, editorCanvas.width * .5);
            editorContext.restore();
        }
        editorCanvas.hidden = false;
        getElement("editorImageEmpty").hidden = true;
        setText("editorImageStatus", `${sourceWidth} × ${sourceHeight} px · Edits are reversible until you reset or leave the project.`);
    }

    function changeEditorImageState(patch, historyField = null) {
        if (!editorImageState) return;
        if (historyField !== lastEditorImageField) {
            editorImageUndo.push(JSON.parse(JSON.stringify(editorImageState)));
            if (editorImageUndo.length > 50) editorImageUndo.shift();
            editorImageRedo = [];
        }
        editorImageState = { ...editorImageState, ...patch };
        lastEditorImageField = historyField;
        syncEditorImageControls();
        renderEditorImage();
    }

    async function loadEditorImage(sourceMediaId, state = {}, title = "") {
        const image = new Image();
        image.src = `/api/media/${encodeURIComponent(sourceMediaId)}`;
        try {
            await image.decode();
        } catch {
            throw new Error("The saved image could not be opened. Check that it is still available in this workspace.");
        }
        editorSourceImage = image;
        editorSourceMediaId = sourceMediaId;
        editorMediaType = "image";
        editorImageState = { ...defaultEditorImageState(image), ...state };
        editorImageUndo = [];
        editorImageRedo = [];
        lastEditorImageField = null;
        if (title) setValue("editorProjectTitle", title);
        syncEditorDraftButton();
        getElement("saveEditorProject").disabled = false;
        getElement("exportEditorImage").disabled = false;
        getElement("removeEditorBackground").disabled = false;
        syncEditorImageControls();
        renderEditorImage();
    }

    async function uploadEditorMedia(file) {
        if (!file || file.size <= 0 || file.size > 50 * 1024 * 1024) {
            throw new Error("Choose a media file between 1 byte and 50 MB.");
        }
        const formData = new FormData();
        formData.append("file", file);
        return getJSON("/api/media/upload", { method: "POST", body: formData });
    }

    async function loadMediaEditorProjects() {
        const select = getElement("editorProjectSelect");
        if (!select) return;
        const selectedId = select.value;
        try {
            const result = await getJSON("/api/media/editor-projects");
            select.replaceChildren();
            const placeholder = document.createElement("option");
            placeholder.value = "";
            placeholder.textContent = "Saved projects";
            select.appendChild(placeholder);
            (result.projects || []).forEach(project => {
                const option = document.createElement("option");
                option.value = project.id;
                option.textContent = `${project.title} (${project.media_type})`;
                select.appendChild(option);
            });
            if ((result.projects || []).some(project => project.id === selectedId)) {
                select.value = selectedId;
            }
        } catch (error) {
            setText("editorProjectStatus", `Could not load saved projects: ${error.message}`);
        }
    }

    function currentEditorState() {
        if (editorMediaType === "image") return editorImageState || {};
        return {
            start_seconds: Number(getElement("editorVideoStart")?.value || 0),
            end_seconds: Number(getElement("editorVideoEnd")?.value || 0)
        };
    }

    async function saveMediaEditorProject() {
        if (!editorSourceMediaId) throw new Error("Upload an image or video before saving a project.");
        const payload = {
            title: getElement("editorProjectTitle").value.trim(),
            media_type: editorMediaType,
            source_media_id: editorSourceMediaId,
            output_media_id: editorOutputMediaId,
            edit_state: currentEditorState()
        };
        if (!payload.title) throw new Error("Enter a project name.");
        const result = editorProjectId
            ? await getJSON(`/api/media/editor-projects/${encodeURIComponent(editorProjectId)}`, {
                method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
            })
            : await getJSON("/api/media/editor-projects", {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
            });
        editorProjectId = result.project_id || editorProjectId;
        setText("editorProjectStatus", result.message || "Project saved.");
        await loadMediaEditorProjects();
        if (editorProjectId) getElement("editorProjectSelect").value = editorProjectId;
        return result;
    }

    function setEditorVideoStatus(message, outputMediaId = null) {
        const status = getElement("editorVideoStatus");
        if (!status) return;
        status.replaceChildren(document.createTextNode(message));
        if (outputMediaId) {
            const link = document.createElement("a");
            link.href = `/api/media/${encodeURIComponent(outputMediaId)}`;
            link.download = "trimmed-video.mp4";
            link.textContent = " Download the trimmed MP4";
            status.appendChild(link);
        }
    }

    function renderEditorVideoClips() {
        const container = getElement("editorVideoClips");
        if (!container) return;
        container.replaceChildren();
        if (!editorVideoClips.length) {
            container.textContent = "No split clips in the current timeline.";
            return;
        }
        editorVideoClips.forEach((clip, index) => {
            const row = document.createElement("div");
            row.className = "editor-video-clip";
            const label = document.createElement("button");
            label.type = "button";
            label.className = "secondary-btn";
            label.textContent = `Clip ${index + 1}: ${clip.name}`;
            label.addEventListener("click", () => {
                editorSourceMediaId = clip.id;
                editorVideo.src = clip.url;
                editorVideo.hidden = false;
                setEditorVideoStatus(`Selected clip ${index + 1}.`);
            });
            row.appendChild(label);
            if (index > 0) {
                const left = document.createElement("button");
                left.type = "button";
                left.className = "secondary-btn";
                left.textContent = "Move left";
                left.addEventListener("click", () => {
                    [editorVideoClips[index - 1], editorVideoClips[index]] =
                        [editorVideoClips[index], editorVideoClips[index - 1]];
                    renderEditorVideoClips();
                });
                row.appendChild(left);
            }
            if (index < editorVideoClips.length - 1) {
                const right = document.createElement("button");
                right.type = "button";
                right.className = "secondary-btn";
                right.textContent = "Move right";
                right.addEventListener("click", () => {
                    [editorVideoClips[index], editorVideoClips[index + 1]] =
                        [editorVideoClips[index + 1], editorVideoClips[index]];
                    renderEditorVideoClips();
                });
                row.appendChild(right);
            }
            container.appendChild(row);
        });
    }

    function setEditorMode(mode) {
        const imageMode = mode === "image";
        const landing = getElement("mediaStudioLanding");
        const workspace = getElement("mediaEditorWorkspace");
        const share = getElement("mediaEditorSharePanel");
        if (landing) landing.hidden = true;
        if (workspace) workspace.hidden = false;
        if (share) share.hidden = false;
        getElement("imageEditorPanel").hidden = !imageMode;
        getElement("videoEditorPanel").hidden = imageMode;
        getElement("showImageEditor").classList.toggle("active", imageMode);
        getElement("showVideoEditor").classList.toggle("active", !imageMode);
        getElement("showImageEditor").setAttribute("aria-selected", String(imageMode));
        getElement("showVideoEditor").setAttribute("aria-selected", String(!imageMode));
    }

    function syncEditorDraftButton() {
        const button = getElement("createEditorDrafts");
        if (button) button.disabled = !editorSourceMediaId;
    }

    addListener("showImageEditor", "click", () => setEditorMode("image"));
    addListener("showVideoEditor", "click", () => setEditorMode("video"));
    addListener("openImageEditor", "click", () => setEditorMode("image"));
    addListener("openVideoEditor", "click", () => setEditorMode("video"));
    addListener("backToMediaStudio", "click", () => {
        getElement("mediaStudioLanding").hidden = false;
        getElement("mediaEditorWorkspace").hidden = true;
        getElement("mediaEditorSharePanel").hidden = true;
    });
    addListener("refreshEditorProjects", "click", loadMediaEditorProjects);
    addListener("saveEditorProject", "click", async event => {
        const button = event.currentTarget;
        button.disabled = true;
        try { await saveMediaEditorProject(); }
        catch (error) { setText("editorProjectStatus", error.message); }
        finally { button.disabled = !editorSourceMediaId || editorMediaType !== "image"; }
    });
    addListener("saveVideoProject", "click", async event => {
        const button = event.currentTarget;
        button.disabled = true;
        try { await saveMediaEditorProject(); }
        catch (error) { setText("editorVideoStatus", error.message); }
        finally { button.disabled = !editorSourceMediaId || editorMediaType !== "video"; }
    });
    addListener("openEditorProject", "click", async () => {
        const projectId = getElement("editorProjectSelect").value;
        if (!projectId) { setText("editorProjectStatus", "Choose a saved project first."); return; }
        try {
            const result = await getJSON(`/api/media/editor-projects/${encodeURIComponent(projectId)}`);
            const project = result.project;
            editorProjectId = project.id;
            editorSourceMediaId = project.source_media_id;
            editorOutputMediaId = project.output_media_id;
            editorMediaType = project.media_type;
            syncEditorDraftButton();
            setValue("editorProjectTitle", project.title);
            if (project.media_type === "image") {
                setEditorMode("image");
                await loadEditorImage(project.source_media_id, project.edit_state, project.title);
                editorOutputMediaId = project.output_media_id;
            } else {
                setEditorMode("video");
                editorVideo.src = `/api/media/${encodeURIComponent(project.source_media_id)}`;
                editorVideo.hidden = false;
                getElement("trimEditorVideo").disabled = false;
                getElement("saveVideoProject").disabled = false;
                getElement("splitEditorVideo").disabled = false;
                getElement("processEditorVideo").disabled = false;
                getElement("removeEditorVideo").disabled = false;
                getElement("arrangeEditorVideo").disabled = false;
                editorVideoClips = [{
                    id: project.source_media_id,
                    name: project.title || "Saved clip",
                    url: `/api/media/${encodeURIComponent(project.source_media_id)}`,
                }];
                renderEditorVideoClips();
                getElement("splitEditorVideo").disabled = false;
                getElement("processEditorVideo").disabled = false;
                getElement("removeEditorVideo").disabled = false;
                getElement("arrangeEditorVideo").disabled = false;
                editorVideoClips = [{
                    id: upload.media.id,
                    name: file.name,
                    url: upload.media.url,
                }];
                renderEditorVideoClips();
                getElement("splitEditorVideo").disabled = false;
                getElement("processEditorVideo").disabled = false;
                getElement("removeEditorVideo").disabled = false;
                getElement("arrangeEditorVideo").disabled = false;
                editorVideoClips = [{
                    id: project.source_media_id,
                    name: project.title || "Saved clip",
                    url: `/api/media/${encodeURIComponent(project.source_media_id)}`,
                }];
                renderEditorVideoClips();
                setValue("editorVideoStart", project.edit_state.start_seconds ?? 0);
                setValue("editorVideoEnd", project.edit_state.end_seconds ?? "");
                setEditorVideoStatus(project.output_media_id
                    ? "Project opened. The source remains unchanged; a trimmed MP4 export is saved separately."
                    : "Project opened. Choose a trim range and export a copy.", project.output_media_id);
            }
            setText("editorProjectStatus", "Project opened.");
        } catch (error) {
            setText("editorProjectStatus", `Could not open project: ${error.message}`);
        }
    });

    addListener("editorImageFile", "change", async event => {
        const file = event.currentTarget.files?.[0];
        if (!file) return;
        if (!["image/jpeg", "image/png", "image/webp", "image/gif"].includes(file.type)) {
            setText("editorImageStatus", "Choose a JPEG, PNG, WebP, or GIF image.");
            event.currentTarget.value = "";
            return;
        }
        try {
            setText("editorImageStatus", "Uploading the original image to the private media library…");
            const upload = await uploadEditorMedia(file);
            editorProjectId = null;
            editorOutputMediaId = null;
            setValue("editorProjectTitle", file.name.replace(/\.[^.]+$/, ""));
            await loadEditorImage(upload.media.id);
            await loadMediaEditorProjects();
        } catch (error) {
            setText("editorImageStatus", error.message);
        }
    });

    ["brightness", "contrast", "saturation"].forEach(name => {
        const id = `editor${name[0].toUpperCase()}${name.slice(1)}`;
        addListener(id, "input", event => changeEditorImageState({ [name]: Number(event.currentTarget.value) }, name));
        addListener(id, "change", () => { lastEditorImageField = null; });
    });
    addListener("editorFilterPreset", "change", event => {
        changeEditorImageState({ filter_preset: event.currentTarget.value }, "filter_preset");
    });
    addListener("editorAspectPreset", "change", event => {
        changeEditorImageState({ aspect_preset: event.currentTarget.value }, "aspect_preset");
    });
    addListener("editorResizeWidth", "change", event => {
        changeEditorImageState({ resize_width: Number(event.currentTarget.value || 0) }, "resize_width");
    });
    addListener("editorResizeHeight", "change", event => {
        changeEditorImageState({ resize_height: Number(event.currentTarget.value || 0) }, "resize_height");
    });
    addListener("editorWatermarkText", "input", event => {
        changeEditorImageState({ watermark_text: event.currentTarget.value.slice(0, 120) }, "watermark_text");
    });
    addListener("generateEditorImage", "click", async event => {
        const button = event.currentTarget;
        button.disabled = true;
        setText("editorAIStatus", "Checking the configured local image API…");
        try {
            const result = await getJSON("/api/media/ai-image", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ prompt: getElement("editorAIPrompt").value }),
            });
            await loadEditorImage(result.media.id, {}, "AI generated image");
            setEditorMode("image");
            setText("editorAIStatus", "Image generated by the local image service and opened in the editor.");
            generatedPosterMediaId = result.media.id;
            getElement("useGeneratedImageInPoster").hidden = false;
            getElement("useGeneratedImageAsPosterBackground").hidden = false;
        } catch (error) {
            setText("editorAIStatus", error.message);
        } finally {
            button.disabled = false;
        }
    });
    addListener("addEditorShape", "click", () => {
        if (!editorImageState) return;
        const shape = {
            type: getElement("editorShapeType").value,
            color: getElement("editorShapeColor").value,
            x: Number(getElement("editorShapeX").value),
            y: Number(getElement("editorShapeY").value),
            width: Number(getElement("editorShapeWidth").value),
            height: Number(getElement("editorShapeHeight").value),
        };
        const shapes = [...(editorImageState.shapes || []), shape];
        changeEditorImageState({ shapes }, "shapes");
    });
    addListener("clearEditorShapes", "click", () => {
        if (editorImageState) changeEditorImageState({ shapes: [] }, "shapes");
    });
    addListener("editorOverlayText", "input", event => {
        changeEditorImageState({ overlay_text: event.currentTarget.value.slice(0, 120) }, "overlay_text");
    });
    addListener("editorOverlayText", "change", () => { lastEditorImageField = null; });
    addListener("editorOverlayColor", "input", event => {
        changeEditorImageState({ overlay_color: event.currentTarget.value }, "overlay_color");
    });
    addListener("editorOverlayColor", "change", () => { lastEditorImageField = null; });
    ["X", "Y"].forEach(axis => {
        const field = `overlay_${axis.toLowerCase()}`;
        addListener(`editorOverlay${axis}`, "input", event => {
            changeEditorImageState({ [field]: Number(event.currentTarget.value) }, field);
        });
        addListener(`editorOverlay${axis}`, "change", () => { lastEditorImageField = null; });
    });
    addListener("editorBackgroundColor", "input", event => {
        changeEditorImageState({ background_color: event.currentTarget.value }, "background_color");
    });
    addListener("useEditorBackground", "click", () => {
        if (editorImageState) {
            changeEditorImageState({
                background_color: getElement("editorBackgroundColor").value || "#ffffff"
            }, "background_color");
        }
    });
    addListener("clearEditorBackground", "click", () => {
        if (editorImageState) changeEditorImageState({ background_color: "" }, "background_color");
    });
    addListener("removeEditorBackground", "click", async event => {
        const button = event.currentTarget;
        if (!editorSourceMediaId || !editorImageState) return;
        button.disabled = true;
        setText("editorImageStatus", "Removing the background with the local U2-Net model…");
        try {
            const result = await getJSON(`/api/media/${encodeURIComponent(editorSourceMediaId)}/remove-background`, {
                method: "POST"
            });
            editorOutputMediaId = null;
            await loadEditorImage(
                result.media.id,
                { ...editorImageState, background_color: "" },
                getElement("editorProjectTitle").value
            );
            await saveMediaEditorProject();
            setText("editorImageStatus", "Background removed. The original image remains unchanged; the transparent PNG is saved separately.");
        } catch (error) {
            setText("editorImageStatus", `Background removal failed: ${error.message}`);
        } finally {
            button.disabled = !editorSourceMediaId;
        }
    });
    addListener("rotateEditorImage", "click", () => {
        if (editorImageState) changeEditorImageState({ rotation: (editorImageState.rotation + 90) % 360 });
    });
    addListener("flipEditorImage", "click", () => {
        if (editorImageState) changeEditorImageState({ flip_x: !editorImageState.flip_x });
    });
    addListener("applyEditorCrop", "click", () => {
        if (!editorSourceImage) return;
        const crop = {
            crop_x: Number(getElement("editorCropX").value),
            crop_y: Number(getElement("editorCropY").value),
            crop_width: Number(getElement("editorCropWidth").value),
            crop_height: Number(getElement("editorCropHeight").value)
        };
        if (Object.values(crop).some(value => !Number.isInteger(value)) ||
            crop.crop_x < 0 || crop.crop_y < 0 || crop.crop_width < 1 || crop.crop_height < 1 ||
            crop.crop_x + crop.crop_width > editorSourceImage.naturalWidth ||
            crop.crop_y + crop.crop_height > editorSourceImage.naturalHeight) {
            setText("editorImageStatus", "Crop dimensions must be whole pixels inside the original image.");
            return;
        }
        changeEditorImageState(crop);
    });
    addListener("resetEditorImage", "click", () => {
        if (editorSourceImage) changeEditorImageState(defaultEditorImageState());
    });
    addListener("undoEditorImage", "click", () => {
        if (!editorImageUndo.length || !editorImageState) return;
        editorImageRedo.push(JSON.parse(JSON.stringify(editorImageState)));
        editorImageState = editorImageUndo.pop();
        lastEditorImageField = null;
        syncEditorImageControls();
        renderEditorImage();
    });
    addListener("redoEditorImage", "click", () => {
        if (!editorImageRedo.length || !editorImageState) return;
        editorImageUndo.push(JSON.parse(JSON.stringify(editorImageState)));
        editorImageState = editorImageRedo.pop();
        lastEditorImageField = null;
        syncEditorImageControls();
        renderEditorImage();
    });

    addListener("exportEditorImage", "click", async event => {
        const button = event.currentTarget;
        if (!editorCanvas || !editorSourceMediaId) return;
        button.disabled = true;
        try {
            const mimeType = getElement("editorExportFormat").value;
            let exportCanvas = editorCanvas;
            if (mimeType === "image/jpeg") {
                exportCanvas = document.createElement("canvas");
                exportCanvas.width = editorCanvas.width;
                exportCanvas.height = editorCanvas.height;
                const exportContext = exportCanvas.getContext("2d");
                exportContext.fillStyle = "#fff";
                exportContext.fillRect(0, 0, exportCanvas.width, exportCanvas.height);
                exportContext.drawImage(editorCanvas, 0, 0);
            }
            const blob = await new Promise((resolve, reject) => {
                exportCanvas.toBlob(value => value ? resolve(value) : reject(new Error("The image could not be exported.")), mimeType, 0.92);
            });
            const extension = mimeType.split("/")[1].replace("jpeg", "jpg");
            const filename = `${getElement("editorProjectTitle").value.trim() || "edited-image"}.${extension}`;
            const exportFile = new File([blob], filename, { type: mimeType });
            const upload = await uploadEditorMedia(exportFile);
            editorOutputMediaId = upload.media.id;
            await saveMediaEditorProject();
            const downloadUrl = URL.createObjectURL(blob);
            const anchor = document.createElement("a");
            anchor.href = downloadUrl;
            anchor.download = filename;
            anchor.click();
            setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
            setText("editorImageStatus", "Image exported, downloaded, and saved as a private media version.");
        } catch (error) {
            setText("editorImageStatus", `Image export failed: ${error.message}`);
        } finally {
            button.disabled = !editorSourceMediaId;
        }
    });

    editorVideo?.addEventListener("loadedmetadata", () => {
        const end = getElement("editorVideoEnd");
        if (end && !end.value) end.value = editorVideo.duration.toFixed(1);
        const trim = getElement("trimEditorVideo");
        if (trim) trim.disabled = !editorSourceMediaId;
    });
    addListener("editorVideoFile", "change", async event => {
        const file = event.currentTarget.files?.[0];
        if (!file) return;
        if (!["video/mp4", "video/quicktime", "video/webm"].includes(file.type)) {
            setText("editorVideoStatus", "Choose an MP4, MOV, or WebM video.");
            event.currentTarget.value = "";
            return;
        }
        try {
            setText("editorVideoStatus", "Uploading the source video to the private media library…");
            const upload = await uploadEditorMedia(file);
            editorProjectId = null;
            editorMediaType = "video";
            editorSourceMediaId = upload.media.id;
            editorOutputMediaId = null;
            syncEditorDraftButton();
            setValue("editorProjectTitle", file.name.replace(/\.[^.]+$/, ""));
            editorVideo.src = upload.media.url;
            editorVideo.hidden = false;
            getElement("trimEditorVideo").disabled = false;
            getElement("saveVideoProject").disabled = false;
            getElement("splitEditorVideo").disabled = false;
            getElement("processEditorVideo").disabled = false;
            getElement("removeEditorVideo").disabled = false;
            getElement("arrangeEditorVideo").disabled = false;
            editorVideoClips = [{
                id: upload.media.id,
                name: file.name,
                url: upload.media.url,
            }];
            renderEditorVideoClips();
            setText("editorVideoStatus", "Video uploaded. Preview it and choose a trim range.");
            setEditorMode("video");
            await loadMediaEditorProjects();
        } catch (error) {
            setText("editorVideoStatus", error.message);
        }
    });
    addListener("splitEditorVideo", "click", async event => {
        const button = event.currentTarget;
        if (!editorSourceMediaId) return;
        const splitAt = Number(getElement("editorVideoSplitAt").value);
        if (!Number.isFinite(splitAt) || splitAt <= 0) {
            setEditorVideoStatus("Enter a split time inside the video.");
            return;
        }
        button.disabled = true;
        setEditorVideoStatus("Splitting the video with FFmpeg…");
        try {
            const result = await getJSON(`/api/media/${encodeURIComponent(editorSourceMediaId)}/process`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ operation: "split", split_at: splitAt }),
            });
            editorVideoClips = (result.clips || []).map(clip => ({
                id: clip.id,
                name: clip.name,
                url: `/api/media/${encodeURIComponent(clip.id)}`,
            }));
            renderEditorVideoClips();
            if (editorVideoClips.length) {
                editorSourceMediaId = editorVideoClips[0].id;
                editorVideo.src = editorVideoClips[0].url;
                editorVideo.hidden = false;
            }
            setEditorVideoStatus("Video split into two real MP4 clips.");
        } catch (error) {
            setEditorVideoStatus(`Video split failed: ${error.message}`);
        } finally {
            button.disabled = !editorSourceMediaId;
        }
    });

    addListener("processEditorVideo", "click", async event => {
        const button = event.currentTarget;
        if (!editorSourceMediaId) return;
        button.disabled = true;
        setEditorVideoStatus("Applying aspect, subtitle, and audio changes with FFmpeg…");
        try {
            const result = await getJSON(`/api/media/${encodeURIComponent(editorSourceMediaId)}/process`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    operation: "transform",
                    aspect: getElement("editorVideoAspect").value,
                    volume: Number(getElement("editorVideoVolume").value),
                    subtitle: getElement("editorVideoSubtitle").value,
                }),
            });
            editorOutputMediaId = result.media.id;
            editorVideo.src = result.media.url;
            editorVideo.hidden = false;
            await saveMediaEditorProject();
            setEditorVideoStatus("Video processed and saved as a private MP4.", result.media.id);
        } catch (error) {
            setEditorVideoStatus(`Video processing failed: ${error.message}`);
        } finally {
            button.disabled = !editorSourceMediaId;
        }
    });

    function renderEditorBGMSuggestions() {
        const container = getElement("editorBGMSuggestions");
        if (!container) return;
        const mood = getElement("editorBGMMood")?.value || "corporate";
        const queries = {
            corporate: "royalty free corporate background music",
            energetic: "royalty free energetic upbeat background music",
            calm: "royalty free calm ambient background music",
            cinematic: "royalty free cinematic background music",
            product: "royalty free product showcase background music",
        };
        container.replaceChildren();
        const link = document.createElement("a");
        link.className = "secondary-btn";
        link.target = "_blank";
        link.rel = "noopener";
        link.href = `https://www.youtube.com/results?search_query=${encodeURIComponent(queries[mood])}`;
        link.textContent = "Open AI-recommended BGM search";
        container.appendChild(link);
    }

    addListener("editorBGMMood", "change", renderEditorBGMSuggestions);
    renderEditorBGMSuggestions();

    addListener("editorBGMFile", "change", async event => {
        const file = event.currentTarget.files?.[0];
        if (!file) return;
        try {
            setText("editorBGMStatus", "Uploading BGM to the private media library…");
            const upload = await uploadEditorMedia(file);
            editorBGMAudioId = upload.media.id;
            getElement("addEditorBGM").disabled = false;
            setText("editorBGMStatus", "BGM uploaded. Add it to the current video.");
        } catch (error) {
            setText("editorBGMStatus", error.message);
        }
    });

    addListener("fetchEditorBGMLink", "click", async event => {
        const button = event.currentTarget;
        const url = getElement("editorBGMLink").value.trim();
        if (!url) {
            setText("editorBGMStatus", "Paste a direct audio or YouTube link.");
            return;
        }
        button.disabled = true;
        setText("editorBGMStatus", "Importing and detecting BGM from the link…");
        try {
            const result = await getJSON("/api/media/bgm/import", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ url }),
            });
            editorBGMAudioId = result.media.id;
            getElement("addEditorBGM").disabled = false;
            setText("editorBGMStatus", "BGM link imported. Add it to the current video.");
        } catch (error) {
            setText("editorBGMStatus", error.message);
        } finally {
            button.disabled = false;
        }
    });

    addListener("addEditorBGM", "click", async event => {
        const button = event.currentTarget;
        if (!editorSourceMediaId || !editorBGMAudioId) return;
        button.disabled = true;
        setText("editorBGMStatus", "Merging uploaded BGM with the video…");
        try {
            const result = await getJSON(`/api/media/${encodeURIComponent(editorSourceMediaId)}/process`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    operation: "bgm",
                    audio_media_id: editorBGMAudioId,
                    volume: 35,
                }),
            });
            editorOutputMediaId = result.media.id;
            editorSourceMediaId = result.media.id;
            editorVideo.src = result.media.url;
            await saveMediaEditorProject();
            setEditorVideoStatus("Background music added and exported as a private MP4.", result.media.id);
            setText("editorBGMStatus", "BGM successfully merged into the video.");
        } catch (error) {
            setText("editorBGMStatus", `BGM merge failed: ${error.message}`);
        } finally {
            button.disabled = !editorBGMAudioId;
        }
    });

    addListener("arrangeEditorVideo", "click", async event => {
        const button = event.currentTarget;
        if (editorVideoClips.length < 1) return;
        button.disabled = true;
        setEditorVideoStatus("Arranging clips and exporting with FFmpeg…");
        try {
            const result = await getJSON(`/api/media/${encodeURIComponent(editorVideoClips[0].id)}/process`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    operation: "arrange",
                    media_ids: editorVideoClips.map(clip => clip.id),
                }),
            });
            editorOutputMediaId = result.media.id;
            editorVideo.src = result.media.url;
            await saveMediaEditorProject();
            setEditorVideoStatus("Arranged MP4 exported and saved.", result.media.id);
        } catch (error) {
            setEditorVideoStatus(`Clip arrangement failed: ${error.message}`);
        } finally {
            button.disabled = editorVideoClips.length < 1;
        }
    });

    addListener("removeEditorVideo", "click", () => {
        const currentIndex = editorVideoClips.findIndex(clip => clip.id === editorSourceMediaId);
        if (currentIndex < 0) {
            setEditorVideoStatus("Upload or split a clip before removing it.");
            return;
        }
        editorVideoClips.splice(currentIndex, 1);
        renderEditorVideoClips();
        if (editorVideoClips.length) {
            editorSourceMediaId = editorVideoClips[0].id;
            editorVideo.src = editorVideoClips[0].url;
            setEditorVideoStatus("Removed one clip. Remaining clips stay in the timeline.");
        } else {
            editorSourceMediaId = null;
            editorVideo.hidden = true;
            setEditorVideoStatus("All split clips were removed.");
        }
    });

    addListener("trimEditorVideo", "click", async event => {
        const button = event.currentTarget;
        if (!editorSourceMediaId) return;
        button.disabled = true;
        setText("editorVideoStatus", "Trimming video with FFmpeg…");
        try {
            const result = await getJSON(`/api/media/${encodeURIComponent(editorSourceMediaId)}/trim`, {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    start_seconds: Number(getElement("editorVideoStart").value),
                    end_seconds: Number(getElement("editorVideoEnd").value)
                })
            });
            editorOutputMediaId = result.media.id;
            await saveMediaEditorProject();
            setEditorVideoStatus("Trimmed MP4 exported and saved as a private media version.", editorOutputMediaId);
            editorSourceMediaId = result.media.id;
            editorVideoClips = [{
                id: result.media.id,
                name: "Trimmed MP4",
                url: result.media.url,
            }];
            renderEditorVideoClips();
            getElement("splitEditorVideo").disabled = false;
            getElement("processEditorVideo").disabled = false;
            getElement("removeEditorVideo").disabled = false;
            getElement("arrangeEditorVideo").disabled = false;
        } catch (error) {
            setText("editorVideoStatus", `Video trimming failed: ${error.message}`);
        } finally {
            button.disabled = !editorSourceMediaId;
        }
    });
    addListener("createEditorDrafts", "click", async event => {
        const button = event.currentTarget;
        const platforms = Array.from(document.querySelectorAll(".editorPlatform:checked"))
            .map(input => input.value);
        const caption = getElement("editorSocialCaption").value.trim();
        const mediaId = editorOutputMediaId || editorSourceMediaId;
        if (!mediaId) {
            setText("editorDraftStatus", "Upload and edit an image or video first.");
            return;
        }
        if (!platforms.length) {
            setText("editorDraftStatus", "Choose at least one social platform.");
            return;
        }
        if (!caption) {
            setText("editorDraftStatus", "Enter a caption before creating platform drafts.");
            return;
        }
        button.disabled = true;
        const drafts = [];
        const published = [];
        const scheduled = [];
        const pendingApproval = [];
        const failures = [];
        try {
            const result = await getJSON("/api/content/drafts", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    title: getElement("editorProjectTitle").value.trim() || "Edited media post",
                    content_type: "social media post",
                    platforms,
                    content: caption,
                    media_ids: [mediaId]
                })
            });
            drafts.push(...(result.drafts || []));
            for (const draft of drafts) {
                try {
                    const submitted = await getJSON(`/api/content/drafts/${draft.id}/submit`, { method: "POST" });
                    if (submitted.status === "pending_approval") {
                        pendingApproval.push(draft.platform);
                    } else if (submitted.status === "scheduled") {
                        scheduled.push(draft.platform);
                    } else {
                        for (const job of submitted.publishing_jobs || []) {
                            if (job.status === "PUBLISHED") published.push(job.platform);
                            else failures.push(`${job.platform}: ${job.error || "publishing failed"}`);
                        }
                    }
                } catch (error) {
                    failures.push(`${draft.platform}: ${error.message}`);
                }
            }
            const parts = [];
            if (published.length) parts.push(`Published: ${published.join(", ")}`);
            if (scheduled.length) parts.push(`Scheduled: ${scheduled.join(", ")}`);
            if (pendingApproval.length) parts.push(`Awaiting approval: ${pendingApproval.join(", ")}`);
            if (failures.length) parts.push(`Failed: ${failures.join("; ")}`);
            const message = parts.length
                ? parts.join(". ") + "."
                : "No platform drafts were submitted.";
            setText("editorDraftStatus", message);
            showToast(message, failures.length ? "error" : "success");
        } catch (error) {
            const message = drafts.length
                ? `Drafts were created, but submission did not finish: ${error.message}`
                : `Could not create platform drafts: ${error.message}`;
            setText("editorDraftStatus", message);
            showToast(message, "error");
        } finally {
            button.disabled = !editorSourceMediaId;
        }
    });


    // ==========================================
    // CONTENT APPROVAL
    // ==========================================

    // ==========================================
    // DIRECT PUBLISHING STATUS
    // ==========================================

    addListener("publishContentBtn", "click", () => {
        const button = getElement("publishContentBtn");
        const draftFields = Array.from(document.querySelectorAll(".draft-content"));
        const items = draftFields.map(field => ({ id: field.dataset.draftId, content: field.value.trim() }));
        if (items.some(item => !item.id || !item.content)) {
            setText("publishStatus", "A generated draft is missing its saved record. Generate it again before submitting.");
            return;
        }
        button.disabled = true;
        button.textContent = "Publishing…";
        const results = [];
        const pendingApproval = [];
        const failures = [];
        (async () => {
            try {
                for (const item of items) {
                    await getJSON(`/api/content/drafts/${item.id}`, {
                        method: "PATCH",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ content: item.content })
                    });
                    const submitted = await getJSON(`/api/content/drafts/${item.id}/submit`, { method: "POST" });
                    if (submitted.status === "pending_approval") {
                        pendingApproval.push(item.id);
                        continue;
                    }
                    if (submitted.status === "scheduled") {
                        results.push(`draft ${item.id}: scheduled`);
                        continue;
                    }
                    for (const job of submitted.publishing_jobs || []) {
                        if (job.status === "PUBLISHED") results.push(`${job.platform}: published`);
                        else failures.push(`${job.platform}: ${job.error || "publishing failed"}`);
                    }
                }
                const parts = [];
                if (results.length) parts.push(`Published: ${results.join(", ")}`);
                if (pendingApproval.length) parts.push(`Awaiting approval: ${pendingApproval.join(", ")}`);
                if (failures.length) parts.push(`Failed: ${failures.join("; ")}`);
                const message = parts.length
                    ? parts.join(". ") + "."
                    : "No drafts were submitted.";
                setText("publishStatus", message);
                showToast(message, failures.length ? "error" : "success");
            } catch (error) {
                setText("publishStatus", error.message || "Unable to publish or schedule drafts.");
                showToast(error.message || "Unable to publish or schedule drafts.", "error");
            } finally {
                button.disabled = false;
                button.textContent = "Publish / Schedule";
            }
        })();
    });


    // ==========================================
    // 11. CONTENT CALENDAR
    // ==========================================

    const calendarForm = getElement("calendarForm");
    const calendarList = getElement("calendarList");

    if (calendarForm && calendarList) {

        calendarForm.addEventListener("submit", async event => {

            event.preventDefault();

            const title =
                getElement("calendarTitle")?.value.trim() || "";

            const date =
                getElement("calendarDate")?.value || "";
            const time =
                getElement("calendarTime")?.value || "09:00";

            const platform =
                getElement("calendarPlatform")?.value || "";

            if (!title || !date) return;

            const emptyMessage =
                calendarList.querySelector(".empty-message");

            if (emptyMessage) {
                emptyMessage.remove();
            }

            try {
                await getJSON("/api/calendar/posts", {
                    method: "POST",
                    headers: {"Content-Type": "application/json"},
                    body: JSON.stringify({
                        title,
                        platform,
                        scheduled_at: new Date(`${date}T${time}:00`).toISOString()
                    })
                });

                await loadCalendarPosts();
                calendarForm.reset();
            } catch (error) {
                console.error("Unable to save scheduled post:", error);
                showToast(error.message, "error");
            }
        });
    }

    async function loadCalendarPosts() {
        if (!calendarList) return;

        try {
            const data = await getJSON("/api/calendar/posts");
            calendarList.replaceChildren();

            if (!data.posts || data.posts.length === 0) {
                const row = document.createElement("tr");
                const cell = document.createElement("td");
                cell.colSpan = 5;
                cell.className = "empty-message";
                cell.textContent = "No scheduled content yet.";
                row.appendChild(cell);
                calendarList.appendChild(row);
                return;
            }
            data.posts.forEach(post => {
                const row = document.createElement("tr");
                addTableCell(row, post.title);
                addTableCell(row, post.platform);
                const date = new Date(post.scheduled_at);
                addTableCell(row, Number.isNaN(date.getTime()) ? post.scheduled_at : date.toLocaleString());
                addTableCell(row, post.status.replaceAll("_", " "));
                const actions = document.createElement("td");
                actions.className = "calendar-actions";
                if (post.status !== "published") {
                    const publish = document.createElement("button");
                    publish.type = "button";
                    publish.className = "primary-btn";
                    publish.textContent = "Publish now";
                    publish.addEventListener("click", async () => {
                        publish.disabled = true;
                        try {
                            await getJSON(`/api/calendar/posts/${post.id}/publish`, { method: "POST" });
                            await loadCalendarPosts();
                        } catch (error) {
                            showToast(error.message, "error");
                            publish.disabled = false;
                        }
                    });
                    actions.appendChild(publish);

                    const remove = document.createElement("button");
                    remove.type = "button";
                    remove.className = "secondary-btn";
                    remove.textContent = "Remove";
                    remove.addEventListener("click", async () => {
                        remove.disabled = true;
                        try {
                            await getJSON(`/api/calendar/posts/${post.id}`, { method: "DELETE" });
                            await loadCalendarPosts();
                        } catch (error) {
                            showToast(error.message, "error");
                            remove.disabled = false;
                        }
                    });
                    actions.appendChild(remove);
                }
                row.appendChild(actions);
                calendarList.appendChild(row);
            });
        } catch (error) {
            console.error("Unable to load calendar:", error);
        }
    }


    // ==========================================
    // 12. AI GROWTH ADVISOR
    // ==========================================

    addListener("growthForm", "submit", event => {

        event.preventDefault();

        const goal =
            getElement("growthGoal")?.value.trim() || "";

        if (!goal) return;

        const opened = showPage("assistant");

        if (!opened || !chatInput) return;

        chatInput.value =
            `Help me create a business growth plan for this goal: ${goal}`;

        chatInput.style.height = "auto";

        chatInput.style.height =
            `${Math.min(chatInput.scrollHeight, 150)}px`;

        chatInput.focus();
    });


    // ==========================================
    // 14. ACCOUNT SETTINGS
    // ==========================================

    addListener("settingsForm", "submit", async event => {

        event.preventDefault();
        const button = event.currentTarget.querySelector('[type="submit"]');
        button.disabled = true;
        try {
            const result = await getJSON("/api/profile", {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ full_name: getElement("settingsFullName").value.trim() })
            });
            setText("settingsMessage", result.message);
            setText("settingsName", result.full_name);
            setText("userName", result.full_name);
            setText("welcomeName", result.full_name);
        } catch (error) {
            setText("settingsMessage", error.message);
        } finally {
            button.disabled = false;
        }
    });


    // ==========================================
    // 15. LOGOUT
    // ==========================================

    addListener("logoutBtn", "click", async () => {

        const confirmed = await confirmDialog({
            title: "Log out?",
            message: "Are you sure you want to log out?",
            confirmText: "Log out",
            tone: "primary",
        });

        if (!confirmed) return;

        try {

            const data = await getJSON("/api/auth/logout", {
                method: "POST"
            });

            if (data.success) {
                window.location.replace("/login.html");
                return;
            }

            showToast(data.message || "Unable to log out. Please try again.", "error");

        } catch (error) {

            console.error("Logout error:", error);

            showToast(error.message || "Could not contact the server.", "error");
        }
    });


    // ==========================================
    // 16. START DASHBOARD
    // ==========================================

    // Authentication must finish before any dashboard
    // page becomes visible.
    loadUser();

});
