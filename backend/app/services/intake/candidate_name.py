"""Find the candidate's name in CV text with rules only (no model).

Two callers use it:

* ``guess_candidate_name`` picks one name to show HR. When unsure it returns None
  (never the file name, never invented); HR can always correct the name.
* ``redaction.redact_text`` hides every name found here before CV text is stored
  or sent to a model, so it errs on the side of finding more.

How a name is found:

1. Only the top of the CV is searched (first ``max_lines`` lines with text), plus
   the lines right after a signature label at the end ("Người khai", "Ký tên").
2. Each line is cut into parts at separators (" - ", "|", "•", ",", tabs ...), so
   "Trần Văn Hùng - Backend Developer" or "Trần Văn Hùng | 0912 ..." still give
   the name part.
3. A part looks like a name when it has 2-5 capitalised words, no digits or
   contact details, and no heading, job-title or place word.
4. A part starting with a Vietnamese family name (Nguyễn, Trần, Hồ ...) is a name
   anywhere in the top lines. Any other name-shaped part (e.g. "John Smith") is
   accepted only as the first line of the CV, after headings such as
   "CURRICULUM VITAE".
"""

from __future__ import annotations

import re
import unicodedata

_PAGE_MARKER = re.compile(r"--- Page \d+ ---")
_NOT_A_NAME = re.compile(r"@|https?://|www\.|linkedin|github|\d|\[|\]")
_SEPARATORS = re.compile(r"\s+[-–—]\s+|\s*[|•·,;/\t()]\s*|\s{3,}")
# Titles before a name are not part of it: "Mr. Trần Văn Hùng".
_HONORIFIC = re.compile(r"(?i)^(?:mr|mrs|ms|miss|dr|prof)\.?\s+")
# Contact details cut a line into parts too: "Trần Văn Hùng hung@x.vn" -> "Trần Văn Hùng".
_CONTACT = re.compile(r"\S+@\S+|https?://\S+|www\.\S+|\+?\d[\d .()\-]{6,}\d")
# "Họ và tên: X", "Tên: X", "Full name: X" (the same labels redaction removes).
NAME_LABEL = re.compile(
    r"(?im)^\s*(?:full\s*name|candidate\s*name|name|(?:họ\s*(?:và\s*)?)?tên(?:\s*ứng\s*viên)?|"
    r"(?:ho\s*(?:va\s*)?)?ten(?:\s*ung\s*vien)?)\s*[:：-]\s*([^\n|,;]+)"
)
# Section headings: the name comes before them, so the top-of-CV search stops here.
# A capitalised phrase under "Kỹ năng" or "Dự án" ("Lý Thuyết Đồ Thị") is not the candidate.
_SECTION = re.compile(
    r"(?i)^\s*(?:kinh\s+nghiệm|kỹ\s+năng|dự\s+án|học\s+vấn|chứng\s+chỉ|hoạt\s+động|giải\s+thưởng|"
    r"quá\s+trình|người\s+tham\s+chiếu|work\s+experience|experience|employment|skills?|projects?|education|"
    r"certifications?|activities|awards|references)\b[^\n]{0,30}$"
)
_SIGNATURE = re.compile(
    r"(?i)^\s*(?:người\s+khai|người\s+làm\s+đơn|người\s+cam\s+đoan|người\s+viết|"
    r"ký\s+(?:và\s+)?ghi\s+rõ\s+họ\s+tên|ký\s+tên|trân\s+trọng|kính\s+thư|signature|signed(?:\s+by)?|"
    r"(?:yours\s+)?(?:sincerely|faithfully|truly)|(?:best|kind|warm)?\s*regards)"
    r"\b[^:\n]*:?\s*(.*)$"
)

# Vietnamese family names, written without accents (see fold()). Covers almost all people.
VIETNAMESE_SURNAMES = frozenset(
    """
nguyen tran le pham hoang huynh phan vu vo dang bui do ho ngo duong ly truong dinh mai trinh dao doan
lam luong ha ta cao chu chau quach luu thai kieu la ton tang giang khuc khong kim lac lo mac nghiem ong
phung tieu to trieu vuong vi ung au bach banh dam diep han hua hong khuu lai lieu lu ninh nong phi sam
thach than tong tu uong luc man lang cung cu cong nhu hau hoa kha khuat lieu loc nham quang thieu tieu
""".split()
)

# Whole words that never belong to a person's name (compared without accents).
_STOP_WORDS = frozenset(
    """
curriculum vitae resume cv profile summary objective objectives contact education experience experiences
skills skill projects project references reference career history personal information info details about
overview qualifications qualification certificates certificate certifications awards award interests hobbies
languages language activities achievements achievement competence competencies areas key work employment
page city street district province vietnam hanoi saigon university college school institute academy company
group corporation ltd jsc inc co team department faculty
engineer developer manager analyst designer senior junior lead intern internship specialist expert researcher
owner tester consultant director architect scientist officer executive administrator backend frontend fullstack
software data product business hygienist nurse teacher lecturer accountant assistant coordinator chef sales
marketing customer service technician programmer devops security cloud web mobile email phone address
platform system systems app application lab labs logistics solutions solution technology technologies tech
studio network networks digital global international holdings services
""".split()
)

# Vietnamese phrases (headings, job titles, places) that look like capitalised words.
# Compared without accents on whole words, so they never hit a single given name.
_STOP_PHRASES = tuple(
    " " + p + " "
    for p in """
kinh nghiem|hoc van|ky nang|muc tieu|thong tin|ca nhan|du an|chung chi|hoat dong|so thich|tham chieu|lien he|
gioi thieu|ban than|lam viec|nghe nghiep|dao tao|trinh do|ngoai ngu|giai thuong|cong ty|dai hoc|hoc vien|
truong dai|ky su|lap trinh|chuyen vien|nhan vien|truong phong|pho phong|giam doc|thuc tap|quan ly|ke toan|
giao vien|giang vien|bac si|ho so|so yeu|ly lich|ung vien|ha noi|ho chi minh|chi minh|da nang|hai phong|
can tho|viet nam|thanh pho|tp hcm|xin cam doan|cam doan|nguoi khai|ly thuyet|do thi|co so du lieu|
he thong|phan mem|ung dung|nen tang|giai phap|cong nghe|tri tue
""".replace("\n", "").split("|")
)
# Place words that are only stop words with their accents (folded they clash with names: Quận/Quân).
_STOP_ACCENTED = frozenset({"quận", "phường", "huyện", "tỉnh", "xã", "đường", "phố", "ngõ"})

# Lines skipped when looking for "the first line of the CV".
_TOP_HEADINGS = frozenset(
    {
        "curriculum vitae",
        "cv",
        "resume",
        "profile",
        "personal information",
        "personal details",
        "ho so ung vien",
        "so yeu ly lich",
        "thong tin ca nhan",
        "ly lich",
        "ho so",
        "ly lich trich ngang",
    }
)


def fold(value: str) -> str:
    """Lower case, Vietnamese accents removed ("Đỗ Hồng" -> "do hong")."""
    value = unicodedata.normalize("NFD", value.replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in value if unicodedata.category(ch) != "Mn").lower()


def _clean(part: str) -> str:
    """Collapse spaces and trim punctuation/OCR noise ("~ Trần Văn Hùng ~") at both ends."""
    part = re.sub(r"\s+", " ", part).strip()
    part = re.sub(r"^[^\w]+|[^\w.]+$", "", part).strip(" .")
    return _HONORIFIC.sub("", part)


def _name_shaped(part: str) -> bool:
    """2-5 capitalised words with no digits, contact details, headings, titles or places."""
    if not part or len(part) > 60 or _NOT_A_NAME.search(part):
        return False
    words = part.split(" ")
    if not 2 <= len(words) <= 5:
        return False
    if not all(w.replace("-", "").replace("'", "").replace(".", "").isalpha() for w in words):
        return False
    if not (part == part.upper() or all(w[:1].isupper() for w in words)):
        return False
    folded_words = [fold(w).strip(".") for w in words]
    if any(w in _STOP_WORDS for w in folded_words):
        return False
    if any(w.lower() in _STOP_ACCENTED for w in words):
        return False
    padded = " " + " ".join(folded_words) + " "
    return not any(p in padded for p in _STOP_PHRASES)


def has_vietnamese_surname(name: str) -> bool:
    words = fold(name).split()
    return bool(words) and words[0] in VIETNAMESE_SURNAMES


def _title_case(name: str) -> str:
    return " ".join(w[:1].upper() + w[1:].lower() if w == w.upper() else w for w in name.split(" "))


def _top_lines(cv_text: str, max_lines: int) -> list[str]:
    lines = []
    for line in cv_text.splitlines():
        line = line.strip()
        if not line or _PAGE_MARKER.fullmatch(line):
            continue
        lines.append(line)
        if len(lines) >= max_lines:
            break
    return lines


def find_candidate_names(cv_text: str | None, max_lines: int = 12) -> list[str]:
    """Every likely candidate name, best first. Used for redaction (all) and display (first)."""
    if not cv_text:
        return []
    # PDF text can come decomposed (letter + combining accent); compose it so words are letters.
    cv_text = unicodedata.normalize("NFC", cv_text)
    found: list[str] = []

    def add(name: str) -> None:
        if name not in found:
            found.append(name)

    # A labelled name ("Họ và tên: X") is the most reliable.
    for match in NAME_LABEL.finditer(cv_text):
        part = _clean(match.group(1))
        if _name_shaped(part):
            add(part)
    lines = _top_lines(cv_text, max_lines)
    # Stop at the first section heading ("Kinh nghiệm", "Skills"): the name comes before it.
    cut = next((i for i, l in enumerate(lines) if _SECTION.match(l)), len(lines))
    header = lines[:cut]
    # The first line of the CV that is not a heading may be a name without a family name we know.
    first = next((l for l in header if fold(_clean(l)) not in _TOP_HEADINGS), None)
    if first is not None and _name_shaped(_clean(first)):
        add(_clean(first))
    for line in header:
        for part in _SEPARATORS.split(_CONTACT.sub("|", line)):
            part = _clean(part)
            if _name_shaped(part) and has_vietnamese_surname(part):
                add(part)
    # Nothing yet: a name-shaped line among the first few ("Data Analyst / Maria Garcia").
    if not found:
        for line in header[:4]:
            part = _clean(line)
            if fold(part) not in _TOP_HEADINGS and _name_shaped(part):
                add(part)
                break
    # Signature at the end: "Người khai: X", or the name on one of the next lines.
    all_lines = [l.strip() for l in cv_text.splitlines() if l.strip()]
    for i, line in enumerate(all_lines):
        match = _SIGNATURE.match(line)
        if not match:
            continue
        # A signature sits at the end; elsewhere ("Xác nhận yêu cầu ...") only a Vietnamese name counts.
        near_end = i >= len(all_lines) - 6
        for candidate in [match.group(1)] + all_lines[i + 1 : i + 4]:
            part = _clean(candidate or "")
            if _name_shaped(part) and (near_end or has_vietnamese_surname(part)):
                add(part)
                break
    return found


def guess_candidate_name(cv_text: str | None, max_lines: int = 8) -> str | None:
    """The candidate's name for display, or None when no line looks like one."""
    names = find_candidate_names(cv_text, max_lines=max_lines)
    return _title_case(names[0]) if names else None
