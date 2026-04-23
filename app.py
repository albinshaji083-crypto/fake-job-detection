from flask import Flask, render_template, request
import pickle
import re

app = Flask(__name__)

# Load ML model
model = pickle.load(open('model.pkl', 'rb'))
vectorizer = pickle.load(open('vectorizer.pkl', 'rb'))

# -----------------------------------
# ✅ STRONG INPUT VALIDATION
# -----------------------------------
def is_valid_text(text):
    text = text.strip()

    if len(text) < 40:
        return False

    words = re.findall(r"[a-zA-Z']+", text)

    if len(words) < 8:
        return False

    # Unique word ratio
    unique_ratio = len(set(words)) / len(words)
    if unique_ratio < 0.4:
        return False

    # Repeated characters (aaaaaa, gggggg)
    if re.search(r"(.)\1{6,}", text):
        return False

    # Keyboard spam
    if re.search(r"(asdf|qwerty|zxcv)", text.lower()):
        return False

    meaningful_words = [w for w in words if len(w) > 2]
    if len(meaningful_words) < 5:
        return False

    return True


# -----------------------------------
# ✅ JOB-LIKE DETECTION (LENIENT)
# -----------------------------------
def looks_like_job(text):
    text = text.lower()

    patterns = [
        "job", "role", "position", "responsibilities",
        "requirements", "salary", "apply",
        "experience", "skills", "company"
    ]

    return any(p in text for p in patterns)


# -----------------------------------
# 🚨 HARD SCAM CHECK (OVERRIDE)
# -----------------------------------
def hard_scam(text):
    text = text.lower()

    # Ignore safe disclaimers like "no application fee"
    no_fee_phrases = [
        "no fee", "no fees", "without fee", "without any fee",
        "free of charge", "no application fee", "no registration fee"
    ]
    if any(p in text for p in no_fee_phrases):
        return False, None

    direct_patterns = [
        "pay fee", "registration fee", "processing fee",
        "security fee", "onboarding fee", "application fee",
        "verification fee", "interview fee"
    ]

    for p in direct_patterns:
        if p in text:
            return True, "Candidate asked to pay a fee"

    fee_with_payment = re.search(
        r"(pay|deposit|transfer|submit|send).{0,35}(registration|processing|security|onboarding|verification|application|interview)\s+fee",
        text
    )
    if fee_with_payment:
        return True, "Candidate asked to pay a fee"

    fee_with_amount = re.search(
        r"(registration|processing|security|onboarding|verification|application|interview)\s+fee.{0,30}(₹|\$|rs\.?|inr|\d{2,})",
        text
    )
    if fee_with_amount:
        return True, "Candidate asked to pay a fee"

    payment_for_application = re.search(
        r"(activate|unlock|confirm).{0,35}(application|interview|id|slot)",
        text
    ) and re.search(r"(pay|deposit|transfer|submit|send)", text)
    if payment_for_application:
        return True, "Payment requested to continue hiring process"

    return False, None


# -----------------------------------
# ⚠️ SCAM SCORE
# -----------------------------------
def scam_score(text):
    text = text.lower()
    score = 0
    reasons = []

    patterns = {
        "Unrealistic earnings": ["earn", "per day", "daily income"],
        "Messaging outside platform": ["whatsapp", "telegram"],
        "Urgency pressure": ["urgent", "immediate"],
        "No experience required": ["no experience"],
        "Candidate payment requested": [
            "verification fee", "application fee", "registration fee",
            "processing fee", "refundable fee", "security fee"
        ],
    }

    for reason, keys in patterns.items():
        if any(k in text for k in keys):
            score += 1
            reasons.append(reason)

    return min(1.0, score / 4), reasons


# -----------------------------------
# ⚠️ CONTRADICTIONS
# -----------------------------------
def contradiction_score(text):
    text = text.lower()
    score = 0
    reasons = []

    if "entry level" in text and re.search(r"\d+\+?\s*years", text):
        score += 1
        reasons.append("Entry-level role requires experience")

    if "no experience" in text and re.search(r"\d+\+?\s*years", text):
        score += 1
        reasons.append("Conflicting experience requirements")

    if "remote" in text and "office" in text:
        score += 1
        reasons.append("Conflicting remote and office requirement")

    return min(1.0, score / 2), reasons


# -----------------------------------
# ⚠️ ROLE OVERLOAD
# -----------------------------------
def overload_score(text):
    text = text.lower()
    roles = ["marketing", "sales", "data", "web", "admin", "finance", "hr"]

    found = [r for r in roles if r in text]

    if len(found) >= 4:
        return 1.0, [f"Too many roles expected: {', '.join(found)}"]

    return 0.0, []


# -----------------------------------
# ⚠️ VAGUE JOB DETECTION
# -----------------------------------
def vague_score(text):
    text = text.lower()
    reasons = []
    score = 0

    if "flexible work" in text or "no fixed" in text:
        score += 1
        reasons.append("Vague responsibilities")

    if "earn based on performance" in text:
        score += 1
        reasons.append("Unclear salary structure")

    return min(1.0, score / 2), reasons


# -----------------------------------
# 🎯 ROUTES
# -----------------------------------
@app.route('/')
def home():
    return render_template(
        'index.html',
        prediction=None,
        description="",
        reasons=[]
    )


@app.route('/predict', methods=['POST'])
def predict():
    text = request.form['description']
    reasons = []

    # ❌ INVALID INPUT
    if not is_valid_text(text):
        return render_template(
            'index.html',
            prediction="Invalid Input ❌",
            probability=0,
            description=text,
            reasons=["Input is not meaningful or too repetitive"]
        )

    # 🚨 HARD SCAM
    hard_flag, hard_reason = hard_scam(text)
    if hard_flag:
        return render_template(
            'index.html',
            prediction="Fake Job ❌",
            probability=1.0,
            description=text,
            reasons=[hard_reason]
        )

    # Check job-like (but don't block scams)
    is_job_like = looks_like_job(text)

    # 🤖 ML prediction
    vector = vectorizer.transform([text])
    probs = model.predict_proba(vector)[0]
    class_map = {cls: idx for idx, cls in enumerate(model.classes_)}
    ml_fake = float(probs[class_map.get(1, 0)])

    # ⚙️ RULE SCORES
    scam_s, scam_r = scam_score(text)
    contra_s, contra_r = contradiction_score(text)
    overload_s, overload_r = overload_score(text)
    vague_s, vague_r = vague_score(text)

    reasons += scam_r + contra_r + overload_r + vague_r

    # 🎯 FINAL SCORE
    fake_score = (
        0.5 * ml_fake +
        0.2 * scam_s +
        0.15 * contra_s +
        0.1 * overload_s +
        0.05 * vague_s
    )

    fake_score = min(1.0, fake_score)

    # -----------------------------------
    # 🏁 FINAL DECISION
    # -----------------------------------
    if fake_score >= 0.7:
        label = "Fake Job ❌"
        confidence = fake_score

    elif fake_score >= 0.4:
        label = "Suspicious ⚠️"
        confidence = fake_score

        if not reasons:
            reasons.append("Unclear legitimacy")

    else:
        if is_job_like:
            label = "Real Job ✅"
            confidence = 1 - fake_score
        else:
            label = "Suspicious ⚠️"
            confidence = 1 - fake_score
            reasons.append("Not clearly structured as a job description")

    return render_template(
        'index.html',
        prediction=label,
        probability=round(confidence, 3),
        description=text,
        reasons=reasons if reasons else ["No major issues detected"]
    )


# -----------------------------------
# 🚀 RUN APP
# -----------------------------------
if __name__ == "__main__":
    app.run(debug=True)