// ======================================
// HELPER: READ SERVER RESPONSE
// ======================================

async function readApiResponse(response) {
    try {
        return await response.json();
    } catch (error) {
        return {
            success: false,
            message: "The server returned an invalid response."
        };
    }
}


// ======================================
// 1. SIGNUP FORM
// ======================================

const signupForm = document.getElementById("signupForm");

if (signupForm) {

    signupForm.addEventListener("submit", async function (event) {

        event.preventDefault();

        const companyName = document.getElementById("companyName").value.trim();
        const email = document.getElementById("signupEmail").value.trim().toLowerCase();
        const password = document.getElementById("signupPassword").value;
        const confirmPassword = document.getElementById("confirmPassword").value;

        const message = document.getElementById("signupMessage");
        const button = signupForm.querySelector('button[type="submit"]');

        message.textContent = "";

        if (!companyName) {
            message.textContent = "Please enter your company name.";
            return;
        }

        if (password.length < 8) {
            message.textContent = "Password must contain at least 8 characters.";
            return;
        }

        if (password !== confirmPassword) {
            message.textContent = "Passwords do not match.";
            return;
        }

        button.disabled = true;
        button.textContent = "Sending verification code...";

        try {

            const response = await fetch("/api/auth/register", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                credentials: "same-origin",
                body: JSON.stringify({
                    company_name: companyName,
                    email: email,
                    password: password,
                    confirm_password: confirmPassword
                })
            });

            const result = await readApiResponse(response);

            message.textContent = result.message || "Registration request completed.";

            if (response.ok && result.success) {

                sessionStorage.setItem("verificationEmail", email);

                window.location.href = "/verify-otp";
                return;

            }

        } catch (error) {

            message.textContent = "Unable to connect to the server.";
            console.error("Signup error:", error);

        } finally {

            button.disabled = false;
            button.textContent = "Create account";

        }

    });

}


// ======================================
// 2. OTP VERIFICATION
// ======================================

const otpForm = document.getElementById("otpForm");

if (otpForm) {

    otpForm.addEventListener("submit", async function (event) {

        event.preventDefault();

        const email = sessionStorage.getItem("verificationEmail");
        const otp = document.getElementById("otpCode").value.trim();

        const message = document.getElementById("otpMessage");
        const button = otpForm.querySelector('button[type="submit"]');

        message.textContent = "";

        if (!email) {
            message.textContent = "Signup information not found. Please register again.";
            return;
        }

        if (otp.length !== 6) {
            message.textContent = "Please enter all six digits.";
            return;
        }

        button.disabled = true;
        button.textContent = "Verifying...";

        try {

            const response = await fetch("/api/auth/verify-otp", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                credentials: "same-origin",
                body: JSON.stringify({
                    email: email,
                    otp: otp
                })
            });

            const result = await readApiResponse(response);

            message.textContent = result.message || "Verification request completed.";

            if (response.ok && result.success) {

                // Email verification is complete.
                // Do not send the user directly into the dashboard.
                // The backend must keep the account pending approval.

                sessionStorage.removeItem("verificationEmail");

                window.location.href = "/approval-pending.html";
                return;

            }

        } catch (error) {

            message.textContent = "Unable to connect to the server.";
            console.error("OTP verification error:", error);

        } finally {

            button.disabled = false;
            button.textContent = "Verify email";

        }

    });


    // ----------------------------------
    // RESEND SIGNUP OTP
    // ----------------------------------

    const resendButton = document.getElementById("resendOtp");

    if (resendButton) {

        resendButton.addEventListener("click", async function () {

            const email = sessionStorage.getItem("verificationEmail");
            const message = document.getElementById("otpMessage");

            if (!email) {
                message.textContent = "Signup information not found. Please register again.";
                return;
            }

            resendButton.disabled = true;
            message.textContent = "Requesting a new code...";

            try {

                const response = await fetch("/api/auth/resend-otp", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    credentials: "same-origin",
                    body: JSON.stringify({
                        email: email
                    })
                });

                const result = await readApiResponse(response);

                message.textContent = result.message || "Resend request completed.";

            } catch (error) {

                message.textContent = "Unable to connect to the server.";
                console.error("Resend OTP error:", error);

            } finally {

                resendButton.disabled = false;

            }

        });

    }

}


// ======================================
// 3. LOGIN FORM
// ======================================

const loginForm = document.getElementById("loginForm");

if (loginForm) {

    loginForm.addEventListener("submit", async function (event) {

        event.preventDefault();

        const email = document.getElementById("loginEmail").value.trim().toLowerCase();
        const password = document.getElementById("loginPassword").value;

        const rememberElement = document.getElementById("rememberMe");
        const remember = rememberElement ? rememberElement.checked : false;

        const message = document.getElementById("loginMessage");
        const button = loginForm.querySelector('button[type="submit"]');

        button.disabled = true;
        button.textContent = "Signing in...";
        message.textContent = "";

        try {

            const response = await fetch("/api/auth/login", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                credentials: "same-origin",
                body: JSON.stringify({
                    email: email,
                    password: password,
                    remember: remember
                })
            });

            const result = await readApiResponse(response);

            message.textContent = result.message || "Login request completed.";

            if (response.ok && result.success) {

                window.location.href = "/app";
                return;

            }

        } catch (error) {

            message.textContent = "Unable to connect to the server.";
            console.error("Login error:", error);

        } finally {

            button.disabled = false;
            button.textContent = "Sign in";

        }

    });

}


// ======================================
// 4. OTP SIX-BOX INPUT BEHAVIOR
// ======================================

const otpDigits = document.querySelectorAll(".otp-digit");
const otpHiddenInput = document.getElementById("otpCode");

if (otpDigits.length > 0 && otpHiddenInput) {

    function updateOtpValue() {

        otpHiddenInput.value = Array.from(otpDigits)
            .map(input => input.value)
            .join("");

    }


    otpDigits.forEach((input, index) => {

        input.addEventListener("input", function () {

            this.value = this.value.replace(/[^0-9]/g, "").slice(-1);

            updateOtpValue();

            if (this.value && index < otpDigits.length - 1) {
                otpDigits[index + 1].focus();
            }

        });


        input.addEventListener("keydown", function (event) {

            if (event.key === "Backspace" && !this.value && index > 0) {
                otpDigits[index - 1].focus();
            }

            if (event.key === "ArrowLeft" && index > 0) {
                otpDigits[index - 1].focus();
            }

            if (event.key === "ArrowRight" && index < otpDigits.length - 1) {
                otpDigits[index + 1].focus();
            }

        });


        input.addEventListener("paste", function (event) {

            event.preventDefault();

            const pastedText = event.clipboardData
                .getData("text")
                .replace(/[^0-9]/g, "")
                .slice(0, otpDigits.length);

            otpDigits.forEach((digitInput, i) => {
                digitInput.value = pastedText[i] || "";
            });

            updateOtpValue();

            const nextEmpty = Array.from(otpDigits)
                .find(input => !input.value);

            if (nextEmpty) {
                nextEmpty.focus();
            } else {
                otpDigits[otpDigits.length - 1].focus();
            }

        });

    });

}


// ----------------------------------
// SHOW EMAIL ON OTP PAGE
// ----------------------------------

const emailDisplay = document.getElementById("verificationEmail");

if (emailDisplay) {

    const savedEmail = sessionStorage.getItem("verificationEmail");

    if (savedEmail) {
        emailDisplay.textContent = savedEmail;
    }

}


// ======================================
// 5. FORGOT PASSWORD
// ======================================

const forgotPasswordForm = document.getElementById("forgotPasswordForm");

if (forgotPasswordForm) {

    const emailStep = document.getElementById("emailStep");
    const otpStep = document.getElementById("otpStep");
    const passwordStep = document.getElementById("passwordStep");

    const emailInput = document.getElementById("resetEmail");
    const emailDisplay = document.getElementById("resetEmailDisplay");

    const emailMessage = document.getElementById("forgotPasswordMessage");
    const otpMessage = document.getElementById("resetOtpMessage");
    const passwordMessage = document.getElementById("newPasswordMessage");

    const emailButton = forgotPasswordForm.querySelector('button[type="submit"]');


    // ----------------------------------
    // STEP 1: SEND OTP TO EMAIL
    // ----------------------------------

    forgotPasswordForm.addEventListener("submit", async function (event) {

        event.preventDefault();

        const email = emailInput.value.trim().toLowerCase();

        emailButton.disabled = true;
        emailButton.textContent = "Sending code...";
        emailMessage.textContent = "";

        try {

            const response = await fetch("/api/auth/forgot-password", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                credentials: "same-origin",
                body: JSON.stringify({
                    email: email
                })
            });

            const result = await readApiResponse(response);

            emailMessage.textContent = result.message || "Request completed.";

            if (response.ok && result.success) {

                sessionStorage.setItem("resetEmail", email);

                emailDisplay.textContent = email;

                emailStep.hidden = true;
                otpStep.hidden = false;

                document.querySelector(".otp-digit")?.focus();

            }

        } catch (error) {

            emailMessage.textContent = "Unable to connect to the server.";
            console.error("Forgot password error:", error);

        } finally {

            emailButton.disabled = false;
            emailButton.textContent = "Send verification code";

        }

    });


    // ----------------------------------
    // STEP 2: VERIFY RESET OTP
    // ----------------------------------

    const resetOtpForm = document.getElementById("resetOtpForm");

    if (resetOtpForm) {

        resetOtpForm.addEventListener("submit", async function (event) {

            event.preventDefault();

            const email = sessionStorage.getItem("resetEmail");
            const otp = document.getElementById("otpCode").value.trim();

            const button = resetOtpForm.querySelector('button[type="submit"]');

            if (!email) {
                otpMessage.textContent = "Email information not found. Start again.";
                return;
            }

            if (otp.length !== 6) {
                otpMessage.textContent = "Please enter all six digits.";
                return;
            }

            button.disabled = true;
            button.textContent = "Verifying...";

            try {

                const response = await fetch("/api/auth/verify-password-reset-otp", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    credentials: "same-origin",
                    body: JSON.stringify({
                        email: email,
                        otp: otp
                    })
                });

                const result = await readApiResponse(response);

                otpMessage.textContent = result.message || "Verification completed.";

                if (response.ok && result.success) {

                    otpStep.hidden = true;
                    passwordStep.hidden = false;

                }

            } catch (error) {

                otpMessage.textContent = "Unable to connect to the server.";
                console.error("Reset OTP error:", error);

            } finally {

                button.disabled = false;
                button.textContent = "Verify code";

            }

        });

    }


    // ----------------------------------
    // RESEND PASSWORD RESET OTP
    // ----------------------------------

    const resendButton = document.getElementById("resendResetOtp");

    if (resendButton) {

        resendButton.addEventListener("click", async function () {

            const email = sessionStorage.getItem("resetEmail");

            if (!email) {
                otpMessage.textContent = "Email information not found.";
                return;
            }

            resendButton.disabled = true;
            otpMessage.textContent = "Requesting a new code...";

            try {

                const response = await fetch("/api/auth/resend-password-reset-otp", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    credentials: "same-origin",
                    body: JSON.stringify({
                        email: email
                    })
                });

                const result = await readApiResponse(response);

                otpMessage.textContent = result.message || "Request completed.";

            } catch (error) {

                otpMessage.textContent = "Unable to connect to the server.";
                console.error("Resend reset OTP error:", error);

            } finally {

                resendButton.disabled = false;

            }

        });

    }


    // ----------------------------------
    // STEP 3: SAVE NEW PASSWORD
    // ----------------------------------

    const newPasswordForm = document.getElementById("newPasswordForm");

    if (newPasswordForm) {

        newPasswordForm.addEventListener("submit", async function (event) {

            event.preventDefault();

            const password = document.getElementById("newPassword").value;
            const confirmPassword = document.getElementById("confirmNewPassword").value;

            const button = newPasswordForm.querySelector('button[type="submit"]');

            if (password.length < 8) {
                passwordMessage.textContent = "Password must contain at least 8 characters.";
                return;
            }

            if (password !== confirmPassword) {
                passwordMessage.textContent = "Passwords do not match.";
                return;
            }

            button.disabled = true;
            button.textContent = "Updating password...";
            passwordMessage.textContent = "";

            try {

                const response = await fetch("/api/auth/reset-password", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    credentials: "same-origin",
                    body: JSON.stringify({
                        password: password,
                        confirm_password: confirmPassword
                    })
                });

                const result = await readApiResponse(response);

                passwordMessage.textContent = result.message || "Password update completed.";

                if (response.ok && result.success) {

                    sessionStorage.removeItem("resetEmail");

                    setTimeout(function () {
                        window.location.href = "/login.html";
                    }, 1500);

                }

            } catch (error) {

                passwordMessage.textContent = "Unable to connect to the server.";
                console.error("Password reset error:", error);

            } finally {

                button.disabled = false;
                button.textContent = "Reset password";

            }

        });

    }

}
