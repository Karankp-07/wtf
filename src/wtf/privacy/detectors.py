"""Secret detectors. Each one yields spans of text to replace.

Layers, in priority order (when spans overlap, the earlier layer wins):

1. Known formats: provider tokens with a recognisable shape, and private
   key blocks. High confidence.
2. Context: values next to something that marks them as secret, such as an
   Authorization header, `user:password@` in a URL, `PASSWORD=...`, or
   `--token ...`. Only the value is replaced; the name or header stays.
3. Entropy: long random-looking strings. A heuristic, not proof.
4. Paths (only when enabled): home folders, the project folder, the username.

All patterns avoid nested repetition so that long lines stay fast.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

KNOWN_FORMAT = "known_format"
CONTEXT = "context"
ENTROPY = "entropy"
PATH = "path"


@dataclass(frozen=True, slots=True)
class Span:
    start: int
    end: int
    label: str
    detector: str
    # Text to put in place of the span. None means `[REDACTED_<label>]`.
    replacement: str | None = None

    @property
    def replacement_text(self) -> str:
        return self.replacement if self.replacement is not None else f"[REDACTED_{self.label}]"


# Layer 1: known formats

_LEFT = r"(?<![A-Za-z0-9_-])"
_RIGHT = r"(?![A-Za-z0-9_-])"

_KNOWN_FORMATS: list[tuple[str, re.Pattern[str]]] = [
    (label, re.compile(_LEFT + pattern + _RIGHT))
    for label, pattern in [
        ("GITHUB_TOKEN", r"gh[pousr]_[A-Za-z0-9]{36,255}"),
        ("GITHUB_TOKEN", r"github_pat_[A-Za-z0-9_]{50,255}"),
        ("GITLAB_TOKEN", r"glpat-[A-Za-z0-9_-]{20,}"),
        ("AWS_ACCESS_KEY_ID", r"(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}"),
        ("SLACK_TOKEN", r"xox[abprs]-[A-Za-z0-9-]{10,}"),
        ("SLACK_WEBHOOK", r"https://hooks\.slack\.com/services/[A-Za-z0-9/_-]+"),
        ("STRIPE_KEY", r"(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"),
        ("GOOGLE_API_KEY", r"AIza[0-9A-Za-z_-]{35}"),
        # Anthropic before OpenAI: both start with "sk-".
        ("ANTHROPIC_KEY", r"sk-ant-[A-Za-z0-9_-]{20,}"),
        ("OPENAI_KEY", r"sk-(?=[A-Za-z0-9_-]*\d)(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}"),
        ("NPM_TOKEN", r"npm_[A-Za-z0-9]{36}"),
        ("PYPI_TOKEN", r"pypi-[A-Za-z0-9_-]{50,}"),
        ("SENDGRID_KEY", r"SG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}"),
        ("AGE_SECRET_KEY", r"AGE-SECRET-KEY-1[A-Z0-9]{20,}"),
        ("JWT", r"eyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}"),
    ]
]

_PEM_BEGIN = re.compile(r"-----BEGIN (?P<kind>[A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?)-----")


def private_keys(text: str) -> Iterator[Span]:
    """Replace the body of a private key block, keeping its BEGIN and END lines.

    A block with no END line (for example in truncated output) is redacted to
    the end of the text.
    """
    position = 0
    while match := _PEM_BEGIN.search(text, position):
        end_marker = f"-----END {match.group('kind')}-----"
        end = text.find(end_marker, match.end())
        body_end = len(text) if end == -1 else end
        multiline = "\n" in text[match.end() : body_end]
        if end == -1:
            replacement = "\n[REDACTED_PRIVATE_KEY]" if multiline else "[REDACTED_PRIVATE_KEY]"
        else:
            replacement = "\n[REDACTED_PRIVATE_KEY]\n" if multiline else "[REDACTED_PRIVATE_KEY]"
        yield Span(match.end(), body_end, "PRIVATE_KEY", KNOWN_FORMAT, replacement)
        if end == -1:
            return
        position = end + len(end_marker)


def known_formats(text: str) -> Iterator[Span]:
    yield from private_keys(text)
    for label, pattern in _KNOWN_FORMATS:
        for match in pattern.finditer(text):
            yield Span(match.start(), match.end(), label, KNOWN_FORMAT)


# Layer 2: context

# Values that are clearly not secrets: empty, masked, variables, templates.
_PLACEHOLDER = re.compile(
    r"^(?:|\*+|x{3,}|X{3,}|<[^>]*>|\$\{?[\w.-]*\}?|%\(?\w*\)?[sd]|\{\{.*\}\}|\{[\w.]*\}"
    r"|os\.(?:environ\[|environ\.get\(|getenv\().*|process\.env[.\[].*"
    r"|(?-i:(?:var|local|data)\.[a-z_.]+)|\(sensitive"
    r"|null|none|nil|true|false|undefined|redacted|\d{1,7})$",
    re.IGNORECASE,
)


def _is_placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER.match(value))


def _value_span(match: re.Match[str], label: str, group: str = "value") -> Span | None:
    value = match.group(group)
    stripped = value.rstrip()
    # Values that are already placeholders, including ones a value pattern cut
    # short, are skipped; this keeps redaction stable when it runs twice.
    if _is_placeholder(stripped) or stripped.startswith("[REDACTED_"):
        return None
    start = match.start(group)
    return Span(start, start + len(stripped), label, CONTEXT)


# "Bearer <value>" anywhere; the value must contain a digit so prose such as
# "Bearer authentication is required" is left alone.
_BEARER = re.compile(r"(?i)\bbearer\s+(?P<value>(?=[A-Za-z0-9._~+/=-]*\d)[A-Za-z0-9._~+/=-]{12,})")
# Headers printed by a program are often quoted: `'Cookie': 'sid=...'`.
_QUOTE = r"(?:\\?['\"])?"
# Other schemes only inside an Authorization header.
_AUTH_SCHEME = re.compile(
    rf"(?i)(?:proxy-)?authorization{_QUOTE}\s*[:=]\s*{_QUOTE}(?P<scheme>basic|token|bot|digest)\s+"
    r"(?P<value>[^\s'\"\\]+)"
)
_HEADER = re.compile(
    r"(?i)(?<![\w-])(?P<name>x-api-key|api-key|x-auth-token|private-token|x-access-token"
    rf"|cookie|set-cookie){_QUOTE}\s*:\s*(?P<quote>{_QUOTE})(?P<value>[^\n'\"]+)"
)
_URL_CREDENTIALS = re.compile(
    r"(?i)\b[a-z][a-z0-9+.-]{0,20}://[^/\s:@'\"]{0,128}:"
    # An @ inside the password should be encoded, but often is not.
    r"(?P<value>[^/\s@'\"]{1,256}(?:@[^/\s@'\"?#,]{1,256}){0,3})@"
)
# A command line flag that takes a secret, such as --password or --api-key.
_SECRET_FLAG = (
    r"--?(?:[\w-]{1,30}-)?(?:pass(?![\w-])|password|passwd|token|secret|api-key|apikey|access-key|auth-token|client-secret)"
    r"[\w-]{0,30}"
)
_FLAG = re.compile(
    rf"(?i)(?<![\w-])(?P<name>{_SECRET_FLAG})[^\S\n]+"
    r"(?:(?P<quote>['\"])(?P<quoted>[^\n]{1,512}?)(?P=quote)|(?P<value>(?!-)[^\s'\"\])]+))"
)
_FLAG_NOT_A_VALUE = re.compile(r"(?i)-(?:file|path|env|stdin|command|helper|from|name|id)$")
_METAVAR = re.compile(r"^(?:[A-Z][A-Z0-9_]*|string|value)$")
# The password in a documented URL format, `scheme://USER:PASSWORD@HOST`.
_URL_METAVAR = re.compile(r"^(?:PASSWORD|PASSWD|PASS)$")

# Places where a password has its own notation.
_NOTATIONS: list[tuple[str, re.Pattern[str]]] = [
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in [
        # `aws configure set aws_secret_access_key SECRET`, and the prompt of `aws configure`
        (
            "SECRET",
            r"\b(?:aws_secret_access_key[ \t]|secret access key(?: \[[^\]\n]{0,40}\])?:)[ \t]*"
            r"(?P<value>[\w/+=]{16,})",
        ),
        # `curl -u USER:SECRET`
        (
            "PASSWORD",
            r"\bcurl(?:\.exe)?[ \t][^\n]{0,400}?(?<=[ \t])(?:-u[ \t]*|--user[ \t=])['\"]?"
            r"[^\s:'\"]{1,64}:(?P<value>[^\s'\"]+)",
        ),
        # `mysql -pSECRET`, with mysql as the command: not a folder, library or container name.
        # A pair of numbers is a port mapping, as in `docker run --name mysql -p3306:3306`.
        (
            "PASSWORD",
            r"(?<![\w./\\=-])(?:[\w./\\:-]{0,200}[/\\]bin[/\\])?(?:mysql|mariadb)\w{0,20}(?:\.exe)?"
            r"[ \t][^\n|;&]{0,400}?(?<=[ \t])-p['\"]?(?P<value>(?!\d+:\d)[^\s'\"]+)",
        ),
        ("PASSWORD", r"\bsshpass[ \t]+-p[ \t]*['\"]?(?P<value>[^\s'\"]+)"),
        # openssl
        ("PASSWORD", r"[ \t]-pass(?:in|out)?[ \t]+['\"]?pass:(?P<value>[^\s'\"]+)"),
        # `htpasswd -b FILE USER SECRET`, also as -bc and similar
        (
            "PASSWORD",
            r"\bhtpasswd[ \t]+-[a-z]{0,10}b[a-z]{0,10}[ \t]+\S+[ \t]+\S+[ \t]+['\"]?"
            r"(?P<value>[^\s'\"]+)",
        ),
        # PowerShell
        (
            "PASSWORD",
            r"\bConvertTo-SecureString[ \t]+(?:-String[ \t]+['\"]?|['\"])(?P<value>[^\s'\"$]+)",
        ),
        # ODBC and ADO connection strings
        ("PASSWORD", r";[ \t]*pwd=\{?(?P<value>[^;\s'\"{}$]+)"),
        # The new value in a Terraform plan; the old one is an ordinary assignment
        ("PASSWORD", r"password\w{0,64}[ \t]*=[ \t]*\"[^\"\n]*\" -> \"(?P<value>[^\"\n]+)"),
        # A Discord bot token
        (
            "TOKEN",
            r"(?<![\w.-])(?P<value>[\w-]{24,28}\.[\w-]{6}\.[\w-]{27,40})(?![\w.-])",
        ),
        # .netrc
        (
            "PASSWORD",
            r"\b(?:machine[ \t]+\S+|default)[ \t]+login[ \t]+\S+[ \t]+password[ \t]+(?P<value>\S+)",
        ),
        # "Generated password for alex is ..."; the digit keeps prose out
        ("PASSWORD", r"\bpassword(?: for \S+)? is:?[ \t]+(?P<value>(?!\d+-)(?=\S*\d)\S{8,})"),
    ]
]
# `define('DB_PASSWORD', '...')`, `setenv("API_KEY", "...")` and similar calls.
_CALL = re.compile(
    r"(?:define|env|[sS]et|setItem|setProperty)\(\s*(['\"])(?P<name>[\w.-]{1,64})\1\s*,"
    r"\s*(['\"])(?P<value>[^'\"\n]{1,512})\3"
)

# Assignment names are found from a keyword outward, rather than with one big
# pattern, so that very long words cannot make matching slow.
_SECRET_KEYWORD = re.compile(
    r"(?i)password|passwd|passphrase|secret|token|api[_-]?key|apikey|access[_-]?key"
    r"|private[_-]?key|auth[_-]?key|credential|session[_-]?(?:id|key|token)"
)
_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")
_MAX_NAME_LENGTH = 64
# Names that contain a keyword but hold counts, file paths and similar.
_NOT_SECRET_NAME = re.compile(
    r"(?i)tokeniz|(?:^|[_.-])(?:max|num|total|n)[_.-]?tokens?$|tokens?[_.-]?(?:count|limit|len|usage|used)$"
    r"|[_.-](?:file|path|dir|url|uri|endpoint|env|type|length|len|count|size|limit|name|policy|rotation)$"
    r"|\.(?:py|rs|go|js|ts|rb|java|c|cc|cpp|h|cs|php)$"
)
# The value may be on the next line when it is quoted, or stands alone there and has
# a digit. Otherwise the next line is something else: `DB_PASSWORD=` followed by `DB_HOST=x`.
_NEXT_LINE = r"[^\S\n]*\n[^\S\n]*(?=['\"]|(?=[^\s=:]{0,200}\d)[^\s=:]{1,200}[^\S\n]*(?:\n|\Z))"
_ASSIGNMENT_TAIL = re.compile(
    r"(?P<name_quote>['\"]?)[^\S\n]*(?P<sep>:=|=>|=|:)"
    rf"(?:{_NEXT_LINE}|[^\S\n]*)"
    r"(?:(?P<quote>['\"])(?P<quoted>(?:(?!(?P=quote))[^\n]){0,512})(?P=quote)"
    r"|(?P<value><[^>\s]{0,100}>|[^\s'\",;&)}\]>]{1,512}))"
)


def label_for_name(name: str) -> str:
    lowered = name.lower()
    # Most specific first: "access_token" is a token, "AWS_SECRET_ACCESS_KEY" a secret.
    for keyword, label in (
        ("pass", "PASSWORD"),
        ("private", "PRIVATE_KEY"),
        ("apikey", "API_KEY"),
        ("api_key", "API_KEY"),
        ("api-key", "API_KEY"),
        ("token", "TOKEN"),
        ("secret", "SECRET"),
        ("session", "SESSION"),
        ("access", "ACCESS_KEY"),
        ("credential", "CREDENTIAL"),
    ):
        if keyword in lowered:
            return label
    return "SECRET"


def assignments(text: str) -> Iterator[Span]:
    """`NAME=value`, `name: value`, `"name": "value"` where NAME looks secret."""
    last_name_end = -1
    for keyword in _SECRET_KEYWORD.finditer(text):
        start, end = keyword.start(), keyword.end()
        if end <= last_name_end:
            continue  # same name as the previous keyword
        while (
            start > 0
            and keyword.start() - start < _MAX_NAME_LENGTH
            and text[start - 1] in _NAME_CHARS
        ):
            start -= 1
        while (
            end < len(text) and end - keyword.end() < _MAX_NAME_LENGTH and text[end] in _NAME_CHARS
        ):
            end += 1
        last_name_end = end
        name = text[start:end].strip(".-")
        if _NOT_SECRET_NAME.search(name):
            continue
        tail = _ASSIGNMENT_TAIL.match(text, end)
        if tail is None:
            continue
        quoted = tail.group("quote") is not None
        group = "quoted" if quoted else "value"
        value = tail.group(group)
        # In prose, "Invalid token: unexpected character" is not a secret. A bare
        # word after a colon only counts when the name looks like an identifier
        # or the value contains a digit.
        if (
            tail.group("sep") == ":"
            and not quoted
            and not re.search(r"[_.-]|[a-z][A-Z]|^[A-Z0-9]+$", name)
            and not re.search(r"\d", value)
        ):
            continue
        span = _value_span(tail, label_for_name(name), group)
        if span is not None:
            yield span


def notations(text: str) -> Iterator[Span]:
    for label, pattern in _NOTATIONS:
        for match in pattern.finditer(text):
            if span := _value_span(match, label):
                yield span


def context(text: str) -> Iterator[Span]:
    for match in _AUTH_SCHEME.finditer(text):
        label = "BASIC_AUTH" if match.group("scheme").lower() == "basic" else "TOKEN"
        if span := _value_span(match, label):
            yield span
    for match in _BEARER.finditer(text):
        if span := _value_span(match, "BEARER_TOKEN"):
            yield span
    for match in _HEADER.finditer(text):
        name = match.group("name").lower()
        # `"cookie": "^1.0.0"` is a dependency; a real cookie has a name and a value.
        if "cookie" in name and match.group("quote") and "=" not in match.group("value"):
            continue
        label = "COOKIE" if "cookie" in name else "API_KEY" if "key" in name else "TOKEN"
        if span := _value_span(match, label):
            yield span
    for match in _URL_CREDENTIALS.finditer(text):
        if _URL_METAVAR.match(match.group("value")):
            continue
        if span := _value_span(match, "PASSWORD"):
            yield span
    yield from notations(text)
    for match in _CALL.finditer(text):
        name = match.group("name")
        if not _SECRET_KEYWORD.search(name) or _NOT_SECRET_NAME.search(name):
            continue
        if span := _value_span(match, label_for_name(name)):
            yield span
    for match in _FLAG.finditer(text):
        name = match.group("name")
        group = "quoted" if match.group("quote") else "value"
        if not is_secret_flag(name) or _METAVAR.match(match.group(group)):
            continue
        if span := _value_span(match, label_for_name(name), group):
            yield span
    yield from assignments(text)


# Layer 3: entropy

ENTROPY_MIN_LENGTH = 24
ENTROPY_THRESHOLD = 4.0
# Random letters are about 19% vowels; words and identifiers are near 35-40%.
_MAX_VOWEL_RATIO = 0.3

_CANDIDATE = re.compile(r"(?<![A-Za-z0-9+=_-])[A-Za-z0-9+=_-]{24,}(?![A-Za-z0-9+=_-])")
# Digests, integrity hashes and public keys are random-looking but not secret.
_DIGEST_TOKEN = re.compile(r"(?i)^(?:sha\d{1,3}|md5|blake2b?)[-=]")
_MAX_DIGEST_CHARS = 100
_NOT_SECRET_PREFIX = re.compile(
    r"(?:sha\d{1,3}|md5|blake2b?)[-:=][A-Za-z0-9+/]*$"
    r"|(?:ssh-rsa|ssh-ed25519|ssh-dss|ecdsa-sha2-nistp\d+) $",
    re.IGNORECASE,
)
_VOWELS = frozenset("aeiouAEIOU")
# Public keys and certificates look random but are not secret.
_PUBLIC_PEM_BEGIN = re.compile(r"-----BEGIN (?![A-Z0-9 ]{0,40}PRIVATE)[A-Z0-9 ]{1,40}-----")


def _public_blocks(text: str) -> Iterator[tuple[int, int]]:
    position = 0
    while (match := _PUBLIC_PEM_BEGIN.search(text, position)) and (
        end := text.find("-----END ", match.end())
    ) != -1:
        yield match.start(), end
        position = end


def shannon_entropy(value: str) -> float:
    """Average bits of information per character."""
    if not value:
        return 0.0
    length = len(value)
    return -sum(n / length * math.log2(n / length) for n in Counter(value).values())


def looks_random(token: str) -> bool:
    core = token.rstrip("=")
    if len(core) < ENTROPY_MIN_LENGTH or core.startswith("_Z"):  # _Z: mangled symbol names
        return False
    has_lower = any(c.islower() for c in core)
    has_upper = any(c.isupper() for c in core)
    has_digit = any(c.isdigit() for c in core)
    if not (has_lower and has_upper and has_digit):
        return False  # pure hex, UUIDs, version strings and words are excluded here
    letters = [c for c in core if c.isalpha()]
    if sum(c in _VOWELS for c in letters) / len(letters) > _MAX_VOWEL_RATIO:
        return False
    return shannon_entropy(core) >= ENTROPY_THRESHOLD


def high_entropy(text: str) -> Iterator[Span]:
    public_blocks = _public_blocks(text)
    block = next(public_blocks, None)
    for match in _CANDIDATE.finditer(text):
        while block and block[1] <= match.start():
            block = next(public_blocks, None)
        if block and block[0] <= match.start():
            continue
        before = text[max(0, match.start() - _MAX_DIGEST_CHARS) : match.start()]
        if _NOT_SECRET_PREFIX.search(before):
            continue
        if _DIGEST_TOKEN.match(match.group()):
            continue
        if looks_random(match.group()):
            yield Span(match.start(), match.end(), "HIGH_ENTROPY", ENTROPY)


# Layer 4: paths


def _occurrences(text: str, needle: str) -> Iterator[int]:
    """Start offsets of `needle` that end at a path boundary."""
    position = 0
    while (index := text.find(needle, position)) != -1:
        after = index + len(needle)
        if after == len(text) or not (text[after].isalnum() or text[after] in "_.-"):
            yield index
        position = index + 1


_HOME_ROOTS = re.compile(r"(?<![\w.])(?:/home/|/Users/|[A-Za-z]:\\Users\\)(?P<user>[^/\\\s'\":]+)")
_SYSTEM_USERS = frozenset({"Shared", "Public", "Default", "All Users"})


def paths(
    text: str,
    *,
    home_dir: str | None,
    username: str | None,
    project_dir: str | None,
) -> Iterator[Span]:
    home = home_dir.rstrip("/\\") if home_dir else None
    if project_dir:
        project = project_dir.rstrip("/\\")
        separator = "\\" if "\\" in project else "/"
        inside_home = home is not None and project.startswith(home + separator)
        replacement = "~/[PROJECT]" if inside_home else "[PROJECT]"
        for index in _occurrences(text, project):
            yield Span(index, index + len(project), "PATH", PATH, replacement)
    if home:
        for index in _occurrences(text, home):
            yield Span(index, index + len(home), "PATH", PATH, "~")
    for match in _HOME_ROOTS.finditer(text):
        if match.group("user") not in _SYSTEM_USERS:
            yield Span(match.start("user"), match.end("user"), "USERNAME", PATH, "[USER]")
    if username and len(username) >= 3:
        for match in re.finditer(rf"(?<![\w]){re.escape(username)}(?![\w])", text):
            yield Span(match.start(), match.end(), "USERNAME", PATH, "[USER]")


# Argument vectors, where "--password" and its value are separate items.

_FLAG_ALONE = re.compile(rf"(?i){_SECRET_FLAG}")


def is_secret_flag(arg: str) -> bool:
    """True for an argument such as `--password` whose next argument is a secret."""
    return (
        bool(_FLAG_ALONE.fullmatch(arg))
        and not _FLAG_NOT_A_VALUE.search(arg)
        and not _NOT_SECRET_NAME.search(arg)
    )
