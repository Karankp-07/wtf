import time

import pytest

from tests.privacy.synthetic import fake_secret
from wtf.privacy import RedactionConfig, Redactor, summarize
from wtf.privacy.detectors import looks_random, shannon_entropy

redactor = Redactor()


def github_token(seed: str = "t") -> str:
    return fake_secret(seed, prefix="ghp_", length=36)


class TestFindings:
    def test_findings_never_contain_the_secret(self) -> None:
        secret = github_token()
        result = redactor.redact(f"line one\ntoken {secret}\n")
        assert secret not in repr(result.findings)
        assert secret not in summarize(result.findings)
        (finding,) = result.findings
        assert (finding.label, finding.detector, finding.line, finding.length) == (
            "GITHUB_TOKEN",
            "known_format",
            2,
            len(secret),
        )

    def test_summary(self) -> None:
        text = f"PASSWORD=abc12345 other_password=xyz98765 {github_token()}"
        result = redactor.redact(text)
        assert summarize(result.findings) == (
            "redacted 3 likely secrets (GITHUB_TOKEN x1, PASSWORD x2)"
        )

    def test_nothing_found(self) -> None:
        result = redactor.redact("all good here")
        assert result.findings == ()
        assert summarize(result.findings) == "no likely secrets found"


class TestBehaviour:
    def test_empty_text(self) -> None:
        assert redactor.redact("").text == ""

    def test_redaction_is_idempotent(self) -> None:
        text = (
            f"Authorization: Bearer {fake_secret('b', length=40)}\n"
            f"DB_PASSWORD={fake_secret('p', length=16)}\n"
            f"key {fake_secret('e', length=40)}\n"
        )
        once = redactor.redact(text).text
        twice = redactor.redact(once)
        assert twice.text == once
        assert twice.findings == ()

    def test_specific_label_wins_over_context(self) -> None:
        # The token is inside an Authorization header, but its format is known.
        result = redactor.redact(f"Authorization: Bearer {github_token()}")
        assert result.text == "Authorization: Bearer [REDACTED_GITHUB_TOKEN]"

    def test_private_key_body_removed_markers_kept(self) -> None:
        body = "\n".join(fake_secret(f"k{i}", length=64, chars="base64") for i in range(5))
        text = f"-----BEGIN EC PRIVATE KEY-----\n{body}\n-----END EC PRIVATE KEY-----"
        result = redactor.redact(text)
        assert result.text == (
            "-----BEGIN EC PRIVATE KEY-----\n[REDACTED_PRIVATE_KEY]\n-----END EC PRIVATE KEY-----"
        )

    def test_public_key_block_is_not_redacted(self) -> None:
        text = (
            "-----BEGIN PUBLIC KEY-----\n"
            "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE\n"
            "-----END PUBLIC KEY-----"
        )
        assert redactor.redact(text).text == text

    def test_secret_split_across_lines_is_not_supported(self) -> None:
        # Documented limitation: a token broken over two lines is not recognised
        # as a token. Neither half matches the GitHub format.
        token = github_token("split")
        result = redactor.redact(f"{token[:20]}\n{token[20:]}")
        assert "[REDACTED_GITHUB_TOKEN]" not in result.text

    def test_entropy_layer_can_be_turned_off(self) -> None:
        text = f"key {fake_secret('x', length=40)}"
        assert "[REDACTED_HIGH_ENTROPY]" in Redactor().redact(text).text
        assert Redactor(RedactionConfig(entropy=False)).redact(text).text == text

    def test_large_input_is_fast(self) -> None:
        noise = "INFO building module with some ordinary log text 12345\n" * 40_000
        long_word = "a" * 200_000 + "token" + "b" * 200_000
        text = noise + long_word + f"\nPASSWORD={fake_secret('big', length=16)}\n"
        start = time.perf_counter()
        result = redactor.redact(text)
        elapsed = time.perf_counter() - start
        assert [finding.label for finding in result.findings] == ["PASSWORD"]
        assert elapsed < 5.0, f"redaction took {elapsed:.1f}s"

    def test_long_option_cluster_is_fast(self) -> None:
        start = time.perf_counter()
        redactor.redact("htpasswd -" + "b" * 200_000)
        assert time.perf_counter() - start < 5.0

    def test_unfinished_certificates_are_fast(self) -> None:
        text = "-----BEGIN CERTIFICATE-----\n" * 20_000
        start = time.perf_counter()
        redactor.redact(text)
        assert time.perf_counter() - start < 5.0


class TestEntropy:
    def test_shannon_entropy(self) -> None:
        assert shannon_entropy("") == 0.0
        assert shannon_entropy("aaaa") == 0.0
        assert shannon_entropy("abcd") == pytest.approx(2.0)

    @pytest.mark.parametrize(
        "token",
        [
            "3f786850e387550fdab836ed7e6dc881de23001b",  # hex: single case
            "ThisIsAVeryLongIdentifierName2WithWords",  # too many vowels
            "short1Aa",
            "_ZN4core3fmt9Formatter3pad17h1a2b3c4d5e6f7a8bE",
        ],
    )
    def test_not_random(self, token: str) -> None:
        assert not looks_random(token)

    def test_random(self) -> None:
        assert looks_random(fake_secret("r", length=40))


class TestPaths:
    def config(self) -> RedactionConfig:
        return RedactionConfig(
            mask_paths=True,
            home_dir="/home/alex",
            username="alex",
            project_dir="/home/alex/work/project",
        )

    def test_off_by_default(self) -> None:
        text = "/home/alex/work/project/src/main.c:1:1: error"
        assert redactor.redact(text).text == text

    def test_project_home_and_username(self) -> None:
        r = Redactor(self.config())
        text = (
            "/home/alex/work/project/src/main.c:1:1: error\n"
            "cache in /home/alex/.cache/pip\n"
            "other user /home/sam/notes.txt\n"
            "logged in as alex\n"
            "alexander is a different word\n"
        )
        assert r.redact(text).text == (
            "~/[PROJECT]/src/main.c:1:1: error\n"
            "cache in ~/.cache/pip\n"
            "other user /home/[USER]/notes.txt\n"
            "logged in as [USER]\n"
            "alexander is a different word\n"
        )

    def test_project_path_must_end_at_a_boundary(self) -> None:
        r = Redactor(self.config())
        assert r.redact("/home/alex/work/project-old/x").text == "~/work/project-old/x"

    def test_windows_paths(self) -> None:
        r = Redactor(
            RedactionConfig(
                mask_paths=True,
                home_dir="C:\\Users\\alex",
                username="alex",
                project_dir="C:\\Users\\alex\\code\\app",
            )
        )
        text = "C:\\Users\\alex\\code\\app\\main.py and C:\\Users\\sam\\x.txt"
        assert r.redact(text).text == "~/[PROJECT]\\main.py and C:\\Users\\[USER]\\x.txt"

    def test_paths_are_reported_separately_in_summary(self) -> None:
        result = Redactor(self.config()).redact("PASSWORD=abc12345 in /home/alex/work/project")
        assert summarize(result.findings) == (
            "redacted 1 likely secret (PASSWORD x1); masked 1 path or username occurrence"
        )


class TestHarmlessNeighbours:
    @pytest.mark.parametrize(
        "text",
        [
            "DB_PASSWORD=\nDB_HOST=localhost",
            "pass it with --password\nor set it in the config file",
            "PWD=/home/alex/project",
            "gcc -I/usr/include/mysql -pthread -o app main.c",
            "ConvertTo-SecureString : Cannot bind argument to parameter",
            "login failed password incorrect",
            "('password', 'must be at least 8 characters')",
            "password = var.db_password",
            "src/session_key.rs:88:31",
        ],
    )
    def test_nothing_is_hidden(self, text: str) -> None:
        assert redactor.redact(text).text == text

    @pytest.mark.parametrize(
        "text",
        [
            "curl -u bob:hunter22 https://example.test",
            "curl --user 'bob:hunter22' https://example.test",
            "mysql -p'hunter22' shop",
            "sudo /usr/bin/mysqldump -u root -phunter22 shop",
            "password=data.Hunter22",
            "PASSWORD=os.environ.hunter22",
            "DB_PASSWORD=12345:hunter22",
            "password::hunter22",
            "password:\nhunter22\n",
            '"password":\n  "hunter22"',
        ],
    )
    def test_a_secret_there_is_still_found(self, text: str) -> None:
        assert "unter22" not in redactor.redact(text).text


class TestArgv:
    def test_secret_in_the_argument_after_its_flag(self) -> None:
        secret = "correct horse battery"  # spaces: a text pattern would stop at the first
        argv, findings = redactor.redact_argv(["mysql", "--password", secret, "-h", "db"])
        assert argv == ("mysql", "--password", "[REDACTED_PASSWORD]", "-h", "db")
        assert [(f.label, f.field, f.length) for f in findings] == [
            ("PASSWORD", "command", len(secret))
        ]

    def test_secret_inside_one_argument(self) -> None:
        token = github_token("argv")
        argv, findings = redactor.redact_argv(["curl", "-H", f"Authorization: token {token}"])
        assert argv[2] == "Authorization: token [REDACTED_GITHUB_TOKEN]"
        assert findings[0].field == "command"
        assert token not in repr(findings)

    @pytest.mark.parametrize(
        ("argv", "shown"),
        [
            (["x", "--db-password", "hunter"], "--db-password [REDACTED_PASSWORD]"),
            (["x", "--github-token", "hunter"], "--github-token [REDACTED_TOKEN]"),
            (["x", "--pass", "hunter"], "--pass [REDACTED_PASSWORD]"),
            (["x", "--password", "-hunter"], "--password [REDACTED_PASSWORD]"),
            (["curl", "-u", "bob:hunter"], "-u bob:[REDACTED_PASSWORD]"),
            (["/usr/bin/mysql", "-phunter", "shop"], "-p[REDACTED_PASSWORD] shop"),
            (["mysql", "-pmy hunter", "shop"], "-p[REDACTED_PASSWORD] shop"),
            (["mysql", "-phun'ter", "shop"], "-p[REDACTED_PASSWORD] shop"),
            (["curl", "-ubob:hunter", "x"], "-ubob:[REDACTED_PASSWORD] x"),
            (["/bin/sshpass", "-phunter", "ssh"], "-p[REDACTED_PASSWORD] ssh"),
            (["x", "-passin", "pass:hunter", "y"], "-passin pass:[REDACTED_PASSWORD] y"),
            (["htpasswd", "-b", "f", "bob", "hunter"], "-b f bob [REDACTED_PASSWORD]"),
            (["sudo", "sshpass", "-p", "hunter", "ssh"], "sshpass -p [REDACTED_PASSWORD] ssh"),
            (["x", "\x1b[1mAPI_TOKEN\x1b[0m=hunter\nsecond"], "API_TOKEN=[REDACTED_TOKEN] second"),
        ],
    )
    def test_common_ways_to_pass_a_secret(self, argv: list[str], shown: str) -> None:
        redacted, findings = redactor.redact_argv(argv)
        assert " ".join(redacted[1:]) == shown
        assert len(findings) == 1

    @pytest.mark.parametrize(
        "argv",
        [
            ("tool", "--token", "--verbose"),
            ("tool", "--max-tokens", "lots"),
            ("tool", "--token-file", "path"),
            ("docker", "run", "-u", "root", "image"),
            ("docker", "run", "--name", "mysql", "-p3306:3306", "image"),
            ("mkdir", "-parents", "x"),
            ("pytest", "tests/mysql", "-pno:cacheprovider"),
            ("sshpass", "-e", "ssh", "-p", "2222", "host"),
            ("tool", "--pass-through", "yes"),
        ],
    )
    def test_other_arguments_are_kept(self, argv: tuple[str, ...]) -> None:
        assert redactor.redact_argv(argv) == (argv, ())
