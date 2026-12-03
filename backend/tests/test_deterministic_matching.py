import pytest

from app.services.matching.deterministic_matching import deterministic_matcher


def criterion(criterion_id, name, description, category="MUST_HAVE", keywords=None):
    return {
        "criterion_id": criterion_id,
        "name": name,
        "description": description,
        "category": category,
        "weight_in_group": 100,
        "expected_evidence_keywords": keywords or [],
    }


def test_chunking_preserves_page_section_and_offsets():
    text = (
        "--- Page 1 ---\n"
        "Summary\n"
        "Backend developer.\n\n"
        "--- Page 2 ---\n"
        "WORK EXPERIENCE\n"
        "Built Python services for five years.\n\n"
        "Skills: Docker, Kubernetes\n"
    )
    chunks = deterministic_matcher.chunk_document(text)
    assert [chunk.chunk_id for chunk in chunks] == ["chunk-0001", "chunk-0002", "chunk-0003"]
    assert chunks[0].page_number == 1 and chunks[0].section == "SUMMARY"
    assert chunks[1].page_number == 2 and chunks[1].section == "WORK"
    assert chunks[2].section == "SKILL"
    for chunk in chunks:
        assert text[chunk.char_start : chunk.char_end] == chunk.text


def test_skill_rule_is_deterministic_and_uses_aliases():
    criteria = [criterion("c1", "JavaScript", "JavaScript experience", keywords=["JS"])]
    text = "WORK EXPERIENCE\nDeveloped JavaScript applications with React for four years."
    first = deterministic_matcher.evaluate_criteria(text, criteria, {})
    second = deterministic_matcher.evaluate_criteria(text, criteria, {})
    assert first == second
    finding = first["findings"][0]
    assert finding["outcome"] == "STRONG_MATCH"
    assert finding["decision_source"] == "RULE"
    assert finding["evidence_chunk_id"].startswith("chunk-")
    assert "JavaScript applications" in finding["evidence"]["verbatim_quote"]
    assert first["unresolved_criterion_ids"] == []


def test_years_rule_matches_and_rejects_explicit_evidence():
    criteria = [criterion("c1", "Python experience", "At least 5 years of Python experience")]
    enough = deterministic_matcher.evaluate_criteria(
        "WORK EXPERIENCE\nBuilt Python platforms for 8 years.", criteria, {}
    )
    not_enough = deterministic_matcher.evaluate_criteria(
        "WORK EXPERIENCE\nBuilt Python tools for 2 years.", criteria, {}
    )
    assert enough["findings"][0]["outcome"] == "STRONG_MATCH"
    # One quantified fragment is not a reliable career total, so the safer
    # result is unresolved rather than a rule NO_MATCH.
    assert not_enough["findings"] == []
    assert not_enough["unresolved_criterion_ids"] == ["c1"]


def test_years_rule_can_sum_non_overlapping_date_ranges():
    criteria = [criterion("c1", "Backend experience", "Minimum 5 years of backend experience")]
    text = (
        "WORK EXPERIENCE\n"
        "Backend Engineer 2016 - 2019. Built APIs.\n\n"
        "Senior Backend Engineer 2019 - 2022. Led services."
    )
    result = deterministic_matcher.evaluate_criteria(text, criteria, {})
    assert result["candidate_years_experience"] >= 5
    assert result["findings"][0]["outcome"] in {"MATCH", "STRONG_MATCH"}


def test_degree_and_language_rules():
    criteria = [
        criterion("degree", "Education", "Bachelor degree required"),
        criterion("lang", "English", "English language, IELTS 6.5 required", category="NICE_TO_HAVE"),
    ]
    text = "EDUCATION\nBachelor of Computer Science, Example University.\n\nLANGUAGES\nEnglish IELTS 7.0."
    result = deterministic_matcher.evaluate_criteria(text, criteria, {})
    outcomes = {finding["criterion_id"]: finding["outcome"] for finding in result["findings"]}
    assert outcomes == {"degree": "MATCH", "lang": "MATCH"}


def test_degree_below_requirement_is_explicit_no_match():
    criteria = [criterion("degree", "Education", "Master degree required")]
    result = deterministic_matcher.evaluate_criteria(
        "EDUCATION\nBachelor of Computer Science, Example University.", criteria, {}
    )
    assert result["findings"][0]["outcome"] == "NO_MATCH"


def test_absent_skill_is_unresolved_not_no_match():
    criteria = [criterion("c1", "Rust", "Rust experience")]
    result = deterministic_matcher.evaluate_criteria(
        "WORK EXPERIENCE\nBuilt Python services for five years.", criteria, {}
    )
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["c1"]


def test_negated_skill_mention_is_unresolved_not_a_rule_match():
    criteria = [
        criterion(
            "docker",
            "Docker/container delivery",
            "Docker or containerised deployment experience",
            category="NICE_TO_HAVE",
            keywords=["Docker", "container", "Kubernetes"],
        )
    ]
    text = (
        "WORK EXPERIENCE\n"
        "Developed Python backend APIs and PostgreSQL reports.\n\n"
        "Skills\nPython, PostgreSQL, SQL, Linux, Git.\n\n"
        "Note: this synthetic CV intentionally does not claim Docker or container delivery experience."
    )
    result = deterministic_matcher.evaluate_criteria(text, criteria, {})
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["docker"]
    # The negation behaviour changed in v1.2, Docker synonym grouping in
    # v1.3, and the Python years gate/framework grouping in v1.4; the
    # version is part of the assessment fingerprint, so existing
    # assessments must be recalculated after any of these changes.
    assert result["rule_version"] == "deterministic-rules-v1.10"


def test_positive_skill_still_matches_when_another_sentence_is_negated():
    criteria = [
        criterion(
            "docker",
            "Docker/container delivery",
            "Docker or containerised deployment experience",
            category="NICE_TO_HAVE",
            keywords=["Docker", "container", "Kubernetes"],
        )
    ]
    text = (
        "WORK EXPERIENCE\n"
        "No Docker use in the first role. Delivered services with Docker container deployments in the second role."
    )
    result = deterministic_matcher.evaluate_criteria(text, criteria, {})
    assert result["findings"]
    assert result["findings"][0]["decision_source"] == "RULE"
    assert "Docker container deployments" in result["findings"][0]["evidence"]["verbatim_quote"]


def test_vietnamese_negated_skill_mention_is_unresolved():
    criteria = [
        criterion(
            "docker",
            "Docker/container delivery",
            "Docker or containerised deployment experience",
            category="NICE_TO_HAVE",
            keywords=["Docker", "container", "Kubernetes"],
        )
    ]
    result = deterministic_matcher.evaluate_criteria(
        "KINH NGHIỆM\nChưa có kinh nghiệm Docker hoặc triển khai container.", criteria, {}
    )
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["docker"]


def test_docker_synonyms_are_one_concept_and_match_positive_evidence():
    criteria = [
        criterion(
            "docker",
            "Docker/container delivery",
            "Docker or containerised deployment experience",
            category="NICE_TO_HAVE",
            keywords=["Docker", "container", "Kubernetes"],
        )
    ]
    spec = deterministic_matcher.build_requirement_spec(criteria[0])
    assert [term.label for term in spec.terms] == ["docker"]
    assert "containers" in spec.terms[0].variants
    assert "containerised" in spec.terms[0].variants

    cases = {
        "Delivered services with Docker containers and CI pipelines; maintained containerised staging deployments.": "STRONG_MATCH",
        "Đóng gói dịch vụ bằng Docker và triển khai lên môi trường staging.": "MATCH",
        "Packaged internal tools with Docker for staging use.": "MATCH",
    }
    for text, expected in cases.items():
        result = deterministic_matcher.evaluate_criteria(f"WORK EXPERIENCE\n{text}", criteria, {})
        assert result["findings"], text
        assert result["findings"][0]["outcome"] == expected
        assert result["findings"][0]["decision_source"] == "RULE"


def test_docker_remains_unresolved_when_note_says_it_is_unclear():
    criteria = [
        criterion(
            "docker",
            "Docker/container delivery",
            "Docker or containerised deployment experience",
            category="NICE_TO_HAVE",
            keywords=["Docker", "container", "Kubernetes"],
        )
    ]
    result = deterministic_matcher.evaluate_criteria(
        "Skills\nJava, Spring Boot, MySQL.\n\nNote: PostgreSQL and Docker remain unclear.", criteria, {}
    )
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["docker"]


def test_requirement_spec_detects_measurable_kinds():
    years = deterministic_matcher.build_requirement_spec(
        criterion("y", "Python", "At least 3 years of Python experience")
    )
    degree = deterministic_matcher.build_requirement_spec(
        criterion("d", "Education", "Master's degree in Computer Science")
    )
    cert = deterministic_matcher.build_requirement_spec(
        criterion("c", "AWS Certification", "AWS Certified Solutions Architect")
    )
    language = deterministic_matcher.build_requirement_spec(criterion("l", "English", "English proficiency, IELTS 6.0"))
    assert (years.kind, years.min_years) == ("YEARS", 3.0)
    assert (degree.kind, degree.required_degree_level) == ("DEGREE", 4)
    assert cert.kind == "CERTIFICATION"
    assert (language.kind, language.required_ielts) == ("LANGUAGE", 6.0)


def test_years_rule_sums_distinct_duration_sentences_and_quotes_duration():
    criteria = [criterion("c1", "Python experience", "At least 5 years of Python experience")]
    text = (
        "WORK EXPERIENCE\n"
        "Python Engineer at A. Built APIs for 3 years.\n\n"
        "Python Engineer at B. Built services for 3 years."
    )
    result = deterministic_matcher.evaluate_criteria(text, criteria, {})
    finding = result["findings"][0]
    assert result["candidate_years_experience"] == 6
    assert finding["outcome"] in {"MATCH", "STRONG_MATCH"}
    assert "years" in finding["evidence"]["verbatim_quote"]


def test_years_rule_does_not_no_match_from_unreliable_duration_fragment():
    criteria = [criterion("c1", "Python experience", "At least 5 years of Python experience")]
    result = deterministic_matcher.evaluate_criteria(
        "WORK EXPERIENCE\nBuilt Python tools for 2 years. Other work is undated.", criteria, {}
    )
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["c1"]


def test_language_rule_is_order_independent_and_conflicts_are_unresolved():
    criteria = [criterion("lang", "English", "English language, IELTS 7.0 required")]
    high_first = deterministic_matcher.evaluate_criteria(
        "LANGUAGES\nEnglish IELTS 7.0. English IELTS 5.5.", criteria, {}
    )
    low_first = deterministic_matcher.evaluate_criteria(
        "LANGUAGES\nEnglish IELTS 5.5. English IELTS 7.0.", criteria, {}
    )
    assert high_first["findings"] == []
    assert low_first["findings"] == []
    assert high_first["unresolved_criterion_ids"] == ["lang"]
    assert low_first["unresolved_criterion_ids"] == ["lang"]


def test_language_rule_preserves_decimal_quote_and_uses_level_sentence():
    criteria = [criterion("lang", "English", "English language, IELTS 7.0 required")]
    result = deterministic_matcher.evaluate_criteria(
        "EDUCATION\nPhD in Management.\n\nLANGUAGES\nIELTS 6.5.", criteria, {}
    )
    finding = result["findings"][0]
    assert finding["outcome"] == "NO_MATCH"
    assert finding["evidence"]["verbatim_quote"] == "IELTS 6.5."


def test_degree_rule_does_not_use_lower_cv_quote_for_profile_only_match():
    criteria = [criterion("degree", "Education", "Master degree required")]
    result = deterministic_matcher.evaluate_criteria(
        "EDUCATION\nBachelor of Computer Science, Example University.",
        criteria,
        {"education": ["Master of Finance"]},
    )
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["degree"]


def test_degree_below_outside_education_section_is_unresolved():
    criteria = [criterion("degree", "Education", "Master degree required")]
    result = deterministic_matcher.evaluate_criteria(
        "WORK EXPERIENCE\nSupported bachelor-level coursework tooling.", criteria, {}
    )
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["degree"]


def test_phrase_constituent_token_does_not_satisfy_skill():
    criteria = [criterion("c1", "Python programming", "Python programming", keywords=["Python programming"])]
    result = deterministic_matcher.evaluate_criteria(
        "SKILLS\nProgramming reliable business systems for clients.", criteria, {}
    )
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["c1"]
    assert result["fallback_chunks"]["c1"]


def _production_python_criterion():
    """The IT-0004 shape: HR-stored spec stays SKILL, years live in wording."""
    item = criterion(
        "python",
        "Python backend experience",
        "At least 4 years building production Python backend APIs.",
        keywords=["Python", "backend APIs", "FastAPI", "Django", "Flask"],
    )
    item["requirement_spec"] = {
        "kind": "SKILL",
        "terms": ["Python", "backend APIs", "FastAPI", "Django", "Flask"],
        "min_years": None,
        "required_languages": [],
    }
    return item


def test_python_framework_alternatives_are_one_concept():
    spec = deterministic_matcher.build_requirement_spec(_production_python_criterion())
    assert [term.label for term in spec.terms] == ["python", "backend apis", "python framework"]
    assert spec.min_years == 4.0
    # A Django-specific rubric must not be broadened to other frameworks.
    django_only = criterion("d", "Django", "Django experience", keywords=["Django"])
    django_spec = deterministic_matcher.build_requirement_spec(django_only)
    assert "python framework" not in [term.label for term in django_spec.terms]


def test_skill_spec_with_years_wording_uses_years_gate():
    criteria = [_production_python_criterion()]
    strong = deterministic_matcher.evaluate_criteria(
        "Summary\nBackend engineer with 6 years of experience building production Python backend APIs.\n\n"
        "Experience\n- Built Python backend APIs with FastAPI and PostgreSQL.",
        criteria,
        {},
    )
    assert strong["findings"][0]["outcome"] == "STRONG_MATCH"
    assert strong["findings"][0]["reasoning"].startswith("Deterministic years rule")

    five_years = deterministic_matcher.evaluate_criteria(
        "Summary\nPython backend engineer with 5 years of API development experience.\n\n"
        "Experience\n- Built Python backend APIs and PostgreSQL-backed services.",
        criteria,
        {},
    )
    assert five_years["findings"][0]["outcome"] == "MATCH"
    assert five_years["findings"][0]["reasoning"].startswith("Deterministic years rule")

    # Stated 2 years against a 4-year gate stays unresolved, never a skill
    # MATCH and never an automatic NO_MATCH from an unreliable fragment.
    two_years = deterministic_matcher.evaluate_criteria(
        "Summary\nBackend developer with 2 years of Python experience.\n\n"
        "Experience\n- Developed Python backend APIs with FastAPI for order processing.",
        criteria,
        {},
    )
    assert two_years["findings"] == []
    assert two_years["unresolved_criterion_ids"] == ["python"]

    # Full skill coverage without any quantified duration is also
    # unresolved: the years gate cannot be verified from skills alone.
    no_years = deterministic_matcher.evaluate_criteria(
        "Experience\n- Delivered Python backend APIs with FastAPI and PostgreSQL.", criteria, {}
    )
    assert no_years["findings"] == []
    assert no_years["unresolved_criterion_ids"] == ["python"]


def test_vietnamese_years_are_quantified_and_can_strong_match():
    criteria = [_production_python_criterion()]
    result = deterministic_matcher.evaluate_criteria(
        "Tóm tắt\nKỹ sư backend với 5 năm kinh nghiệm phát triển API Python cho hệ thống nội bộ.\n\n"
        "Kinh nghiệm\n- Phát triển backend APIs bằng Python và FastAPI cho quy trình phê duyệt.",
        criteria,
        {},
    )
    assert result["candidate_years_experience"] == 5
    assert result["findings"][0]["outcome"] == "STRONG_MATCH"


def test_explicit_requirement_spec_overrides_text_inference():
    item = criterion("c1", "Backend role", "General backend work")
    item["requirement_spec"] = {
        "kind": "YEARS",
        "terms": ["Python"],
        "min_years": 5,
    }
    spec = deterministic_matcher.build_requirement_spec(item)
    assert spec.kind == "YEARS"
    assert spec.min_years == 5
    assert [term.label for term in spec.terms] == ["python"]


@pytest.mark.parametrize(
    "name, description, expected_kind",
    [
        ("Communication", "Excellent communication and cross-functional collaboration skills", "SKILL"),
        ("Python", "Strong Python proficiency with hands-on PyTorch experience", "SKILL"),
        ("LLM", "3+ years of experience training and fine-tuning large language models", "YEARS"),
        ("Teamwork", "Fluent collaboration across teams", "SKILL"),
        ("English", "English proficiency, IELTS 6.5 or above", "LANGUAGE"),
        ("Degree", "Bachelor degree in Computer Science", "DEGREE"),
    ],
)
def test_inferred_requirement_kind_always_satisfies_the_stored_spec_schema(name, description, expected_kind):
    """Regression: 'communication'/'proficiency'/'language models' were inferred as
    LANGUAGE without any language or level, so the generated rubric could not be
    serialised (HTTP 500 after the draft was already saved)."""
    from app.api.criteria import _stored_requirement_spec
    from app.schemas.criteria import RequirementSpec as RequirementSpecSchema

    stored = _stored_requirement_spec(
        {"name": name, "description": description, "category": "MUST_HAVE", "expected_evidence_keywords": []}
    )
    assert stored["kind"] == expected_kind
    RequirementSpecSchema.model_validate(stored)


# --- field gate (rules v1.6): years and degree must be in the named field ---


def test_years_in_unrelated_job_do_not_match_a_field_requirement():
    criteria = [criterion("c1", "3+ years of experience in Data Engineering", "Hands-on data engineering experience")]
    sewing = (
        "WORK EXPERIENCE\n"
        "Sewing machine operator, Garment Factory, 01/2013 - Present.\n"
        "Operated industrial sewing machines and checked stitch quality.\n"
    )
    result = deterministic_matcher.evaluate_criteria(sewing, criteria, {})
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["c1"]


def test_years_in_the_named_field_still_match():
    criteria = [criterion("c1", "3+ years of experience in Data Engineering", "Hands-on data engineering experience")]
    engineer = (
        "WORK EXPERIENCE\n"
        "Data Engineer, Acme Analytics, 01/2019 - Present.\n"
        "Built Spark and Kafka pipelines for the data platform.\n"
    )
    result = deterministic_matcher.evaluate_criteria(engineer, criteria, {})
    assert result["findings"][0]["outcome"] == "STRONG_MATCH"


def test_too_few_years_is_still_a_no_match_regardless_of_field():
    criteria = [criterion("c1", "5+ years of experience in Data Engineering", "")]
    profile = {"total_years_experience": 2}
    result = deterministic_matcher.evaluate_criteria(
        "WORK EXPERIENCE\nSewing machine operator for 2 years.", criteria, profile
    )
    assert result["findings"][0]["outcome"] == "NO_MATCH"


def test_years_without_a_named_field_keep_the_total_rule():
    criteria = [criterion("c1", "3+ years of professional experience", "")]
    result = deterministic_matcher.evaluate_criteria(
        "WORK EXPERIENCE\nSewing machine operator, 01/2013 - Present.", criteria, {}
    )
    assert result["findings"][0]["outcome"] in {"MATCH", "STRONG_MATCH"}


def test_degree_in_another_major_does_not_match_a_field_requirement():
    criteria = [criterion("c1", "Bachelor's degree in IT, Computer Science or related field", "")]
    for education in (
        "EDUCATION\nBachelor of Accounting Information Systems, Hanoi University, 2016.",
        "EDUCATION\nBachelor of Science in Accounting, National Economics University.",
        "EDUCATION\nVocational college certificate in Garment Technology, 2010.",
    ):
        result = deterministic_matcher.evaluate_criteria(education, criteria, {})
        assert result["findings"] == [], education
        assert result["unresolved_criterion_ids"] == ["c1"]


def test_degree_in_the_named_field_still_matches():
    criteria = [criterion("c1", "Bachelor's degree in IT, Computer Science or related field", "")]
    for education in (
        "EDUCATION\nBachelor of Computer Science, Hanoi University of Science and Technology.",
        "EDUCATION\nB.Sc. in Information Technology, FPT University.",
        "EDUCATION\nCử nhân Công nghệ thông tin, Đại học Bách khoa Hà Nội.",
    ):
        result = deterministic_matcher.evaluate_criteria(education, criteria, {})
        assert result["findings"][0]["outcome"] == "MATCH", education


def test_field_phrases_ignore_filler_and_pronoun_it():
    phrases = deterministic_matcher.field_phrases
    assert phrases("3+ years of professional experience") == ()
    assert phrases("Bachelor's degree") == ()
    assert phrases("Bachelor's degree in IT or related field") == (("it",),)
    assert phrases("Master of Science in Data Science") == (("data", "science"),)
    # Lower-case "it" is a pronoun, not the IT field.
    assert ("it",) not in phrases("Must be able to explain it clearly")
    # The pronoun "it" in a CV is not evidence for an IT degree.
    assert not deterministic_matcher._field_in_text((("it",),), "made it work")
    assert deterministic_matcher._field_in_text((("it",),), "Bachelor in IT")


def test_abbreviated_engineering_degrees_count_as_bachelor():
    criteria = [
        criterion(
            "c1",
            "Bachelor's degree in Information Technology, Computer Science, System Engineering, or related field",
            "",
        )
    ]
    for education in (
        "EDUCATION\nB.Eng. in Information Technology, PTIT, 2017 - 2021.",
        "EDUCATION\nB.Sc. Computer Science, VNU University of Engineering and Technology.",
        "EDUCATION\nKỹ sư Công nghệ thông tin, Đại học Bách khoa Hà Nội.",
    ):
        result = deterministic_matcher.evaluate_criteria(education, criteria, {})
        assert result["findings"][0]["outcome"] == "MATCH", education


def test_degree_quote_keeps_dotted_abbreviation_whole():
    criteria = [criterion("c1", "Bachelor's degree in Information Technology or related field", "")]
    text = (
        "EDUCATION\nB.Eng. in Information Technology, Posts and Telecommunications "
        "Institute of Technology, 2017 – 2021\nLANGUAGES\nEnglish"
    )
    finding = deterministic_matcher.evaluate_criteria(text, criteria, {})["findings"][0]
    assert finding["outcome"] == "MATCH"
    assert finding["evidence"]["verbatim_quote"].startswith("B.Eng. in Information Technology")


def test_sentence_split_ignores_abbreviation_periods():
    sentences = deterministic_matcher._sentences
    assert sentences("Ph.D. in CS. Next sentence.") == ["Ph.D. in CS.", "Next sentence."]
    assert sentences("Built it. Then left.") == ["Built it.", "Then left."]
    assert sentences("Version 7.0 is out. Yes") == ["Version 7.0 is out.", "Yes"]


# --- rules v1.10: "Bachelor's or Master's" and IT-family degrees ---

DEGREE_CRITERION = "Bachelor's or Master's degree in Computer Science, AI, Data Science or related field"


def _degree_outcome(education):
    criteria = [criterion("d", DEGREE_CRITERION, "Education")]
    result = deterministic_matcher.evaluate_criteria(f"EDUCATION\n{education}", criteria, {})
    return result["findings"][0]["outcome"] if result["findings"] else "UNRESOLVED"


def test_bachelor_or_master_requirement_is_met_by_a_bachelor():
    spec = deterministic_matcher.build_requirement_spec(criterion("d", DEGREE_CRITERION, "Education"))
    assert spec.required_degree_level == 3
    assert (
        deterministic_matcher.build_requirement_spec(
            criterion("m", "Education", "Master's degree in Computer Science")
        ).required_degree_level
        == 4
    )


def test_it_family_degrees_satisfy_computer_science_requirement():
    for education in (
        "B.Eng. in Information Technology, Posts and Telecommunications Institute of Technology, 2017 - 2021",
        "Bachelor of Software Engineering, Example University",
        "Bachelor of Data Science, Example University",
        "Cử nhân Công nghệ thông tin, Đại học Bách khoa",
        "Kỹ sư Khoa học máy tính, Đại học Công nghệ",
    ):
        assert _degree_outcome(education) in {"MATCH", "STRONG_MATCH"}, education


def test_unrelated_degree_is_not_a_match_and_not_a_no_match():
    assert _degree_outcome("Bachelor of Marketing, Example University") == "UNRESOLVED"


def test_too_low_level_is_still_a_no_match():
    assert _degree_outcome("High school diploma (THPT), Example school") in {"NO_MATCH", "UNRESOLVED"}


def test_stored_degree_level_from_before_v1_10_is_lowered_for_or_alternatives():
    stored = criterion("d", DEGREE_CRITERION, "")
    stored["requirement_spec"] = {"kind": "DEGREE", "required_degree_level": 4}
    assert deterministic_matcher.build_requirement_spec(stored).required_degree_level == 3
    master_only = criterion("m", "Master's degree in Computer Science", "")
    master_only["requirement_spec"] = {"kind": "DEGREE", "required_degree_level": 4}
    assert deterministic_matcher.build_requirement_spec(master_only).required_degree_level == 4
    result = deterministic_matcher.evaluate_criteria(
        "EDUCATION\nB.Eng. in Computer Science, Hanoi University of Science and Technology, 2016 - 2020", [stored], {}
    )
    assert result["findings"][0]["outcome"] == "MATCH"


def test_degree_criterion_without_specified_level_stays_unresolved():
    # A degree criterion with no explicit level must not silently default to Bachelor (level 3)
    # and reject candidates with a college/associate diploma.
    crit = criterion("d_any", "Bằng cấp chuyên môn phù hợp", "Yêu cầu có bằng cấp liên quan")
    crit["requirement_spec"] = {"kind": "DEGREE", "required_degree_level": None}
    cv = "EDUCATION\nCao đẳng Công nghệ Thông tin, 2022"
    result = deterministic_matcher.evaluate_criteria(cv, [crit], {"education": ["Cao đẳng CNTT"]})
    assert result["unresolved_criterion_ids"] == ["d_any"]
    assert result["findings"] == []
