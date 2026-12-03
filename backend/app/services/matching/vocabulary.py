"""Vocabulary and text normalisation for the deterministic matcher: aliases, section headings, cue words,
degree and language ranks. Changing anything here changes match results, so bump
``DETERMINISTIC_RULES_VERSION`` with it."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.core.config import settings

RULES_VERSION = settings.DETERMINISTIC_RULES_VERSION
_MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]

# Canonical concept -> accepted surface forms.  Keys and values are compared
# after normalize_text(), so accents/case/punctuation do not matter.
TERM_ALIASES: dict[str, tuple[str, ...]] = {
    "javascript": ("javascript", "js"),
    "typescript": ("typescript", "ts"),
    "nodejs": ("nodejs", "node js", "node"),
    "react": ("react", "reactjs", "react js"),
    "angular": ("angular", "angularjs"),
    "vue": ("vue", "vuejs", "vue js"),
    "python": ("python",),
    "java": ("java",),
    "golang": ("golang", "go language"),
    "rust": ("rust",),
    "sql": ("sql", "structured query language"),
    "postgresql": ("postgresql", "postgres"),
    "mysql": ("mysql",),
    "mongodb": ("mongodb", "mongo"),
    "redis": ("redis",),
    "docker": ("docker",),
    "kubernetes": ("kubernetes", "k8s"),
    "aws": ("aws", "amazon web services"),
    "gcp": ("gcp", "google cloud", "google cloud platform"),
    "azure": ("azure", "microsoft azure"),
    "machine learning": ("machine learning", "ml"),
    "deep learning": ("deep learning",),
    "natural language processing": ("natural language processing", "nlp"),
    "data analysis": ("data analysis", "data analytics"),
    "microsoft excel": ("microsoft excel", "excel"),
    "power bi": ("power bi",),
    "testing": ("testing", "test automation", "automated testing", "qa"),
    "selenium": ("selenium",),
    "fastapi": ("fastapi",),
    "django": ("django",),
    "flask": ("flask",),
    "spring": ("spring", "spring boot"),
    "dotnet": ("dotnet", "dot net", "asp net"),
    "csharp": ("csharp", "c sharp"),
    "cplusplus": ("cplusplus", "c plus plus"),
    "english": ("english", "tieng anh"),
    "vietnamese": ("vietnamese", "tieng viet"),
    "japanese": ("japanese", "tieng nhat"),
    "korean": ("korean", "tieng han"),
    "chinese": ("chinese", "tieng trung", "mandarin"),
    "french": ("french", "tieng phap"),
    "german": ("german", "tieng duc"),
}

_ALIAS_TO_CANONICAL: dict[str, str] = {}
for _canonical, _variants in TERM_ALIASES.items():
    _ALIAS_TO_CANONICAL[_canonical] = _canonical
    for _variant in _variants:
        _ALIAS_TO_CANONICAL[_variant] = _canonical

SECTION_HEADINGS: dict[str, str] = {
    "summary": "SUMMARY",
    "professional summary": "SUMMARY",
    "profile": "SUMMARY",
    "objective": "SUMMARY",
    "career objective": "SUMMARY",
    "tom tat": "SUMMARY",
    "muc tieu nghe nghiep": "SUMMARY",
    "work experience": "WORK",
    "professional experience": "WORK",
    "employment history": "WORK",
    "work history": "WORK",
    "career history": "WORK",
    "experience": "WORK",
    "kinh nghiem": "WORK",
    "kinh nghiem lam viec": "WORK",
    "projects": "PROJECT",
    "project experience": "PROJECT",
    "selected projects": "PROJECT",
    "personal projects": "PROJECT",
    "du an": "PROJECT",
    "skills": "SKILL",
    "technical skills": "SKILL",
    "core skills": "SKILL",
    "technical expertise": "SKILL",
    "competencies": "SKILL",
    "core competencies": "SKILL",
    "ky nang": "SKILL",
    "ky nang ky thuat": "SKILL",
    "education": "EDUCATION",
    "academic background": "EDUCATION",
    "educational background": "EDUCATION",
    "hoc van": "EDUCATION",
    "trinh do hoc van": "EDUCATION",
    "certifications": "CERTIFICATION",
    "certification": "CERTIFICATION",
    "certificates": "CERTIFICATION",
    "certificate": "CERTIFICATION",
    "licenses": "CERTIFICATION",
    "chung chi": "CERTIFICATION",
    "languages": "LANGUAGE",
    "language": "LANGUAGE",
    "language skills": "LANGUAGE",
    "language proficiency": "LANGUAGE",
    "ngoai ngu": "LANGUAGE",
}

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "candidate",
    "candidates",
    "can",
    "capability",
    "degree",
    "developer",
    "development",
    "engineer",
    "experience",
    "experienced",
    "for",
    "from",
    "in",
    "including",
    "is",
    "knowledge",
    "level",
    "minimum",
    "of",
    "on",
    "or",
    "plus",
    "proficiency",
    "proficient",
    "proven",
    "required",
    "requirement",
    "requirements",
    "skill",
    "skills",
    "strong",
    "the",
    "to",
    "using",
    "with",
    "work",
    "working",
    "year",
    "years",
    "nam",
    "kinh",
    "nghiem",
    "ky",
    "nang",
    "ung",
    "vien",
    "co",
    "trong",
    "va",
    "voi",
    "ve",
    "cac",
    "duoc",
    "cho",
    "tu",
}

GENERIC_TERMS = {
    "bachelor",
    "master",
    "phd",
    "degree",
    "university",
    "college",
    "school",
    "certificate",
    "certification",
    "certified",
    "license",
    "language",
    "english",
    "vietnamese",
    "japanese",
    "korean",
    "chinese",
    "french",
    "german",
}

LANGUAGE_NAMES = (
    "english",
    "vietnamese",
    "japanese",
    "korean",
    "chinese",
    "mandarin",
    "french",
    "german",
    "spanish",
)

# Negation cues are compared after normalize_text(), so Vietnamese cues are
# written without diacritics ("khong" = không, "chua" = chưa).  A keyword
# that only appears after one of these cues is absence evidence, not proof
# that the candidate has the skill.
NEGATION_CUES = (
    "does not",
    "do not",
    "did not",
    "is not",
    "are not",
    "was not",
    "were not",
    "doesnt",
    "dont",
    "didnt",
    "isnt",
    "arent",
    "wasnt",
    "werent",
    "cannot",
    "never",
    "without",
    "no",
    "not",
    "none",
    "lack",
    "lacking",
    "khong co",
    "chua co",
    "khong",
    "chua",
    "thieu",
)
CONTRAST_CUES = ("but", "however", "instead", "nhung", "tuy nhien")
# Trailing uncertainty ("Docker remains unclear") is also absence evidence,
# even though the cue appears after the keyword.
UNCERTAIN_CUES = (
    "remain unclear",
    "remains unclear",
    "is unclear",
    "are unclear",
    "still unclear",
    "chua ro",
    "khong ro",
)

DEGREE_PATTERNS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (5, ("phd", "ph d", "doctorate", "doctoral degree", "tien si")),
    (4, ("master", "masters", "msc", "m sc", "mba", "meng", "m eng", "mtech", "m tech", "thac si")),
    # "B.Eng." / "B.Sc." normalize to "b eng" / "b sc"; "ky su" is the
    # Vietnamese engineering degree, a bachelor-level qualification.
    (3, ("bachelor", "bachelors", "bsc", "b sc", "beng", "b eng", "btech", "b tech", "bs", "ba", "cu nhan", "ky su")),
    (2, ("associate degree", "cao dang")),
    (1, ("high school", "thpt", "trung hoc pho thong")),
)

# Words that describe a requirement rather than its field: "3+ years of
# experience in Data Engineering" names the field "data engineering";
# "Bachelor's degree in IT or a related field" names "it".
FIELD_FILLER = {
    "related",
    "field",
    "fields",
    "equivalent",
    "similar",
    "relevant",
    "relevent",
    "area",
    "areas",
    "discipline",
    "major",
    "majors",
    "background",
    "s",
    "professional",
    "hands",
    "on",
    "hands-on",
    "industry",
    "practical",
    "total",
    "least",
    "at",
    "over",
    "more",
    "than",
    "preferred",
    "preferably",
    "ideally",
    "good",
    "solid",
    "plus",
    "nganh",
    "chuyen",
    "lien",
    "quan",
    "tuong",
    "duong",
    "it's",
    "e",
    "g",
    "eg",
    "etc",
    "such",
    "like",
    "bang",
    "dai",
    "hoc",
    "tot",
    "nghiep",
    "toi",
    "thieu",
    "tren",
    "building",
    "build",
    "developing",
    "designing",
    "implementing",
    "maintaining",
    "managing",
    "leading",
    "delivering",
    "education",
    "educational",
    "qualification",
    "qualifications",
    "academic",
    "trinh",
    "do",
    "van",
}
# A lone word like these is a degree title or umbrella word, not a field:
# "Bachelor of Science in Accounting" must not satisfy "Data Science".
WEAK_FIELD_WORDS = {
    "science",
    "sciences",
    "arts",
    "art",
    "technology",
    "engineering",
    "information",
    "management",
    "system",
    "systems",
    "business",
    "studies",
    "data",
    "it",
    "s",
}
# Short field abbreviations and the spelled-out forms a CV may use instead.
FIELD_ABBREVIATIONS: dict[str, tuple[str, ...]] = {
    "it": ("information technology", "cong nghe thong tin", "cntt"),
    "cs": ("computer science", "khoa hoc may tinh", "khmt"),
    "cntt": ("information technology", "cong nghe thong tin"),
    "khmt": ("computer science", "khoa hoc may tinh"),
    # English field names and their Vietnamese / abbreviated forms.
    "information technology": ("it", "cong nghe thong tin", "cntt"),
    "computer science": ("cs", "khoa hoc may tinh", "khmt"),
    "software engineering": ("ky thuat phan mem", "cong nghe phan mem"),
    "data science": ("khoa hoc du lieu",),
}
# Fields of one family: a CV naming any of them evidences a criterion naming another
# ("Computer Science, AI" is met by a degree in Information Technology or Software Engineering).
# Deliberately narrow; unrelated fields (Marketing, Accounting) never join it.
IT_FAMILY_FIELDS: tuple[str, ...] = (
    "computer science",
    "information technology",
    "software engineering",
    "data science",
    "computer engineering",
    "informatics",
    "artificial intelligence",
    "khoa hoc may tinh",
    "cong nghe thong tin",
    "ky thuat phan mem",
    "cong nghe phan mem",
    "khoa hoc du lieu",
    "ky thuat may tinh",
    "tin hoc",
    "cntt",
    "khmt",
    "tri tue nhan tao",
)
_FIELD_SPLIT = re.compile(r"[,;/()]|\b(?:or|and|hoac|va|in|of|trong|ve)\b", re.IGNORECASE)
_FIELD_SUFFIXES = ("ing", "ers", "er", "ed", "s")


_ABBREVIATION = re.compile(r"(?:[A-Za-z]{1,2}\.)+[A-Za-z]{0,4}\.?")


def _is_abbreviation_period(text: str, index: int) -> bool:
    """True for a period inside or ending a dotted abbreviation."""
    if index + 1 < len(text) and text[index + 1].isalpha():
        return True  # "B.Eng": the period is followed directly by a letter
    start = index
    while start > 0 and (text[start - 1].isalpha() or text[start - 1] == "."):
        start -= 1
    word = text[start : index + 1]
    return word.count(".") >= 2 and _ABBREVIATION.fullmatch(word) is not None


def _field_stem(token: str) -> str:
    """Crude stem so "engineer", "engineers" and "engineering" compare equal."""
    for _ in range(2):
        for suffix in _FIELD_SUFFIXES:
            if len(token) > len(suffix) + 3 and token.endswith(suffix):
                token = token[: -len(suffix)]
                break
        else:
            break
    return token


CEFR_RANK = {"a1": 1, "a2": 2, "b1": 3, "b2": 4, "c1": 5, "c2": 6}
QUALITATIVE_LANGUAGE_RANK = {
    "basic": 1,
    "elementary": 2,
    "intermediate": 3,
    "professional": 4,
    "fluent": 5,
    "advanced": 5,
    "native": 6,
    "bilingual": 6,
}


def normalize_text(value: Any) -> str:
    """Normalize for deterministic lexical matching.

    Accents are removed and punctuation becomes whitespace.  A few symbols
    with semantic value (C++, C#, .NET, Node.js) are expanded first so they
    do not collapse into meaningless one-letter tokens.
    """
    text = str(value or "").lower().replace("đ", "d")
    text = re.sub(r"c\+\+", " cplusplus ", text)
    text = re.sub(r"c#", " csharp ", text)
    text = re.sub(r"(?<![a-z0-9])\.net(?![a-z0-9])", " dotnet ", text)
    text = re.sub(r"node\.js", " nodejs ", text)
    text = re.sub(r"react\.js", " reactjs ", text)
    text = re.sub(r"vue\.js", " vuejs ", text)
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    alnum = "".join(ch if ch.isalnum() else " " for ch in without_accents)
    return " ".join(alnum.split())


def _accentless_lower(value: Any) -> str:
    """Lowercase and strip accents without touching digits or punctuation.

    Duration phrases such as Vietnamese "5 năm" must still match the
    accent-free cue "nam", while decimal values ("7.5 years") keep their
    separator for the numeric patterns.
    """
    lowered = str(value or "").lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFKD", lowered)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _contains_phrase(normalized_text: str, phrase: str) -> bool:
    phrase = normalize_text(phrase)
    if not phrase:
        return False
    return f" {phrase} " in f" {normalized_text} "
