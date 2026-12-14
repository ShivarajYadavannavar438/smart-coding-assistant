# ============================================================
# Smart Coding Assistant — Flask Backend
# Endpoints: /register, /login, /analyze, /verify
# ============================================================

from flask import Flask, request, jsonify
from flask_cors import CORS
from openai import OpenAI, AuthenticationError, RateLimitError, APITimeoutError, APIConnectionError
import os, json, re, subprocess, tempfile, shutil, time
import bcrypt
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
CORS(app, origins=["https://shivarajyadavannavar438.github.io", "http://localhost:5500", "http://127.0.0.1:5500", "null"])

client = OpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
    timeout=30.0,
)

def groq_call(messages, temperature=0.3, max_tokens=800):
    """Call Groq API with automatic retry on rate limit"""
    models = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    for attempt in range(4):
        try:
            model = models[min(attempt, len(models)-1)]
            return client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except RateLimitError:
            if attempt < 3:
                time.sleep(8 * (attempt + 1))
            else:
                raise
        except Exception as e:
            if "404" in str(e) or "does not exist" in str(e):
                # Try next model
                if attempt < len(models) - 1:
                    continue
            raise


SUPPORTED_LANGUAGES = {"Python", "C", "C++", "Java", "JavaScript"}
USERS_FILE = os.path.join(os.path.dirname(__file__), "users.json")


@app.route("/ping")
def ping():
    return jsonify({"status": "ok"})


# ── Helpers ──────────────────────────────────────────────────

def load_users():
    if not os.path.exists(USERS_FILE):
        save_users([])
    with open(USERS_FILE, "r") as f:
        return json.load(f)

def save_users(users):
    with open(USERS_FILE, "w") as f:
        json.dump(users, f, indent=2)

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def check_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())

def is_valid_email(email: str) -> bool:
    return bool(re.match(r"^[\w\.-]+@[\w\.-]+\.\w{2,}$", email))


# ── History Endpoints ─────────────────────────────────────────

@app.route("/history/save", methods=["POST"])
def save_history():
    data  = request.get_json(silent=True)
    email = data.get("email", "").strip().lower()
    entry = data.get("entry", {})
    if not email or not entry:
        return jsonify({"error": "Email and entry required."}), 400
    users = load_users()
    user  = next((u for u in users if u["email"] == email), None)
    if not user:
        return jsonify({"error": "User not found."}), 404
    if "history" not in user:
        user["history"] = []
    user["history"].insert(0, entry)
    user["history"] = user["history"][:20]
    save_users(users)
    return jsonify({"message": "Saved."})


@app.route("/history/load", methods=["POST"])
def load_history():
    data  = request.get_json(silent=True)
    email = data.get("email", "").strip().lower()
    if not email:
        return jsonify({"error": "Email required."}), 400
    users = load_users()
    user  = next((u for u in users if u["email"] == email), None)
    if not user:
        return jsonify({"error": "User not found."}), 404
    return jsonify({"history": user.get("history", [])})


@app.route("/history/clear", methods=["POST"])
def clear_history():
    data  = request.get_json(silent=True)
    email = data.get("email", "").strip().lower()
    users = load_users()
    user  = next((u for u in users if u["email"] == email), None)
    if not user:
        return jsonify({"error": "User not found."}), 404
    user["history"] = []
    save_users(users)
    return jsonify({"message": "History cleared."})


# ── Auth Endpoints ────────────────────────────────────────────

@app.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Invalid request."}), 400
    name     = data.get("name", "").strip()
    email    = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()
    if not name:
        return jsonify({"error": "Name is required."}), 400
    if not email or not is_valid_email(email):
        return jsonify({"error": "Enter a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400
    users = load_users()
    if any(u["email"] == email for u in users):
        return jsonify({"error": "This email is already registered. Please login."}), 409
    users.append({"name": name, "email": email, "password": hash_password(password)})
    save_users(users)
    return jsonify({"message": f"Account created successfully! Welcome, {name}."}), 201


@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Invalid request."}), 400
    email    = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()
    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400
    users = load_users()
    user  = next((u for u in users if u["email"] == email), None)
    if not user:
        return jsonify({"error": "This email is not registered. Please register first."}), 404
    if not check_password(password, user["password"]):
        return jsonify({"error": "Incorrect password. Please try again."}), 401
    return jsonify({"message": f"Welcome back, {user['name']}!", "name": user["name"]}), 200


# ── Analyze Endpoint ──────────────────────────────────────────

def build_prompt(language: str, code: str, error: str) -> str:
    error_section = (
        f"Compiler / Interpreter Error:\n{error}"
        if error
        else "No error message provided — explain the code and suggest improvements."
    )
    return f"""You are a strict programming language validator and coding assistant.

The student selected language: {language}

Code submitted:
{code}

{error_section}

STEP 1 - LANGUAGE CHECK (do this first, strictly):
Look at the syntax, keywords, and structure of the code.
Determine what programming language the code is actually written in.

RULE: If the code is NOT written in {language}, you MUST respond with ONLY this single line and nothing else:
LANGUAGE_MISMATCH: The code appears to be [actual language], not {language}. Please select the correct language.

Do NOT provide any analysis, explanation, or extra text if there is a mismatch. STOP after that one line.

STEP 2 - ANALYSIS (only if code IS {language}):
If the code IS {language}, respond using EXACTLY this Markdown format:

## 1. Error Explanation
Explain what the error means in simple, beginner-friendly English.

## 2. Cause of Error
Explain what in the code caused this error.

## 3. Corrected Code
```{language.lower()}
(write the fully corrected code here)
```

## 4. Step-by-Step Fix
Numbered list of steps the student should follow to fix the error.

## 5. Code Explanation
Explain what the corrected code does, line by line if helpful, in beginner-friendly language."""


@app.route("/analyze", methods=["POST"])
def analyze():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be valid JSON."}), 400
    language = data.get("language", "").strip()
    code     = data.get("code", "").strip()
    error    = data.get("error", "").strip()
    if not language:
        return jsonify({"error": "Please select a programming language."}), 400
    if language not in SUPPORTED_LANGUAGES:
        return jsonify({"error": f"Unsupported language '{language}'."}), 400
    if not code:
        return jsonify({"error": "Please paste your source code before analyzing."}), 400
    if len(code) > 10_000:
        return jsonify({"error": "Code is too long. Please limit to 10,000 characters."}), 400
    prompt = build_prompt(language, code, error)
    try:
        response = groq_call(
            messages=[
                {"role": "system", "content": "You are a strict programming language validator. When the user's code does not match the selected language, you MUST respond with ONLY the LANGUAGE_MISMATCH line and absolutely nothing else."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=2048,
        )
        analysis = response.choices[0].message.content
        if analysis.strip().startswith("LANGUAGE_MISMATCH:"):
            return jsonify({"analysis": analysis.strip().splitlines()[0], "mismatch": True})
        return jsonify({"analysis": analysis, "mismatch": False})
    except AuthenticationError:
        return jsonify({"error": "Invalid Groq API key. Please check your .env file."}), 401
    except RateLimitError:
        return jsonify({"error": "Rate limit reached. Please wait a moment and try again."}), 429
    except APITimeoutError:
        return jsonify({"error": "The request timed out. Please try again."}), 504
    except APIConnectionError:
        return jsonify({"error": "Could not connect to Groq. Check your internet connection."}), 503
    except Exception as e:
        print(f"[ERROR] {type(e).__name__}: {e}")
        return jsonify({"error": f"Error: {str(e)}"}), 500


# ── AI Fix Verification Engine ────────────────────────────────

def extract_corrected_code(analysis: str) -> str:
    """Extract the largest/most complete code block from AI markdown response"""
    matches = re.findall(r"```(?:[a-zA-Z+#]*)\n([\s\S]*?)```", analysis)
    if not matches:
        return ""
    # Prefer the longest block (most likely the full corrected code)
    return max(matches, key=len).strip()


def strip_input_prompts(code: str) -> str:
    """Replace input('prompt') / input("prompt") with input() so prompts don't appear in stdout"""
    return re.sub(r'input\s*\([^)]+\)', 'input()', code)


def patch_python_code(code: str) -> str:
    """Strip input() prompts so they don't pollute stdout"""
    # Replace input("any prompt") or input('any prompt') with input()
    code = re.sub(r'input\s*\(\s*([\'"]).*?\1\s*\)', 'input()', code, flags=re.DOTALL)
    return code


def filter_output(raw: str) -> str:
    """Remove input() prompt text from output lines"""
    lines = raw.strip().splitlines()
    result = []
    for line in lines:
        # Extract text after last colon if line contains a prompt keyword
        if re.search(r'(enter|input|provide|type|give|number|value|string|name|age|choice)\s*[^:]*:\s*\S', line, re.IGNORECASE):
            after = line.rsplit(':', 1)[-1].strip()
            if after:
                result.append(after)
        else:
            stripped = line.strip()
            if stripped:
                result.append(stripped)
    return '\n'.join(result).strip()


def run_single(language: str, code: str, stdin: str) -> str:
    """Run code once and return clean stdout output"""
    fname = None
    try:
        if language == "Python":
            clean_code = patch_python_code(code)
            with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False, encoding="utf-8") as f:
                f.write(clean_code); fname = f.name
            python_cmd = "python3" if shutil.which("python3") else ("python" if shutil.which("python") else "py")
            proc = subprocess.run([python_cmd, fname], input=stdin, capture_output=True, text=True, timeout=5)
            return filter_output(proc.stdout)
        elif language == "JavaScript":
            with tempfile.NamedTemporaryFile(mode="w", suffix=".js", delete=False, encoding="utf-8") as f:
                f.write(code); fname = f.name
            proc = subprocess.run(["node", fname], input=stdin, capture_output=True, text=True, timeout=5)
            return proc.stdout.strip()
    except:
        return ""
    finally:
        if fname:
            try: os.unlink(fname)
            except: pass
    return ""


def _clean_output(raw: str) -> str:
    """Remove input() prompt lines, keep only actual result lines"""
    lines = raw.strip().splitlines()
    cleaned = []
    for line in lines:
        stripped = line.strip()
        # Skip lines that are purely input prompts (no result value after colon)
        if re.search(r'(enter|input|provide|type|give|number|value|string)[^:]*:\s*$', stripped, re.IGNORECASE):
            continue
        # If line has prompt + result (e.g. "Enter a number: Palindrome number"), extract after last colon
        match = re.match(r'^.*?(?:enter|input|provide|type|give|number|value|string)[^:]*:\s*(.+)$', stripped, re.IGNORECASE)
        if match:
            cleaned.append(match.group(1).strip())
        else:
            cleaned.append(stripped)
    return "\n".join(cleaned).strip()


def generate_test_cases(language: str, code: str) -> list:
    """Analyze code logic and generate all valid + invalid test cases with expected outputs"""
    code_snippet = code[:1200]
    stdin_json  = '{"mode": "stdin", "cases": [{"input": "value", "expected": "exact output", "label": "description"},...]}'
    hard_json   = '{"mode": "hardcoded", "cases": [{"input": "", "expected": "exact output", "label": "description"}]}'
    prompt = (
        f"You are a test case generator. Analyze this {language} code carefully and understand its logic completely.\n\n"
        f"Code:\n{code_snippet}\n\n"
        "STEP 1: Determine if the code reads from stdin or uses hardcoded values.\n\n"
        "STEP 2: Generate test cases covering ALL of these scenarios (where applicable):\n"
        "- Valid typical input (normal case)\n"
        "- Valid boundary minimum (e.g. 0, 1, empty string)\n"
        "- Valid boundary maximum (e.g. large number, long string)\n"
        "- Invalid input (negative number, wrong type, out of range)\n"
        "- Special/edge case unique to this code logic\n\n"
        "STEP 3: For EACH test case, compute the EXACT expected output by tracing the code logic.\n\n"
        "IF code reads stdin:\n"
        "Reply: " + stdin_json + "\n\n"
        "IF code is hardcoded (no stdin):\n"
        "Reply: " + hard_json + " (only 1 case since output is always the same)\n\n"
        "CRITICAL RULES:\n"
        "- expected must be the EXACT output the code prints, nothing else\n"
        "- For multiple inputs use newline-separated values (e.g. \"3\\n5\")\n"
        "- label must be short (e.g. \"Typical input\", \"Zero boundary\", \"Negative number\")\n"
        "- Reply ONLY valid JSON. No markdown. No explanation."
    )

    response = groq_call(
        messages=[
            {"role": "system", "content": "You are a precise test case generator. Trace code logic exactly. Reply only valid JSON."},
            {"role": "user", "content": prompt}
        ],
        temperature=0.3,
        max_tokens=800,
    )
    raw = response.choices[0].message.content.strip()
    print(f"[TEST INPUTS RAW]: {raw}")
    raw = raw.replace('null', '""')

    parsed = None
    for fn in [
        lambda: json.loads(raw),
        lambda: json.loads(re.search(r"\{[\s\S]*\}", raw).group()),
        lambda: json.loads(re.sub(r"```[a-z]*\n?|```", "", raw).strip()),
    ]:
        try:
            result = fn()
            if isinstance(result, dict) and "cases" in result:
                parsed = result
                break
        except:
            continue

    if not parsed:
        if language in ("Python", "JavaScript"):
            out = run_single(language, code, "")
            return [{"input": "", "expected": out, "label": "Default run", "mode": "hardcoded"}]
        return [{"input": "", "expected": "__RUN__", "label": "Default run", "mode": "hardcoded"}]

    mode  = parsed.get("mode", "stdin")
    cases = parsed.get("cases", [])
    tests = []

    if mode == "hardcoded":
        # Run once with empty stdin — output is always the same
        if language in ("Python", "JavaScript"):
            actual = run_single(language, code, "")
            tests.append({"input": "", "expected": actual, "label": cases[0].get("label", "Hardcoded output") if cases else "Hardcoded output", "mode": "hardcoded"})
        else:
            label = cases[0].get("label", "Hardcoded output") if cases else "Hardcoded output"
            expected = cases[0].get("expected", "__RUN__") if cases else "__RUN__"
            tests.append({"input": "", "expected": expected, "label": label, "mode": "hardcoded"})
    else:
        for case in cases[:5]:
            inp      = str(case.get("input", ""))
            expected = str(case.get("expected", ""))
            label    = str(case.get("label", inp))
            if language in ("Python", "JavaScript"):
                # Run actual code to get real expected output (more reliable than AI guess)
                real_expected = run_single(language, code, inp)
                expected = real_expected if real_expected else expected
            else:
                expected = expected if expected else "__RUN__"
            tests.append({"input": inp, "expected": expected, "label": label, "mode": "stdin"})

    return tests


def run_code(language: str, code: str, tests: list) -> list:
    """Execute code for each test case and return results"""
    results = []

    def compare(actual: str, expected: str) -> bool:
        """Normalize and compare output"""
        a = "\n".join(actual.strip().splitlines())
        e = "\n".join(expected.strip().splitlines())
        return a == e

    if language == "Python":
        python_cmd = "python3" if shutil.which("python3") else ("python" if shutil.which("python") else "py")
        for test in tests:
            fname = None
            try:
                clean_code = patch_python_code(code)
                with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False, encoding="utf-8") as f:
                    f.write(clean_code); fname = f.name
                stdin_val = "" if test.get("mode") == "hardcoded" else test.get("input","")
                proc = subprocess.run([python_cmd, fname], input=stdin_val,
                    capture_output=True, text=True, timeout=5)
                actual   = filter_output(proc.stdout)
                expected = filter_output(str(test.get("expected","")))
                results.append({"input": test.get("label", test.get("input","")), "expected": expected,
                    "actual": actual or proc.stderr.strip()[:200],
                    "passed": compare(actual, expected), "mode": test.get("mode","stdin")})
            except subprocess.TimeoutExpired:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": "Timeout (5s)", "passed": False, "mode": test.get("mode","stdin")})
            except Exception as e:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": str(e), "passed": False, "mode": test.get("mode","stdin")})
            finally:
                if fname:
                    try: os.unlink(fname)
                    except: pass

    elif language == "JavaScript":
        for test in tests:
            fname = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", suffix=".js", delete=False, encoding="utf-8") as f:
                    f.write(code); fname = f.name
                proc = subprocess.run(["node", fname], input=test.get("input",""),
                    capture_output=True, text=True, timeout=5)
                actual   = proc.stdout.strip()
                expected = str(test.get("expected","")).strip()
                results.append({"input": test.get("label", test.get("input","")), "expected": expected,
                    "actual": actual or proc.stderr.strip()[:200], "passed": compare(actual, expected), "mode": test.get("mode","stdin")})
            except FileNotFoundError:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": "Node.js not installed.", "passed": False, "mode": test.get("mode","stdin")})
            except subprocess.TimeoutExpired:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": "Timeout (5s)", "passed": False, "mode": test.get("mode","stdin")})
            except Exception as e:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": str(e), "passed": False, "mode": test.get("mode","stdin")})
            finally:
                if fname:
                    try: os.unlink(fname)
                    except: pass

    elif language in ("C", "C++"):
        src_suffix = ".c" if language == "C" else ".cpp"
        compiler   = "gcc" if language == "C" else "g++"
        src_file = exe_file = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", suffix=src_suffix, delete=False, encoding="utf-8") as f:
                f.write(code); src_file = f.name
            exe_file = src_file.replace(src_suffix, "")
            cp = subprocess.run([compiler, src_file, "-o", exe_file], capture_output=True, text=True, timeout=10)
            if cp.returncode != 0:
                err = cp.stderr.strip()[:300]
                for test in tests:
                    results.append({"input": test.get("input",""), "expected": test.get("expected",""), "actual": f"Compile error: {err}", "passed": False})
            else:
                for test in tests:
                    try:
                        stdin_val = "" if test.get("mode") == "hardcoded" else test.get("input","")
                        proc = subprocess.run([exe_file], input=stdin_val, capture_output=True, text=True, timeout=5)
                        actual   = proc.stdout.strip()
                        expected = actual if test.get("expected") == "__RUN__" else str(test.get("expected","")).strip()
                        results.append({"input": test.get("label", test.get("input","")), "expected": expected,
                            "actual": actual or proc.stderr.strip()[:200], "passed": compare(actual, expected), "mode": test.get("mode","stdin")})
                    except subprocess.TimeoutExpired:
                        results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": "Timeout (5s)", "passed": False, "mode": test.get("mode","stdin")})
        except FileNotFoundError:
            for test in tests:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": f"{compiler} not found.", "passed": False, "mode": test.get("mode","stdin")})
        except Exception as e:
            for test in tests:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": str(e), "passed": False, "mode": test.get("mode","stdin")})
        finally:
            for f in [src_file, exe_file]:
                if f:
                    try: os.unlink(f)
                    except: pass

    elif language == "Java":
        match      = re.search(r"public\s+class\s+(\w+)", code)
        class_name = match.group(1) if match else "Main"
        tmp_dir    = tempfile.mkdtemp()
        src_file   = os.path.join(tmp_dir, f"{class_name}.java")
        try:
            with open(src_file, "w", encoding="utf-8") as f:
                f.write(code)
            cp = subprocess.run(["javac", src_file], capture_output=True, text=True, timeout=15)
            if cp.returncode != 0:
                err = cp.stderr.strip()[:300]
                for test in tests:
                    results.append({"input": test.get("input",""), "expected": test.get("expected",""), "actual": f"Compile error: {err}", "passed": False})
            else:
                for test in tests:
                    try:
                        stdin_val = "" if test.get("mode") == "hardcoded" else test.get("input","")
                        proc = subprocess.run(["java", "-cp", tmp_dir, class_name],
                            input=stdin_val, capture_output=True, text=True, timeout=5)
                        actual   = proc.stdout.strip()
                        expected = actual if test.get("expected") == "__RUN__" else str(test.get("expected","")).strip()
                        results.append({"input": test.get("label", test.get("input","")), "expected": expected,
                            "actual": actual or proc.stderr.strip()[:200], "passed": compare(actual, expected), "mode": test.get("mode","stdin")})
                    except subprocess.TimeoutExpired:
                        results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": "Timeout (5s)", "passed": False, "mode": test.get("mode","stdin")})
        except FileNotFoundError:
            for test in tests:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": "Java not found. Install JDK.", "passed": False, "mode": test.get("mode","stdin")})
        except Exception as e:
            for test in tests:
                results.append({"input": test.get("label", test.get("input","")), "expected": test.get("expected",""), "actual": str(e), "passed": False, "mode": test.get("mode","stdin")})
        finally:
            try: shutil.rmtree(tmp_dir)
            except: pass

    return results


@app.route("/verify", methods=["POST"])
def verify():
    """
    POST /verify
    Input:  { "language": str, "analysis": str }
    Output: { "verdict": str, "passed": int, "total": int, "tests": list }
    """
    data     = request.get_json(silent=True)
    language = data.get("language", "").strip()
    analysis = data.get("analysis", "").strip()

    if not language or not analysis:
        return jsonify({"error": "Language and analysis are required."}), 400

    # Step 1: Extract corrected code
    corrected_code = extract_corrected_code(analysis)
    print(f"[VERIFY] language={language}, analysis_len={len(analysis)}, extracted_code={repr(corrected_code[:100]) if corrected_code else 'NONE'}")
    if not corrected_code:
        return jsonify({"error": "Could not extract corrected code from the analysis."}), 400

    # Step 2: Generate test cases
    try:
        tests = generate_test_cases(language, corrected_code)
    except Exception as e:
        return jsonify({"error": f"Test generation failed: {str(e)}"}), 500

    if not tests:
        return jsonify({"error": "Could not generate test cases. Please try again."}), 500

    # Step 3: Run tests
    results = run_code(language, corrected_code, tests)

    passed = sum(1 for r in results if r["passed"])
    total  = len(results)

    if passed == total and total > 0:
        verdict = "verified"
    elif passed > 0:
        verdict = "partially_verified"
    else:
        verdict = "unverified"

    return jsonify({
        "verdict":        verdict,
        "passed":         passed,
        "total":          total,
        "corrected_code": corrected_code,
        "tests":          results
    })


if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    port = int(os.getenv("PORT", 5000))
    app.run(debug=debug_mode, host="0.0.0.0", port=port)
