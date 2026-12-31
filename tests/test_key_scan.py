# SPDX-License-Identifier: MIT
"""Local secret scan of added lines. Keys are built at runtime so this file
does not contain live-looking secrets."""
import random
import string
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1] / "plugins" / "security-guidance" / "hooks"
sys.path.insert(0, str(HOOKS))

import key_scan  # noqa: E402

UPPER, HEX, ALNUM = string.ascii_uppercase, "0123456789abcdef", string.ascii_letters + string.digits


def rnd(alphabet, n, seed=7):
    for i in range(1000):
        text = "".join(random.Random(f"{seed}-{n}-{i}").choices(alphabet, k=n))
        if not key_scan._is_placeholder(text):
            return text
    raise RuntimeError("could not build a non-placeholder token")


def diff_of(path, text, start=1):
    lines = text.split("\n")
    return (
        f"diff --git a/{path} b/{path}\nindex 111..222 100644\n--- a/{path}\n+++ b/{path}\n"
        f"@@ -0,0 +{start},{len(lines)} @@\n" + "\n".join("+" + x for x in lines) + "\n"
    )


def scan(diff):
    s = key_scan.KeyScan()
    s.feed(diff.encode())
    s.close()
    return s.findings


def test_github_token_on_added_line():
    token = "ghp" + "_" + rnd(ALNUM, 36)
    found = scan(diff_of("src/config.py", f"token = '{token}'"))
    assert found
    assert found[0]["kind"] == "GitHub token"
    assert found[0]["path"] == "src/config.py"
    assert "ghp" not in str(found)


def test_aws_access_key():
    key = "AKI" + "A" + rnd(UPPER, 16)
    found = scan(diff_of("env.sh", f"export AWS_ACCESS_KEY_ID={key}"))
    assert found[0]["kind"] == "AWS access key"


def test_removed_line_is_ignored():
    token = "ghp" + "_" + rnd(ALNUM, 36, seed=11)
    diff = (
        "diff --git a/a.py b/a.py\nindex 111..222 100644\n--- a/a.py\n+++ b/a.py\n"
        f"@@ -1,1 +1,1 @@\n-{token}\n+print('ok')\n"
    )
    assert scan(diff) == []


def test_placeholder_ignored():
    found = scan(diff_of("a.py", "token = 'ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'"))
    assert found == []


def test_as_vulns_does_not_include_secret():
    token = "ghp" + "_" + rnd(ALNUM, 36, seed=3)
    found = scan(diff_of("a.py", f"x={token}"))
    vulns = key_scan.as_vulns(found)
    blob = str(vulns)
    assert token not in blob
    assert "Hardcoded Secrets" in blob
    assert "ghp_" not in blob


def test_stripe_live_key():
    key = "sk_" + "live_" + rnd(ALNUM, 24, seed=5)
    found = scan(diff_of(".env", f"STRIPE={key}"))
    assert found[0]["kind"] == "Stripe live key"


def test_without_keys_redacts():
    token = "ghp" + "_" + rnd(ALNUM, 36, seed=9)
    assert "[key]" in key_scan.without_keys(f"secret={token}")
    assert token not in key_scan.without_keys(f"secret={token}")
