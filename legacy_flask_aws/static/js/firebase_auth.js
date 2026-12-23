// firebase_auth.js - Real Firebase Phone Authentication (SMS OTP)
// Never uses fake OTPs: OTP is generated & checked directly by Firebase servers,
// and Flask verifies the signed Firebase ID token with firebase-admin.

document.addEventListener("DOMContentLoaded", function () {
    const phoneStep = document.getElementById("phoneStep");
    const otpStep = document.getElementById("otpStep");
    const countryCodeEl = document.getElementById("countryCode");
    const mobileInput = document.getElementById("mobileNumber");
    const otpInput = document.getElementById("otpCode");
    const otpSentText = document.getElementById("otpSentText");
    const sendOtpBtn = document.getElementById("sendOtpBtn");
    const verifyOtpBtn = document.getElementById("verifyOtpBtn");
    const changeNumberBtn = document.getElementById("changeNumberBtn");
    const statusBox = document.getElementById("statusBox");

    let confirmationResult = null;
    let recaptchaVerifier = null;

    function showStatus(message, type) {
        statusBox.textContent = message;
        statusBox.className = "status-box status-" + type;
        statusBox.style.display = "block";
    }

    function clearStatus() {
        statusBox.style.display = "none";
        statusBox.textContent = "";
    }

    function friendlyFirebaseError(error) {
        const code = error && error.code ? error.code : "";
        const map = {
            "auth/invalid-phone-number": "Please enter a valid mobile number with 10 digits.",
            "auth/missing-phone-number": "Please enter your mobile number first.",
            "auth/invalid-verification-code": "Incorrect OTP. Please check the SMS and try again.",
            "auth/code-expired": "This OTP has expired. Please request a new OTP.",
            "auth/too-many-requests": "Too many attempts. Please wait a few minutes before trying again.",
            "auth/captcha-check-failed": "reCAPTCHA verification failed. Refresh the page and try again.",
            "auth/unauthorized-domain": "Add this domain (localhost / 127.0.0.1) in Firebase Console -> Authentication -> Settings -> Authorized domains.",
            "auth/billing-not-enabled": "Real SMS OTP requires the Firebase Blaze plan (or configure test phone numbers in Firebase Console).",
            "auth/quota-exceeded": "Firebase SMS quota exceeded for today. Try again later or use a Firebase test phone number."
        };
        return map[code] || (error && error.message) || "Authentication failed. Please try again.";
    }

    // Stop cleanly if Firebase config has not been added to .env yet
    if (!window.FIREBASE_WEB_READY || typeof firebase === "undefined") {
        sendOtpBtn.disabled = true;
        showStatus(
            "Firebase is not configured yet. Add your Firebase Web App config to .env and restart Flask to enable real OTP login.",
            "info"
        );
        return;
    }

    try {
        if (!firebase.apps.length) {
            firebase.initializeApp(window.FIREBASE_CONFIG);
        }
        firebase.auth().useDeviceLanguage();
    } catch (err) {
        sendOtpBtn.disabled = true;
        showStatus("Could not initialize Firebase: " + friendlyFirebaseError(err), "error");
        return;
    }

    function setupRecaptcha() {
        if (recaptchaVerifier) {
            return recaptchaVerifier;
        }
        recaptchaVerifier = new firebase.auth.RecaptchaVerifier("recaptcha-container", {
            size: "normal",
            callback: function () {
                clearStatus();
            },
            "expired-callback": function () {
                showStatus("reCAPTCHA expired. Please tick it again and click Send Real OTP.", "info");
            }
        });
        return recaptchaVerifier;
    }

    // Step 1: Send Real SMS OTP via Firebase
    sendOtpBtn.addEventListener("click", async function () {
        clearStatus();
        const digits = mobileInput.value.replace(/\D/g, "");
        if (digits.length !== 10) {
            showStatus("Please enter a valid 10-digit mobile number.", "error");
            mobileInput.focus();
            return;
        }

        const fullPhone = countryCodeEl.value + digits;
        sendOtpBtn.disabled = true;
        sendOtpBtn.textContent = "Sending OTP...";

        try {
            const verifier = setupRecaptcha();
            confirmationResult = await firebase.auth().signInWithPhoneNumber(fullPhone, verifier);

            otpSentText.textContent = "OTP sent to " + fullPhone + ". Enter the 6-digit code below.";
            phoneStep.classList.add("hidden");
            otpStep.classList.remove("hidden");
            otpInput.value = "";
            otpInput.focus();
            showStatus("OTP sent! Please check your phone messages.", "success");
        } catch (err) {
            showStatus(friendlyFirebaseError(err), "error");
            // Reset reCAPTCHA so the user can retry cleanly
            if (recaptchaVerifier) {
                try {
                    recaptchaVerifier.render().then(function (widgetId) {
                        if (window.grecaptcha) {
                            window.grecaptcha.reset(widgetId);
                        }
                    });
                } catch (_) {
                    // Ignore reset errors
                }
            }
        } finally {
            sendOtpBtn.disabled = false;
            sendOtpBtn.textContent = "Send Real OTP";
        }
    });

    // Step 2: Verify OTP with Firebase, then send ID token to Flask backend
    verifyOtpBtn.addEventListener("click", async function () {
        clearStatus();
        const code = otpInput.value.replace(/\D/g, "");
        if (code.length !== 6) {
            showStatus("Please enter the 6-digit OTP sent to your phone.", "error");
            otpInput.focus();
            return;
        }

        if (!confirmationResult) {
            showStatus("Please request an OTP first.", "error");
            return;
        }

        verifyOtpBtn.disabled = true;
        verifyOtpBtn.textContent = "Verifying...";

        try {
            const result = await confirmationResult.confirm(code);
            const idToken = await result.user.getIdToken();

            // Send cryptographically signed token to Flask to verify & start session
            const response = await fetch("/auth/firebase-verify", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    idToken: idToken,
                    next: window.NEXT_URL || ""
                })
            });

            const data = await response.json();
            if (!response.ok || !data.success) {
                throw new Error(data.error || "Server could not verify your login token.");
            }

            showStatus("Login successful! Redirecting...", "success");
            window.location.href = data.redirect_url || "/index";
        } catch (err) {
            showStatus(friendlyFirebaseError(err), "error");
            verifyOtpBtn.disabled = false;
            verifyOtpBtn.textContent = "Verify OTP & Login";
        }
    });

    // Allow going back to enter a different number
    changeNumberBtn.addEventListener("click", function () {
        clearStatus();
        confirmationResult = null;
        otpStep.classList.add("hidden");
        phoneStep.classList.remove("hidden");
        mobileInput.focus();
    });
});
