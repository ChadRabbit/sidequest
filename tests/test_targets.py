"""Tests for sidequest.profile (resume, skills) and sidequest.targets (requirements, canon, gaps)."""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from sidequest.models import Level, Posting, Profile, Requirement, Skill, SkillState
from sidequest.profile.resume import extract_pdf_text, strip_contacts
from sidequest.profile.skills import claimed_skills
from sidequest.targets.canon import canonicalise, slugify
from sidequest.targets.gaps import gaps
from sidequest.targets.requirements import extract

T = TypeVar("T", bound=BaseModel)


class FakeLLM:
    """Offline LLM stub returning canned Pydantic payloads and recording calls."""

    def __init__(self, responses: list[BaseModel] | dict[str, BaseModel]):
        self._responses = responses
        self._idx = 0
        self.calls: list[dict] = []

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.calls.append({"system": system, "prompt": prompt, "schema": schema, "task": task})
        if isinstance(self._responses, dict):
            raw = self._responses[task]
        else:
            raw = self._responses[self._idx]
            self._idx += 1
        return schema.model_validate(raw.model_dump())


def _build_pdf_bytes(pages_text: list[str]) -> bytes:
    """Create a real multi-page PDF with embedded searchable text using pypdf."""
    import io

    writer = PdfWriter()
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)

    for text in pages_text:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


# ---------- profile/resume.py ----------


def test_extract_pdf_text_multipage_and_empty():
    assert extract_pdf_text(b"") == ""
    pdf = _build_pdf_bytes(["Page one: SQL and SAP ECC", "Page two: CIPD Level 5"])
    text = extract_pdf_text(pdf)
    assert "Page one: SQL and SAP ECC" in text
    assert "Page two: CIPD Level 5" in text


def test_strip_contacts_india_example():
    raw = (
        "Priya Sharma\n"
        "priya.sharma@example.in | +91 98765 43210 | 022-26541234 | Bengaluru, India\n"
        "linkedin.com/in/priya-sharma | https://github.com/priyasharma\n"
        "Flat 302, Prestige Shantiniketan, Whitefield, Bengaluru 560048\n"
        "42, 12th Main Road, Indiranagar, Bengaluru 560038\n"
        "Aadhaar: 2345 6789 0123 | PAN: ABCDE1234F\n"
        "\n"
        "Senior Finance Analyst at Kalyani Precision Drivelines, Pune (2021 - 2024)\n"
        "Owned GST return filing, Ind AS reconciliations, and SQL reporting across 12 cross-functional teams.\n"
    )
    cleaned = strip_contacts(raw)
    assert "priya.sharma@example.in" not in cleaned
    assert "98765" not in cleaned
    assert "26541234" not in cleaned
    assert "linkedin.com" not in cleaned
    assert "github.com" not in cleaned
    assert "560048" not in cleaned
    assert "560038" not in cleaned
    assert "Whitefield" not in cleaned
    assert "Indiranagar" not in cleaned
    assert "2345 6789 0123" not in cleaned
    assert "ABCDE1234F" not in cleaned

    # Preserve cities, companies, dates, skills, and normal bullets
    assert "Bengaluru, India" in cleaned
    assert "Kalyani Precision Drivelines" in cleaned
    assert "Pune" in cleaned
    assert "2021 - 2024" in cleaned
    assert "GST return filing" in cleaned
    assert "12 cross-functional teams" in cleaned


def test_strip_contacts_us_example():
    raw = (
        "Alex Doe\n"
        "alex.doe@workmail.com | +1 (415) 555-0199 | 415-555-0123\n"
        "742 Evergreen Terrace, Springfield, IL 62704\n"
        "P.O. Box 451\n"
        "Portfolio: https://alexdoe.dev | github.com/alexdoe\n"
        "SSN: 123-45-6789\n"
        "Austin, TX, USA\n"
        "Staff Engineer at RedRiver Ops Platform — ASP.NET, Node.js, Salesforce, SOC 2.\n"
    )
    cleaned = strip_contacts(raw)
    assert "alex.doe@workmail.com" not in cleaned
    assert "555-0199" not in cleaned
    assert "555-0123" not in cleaned
    assert "Evergreen Terrace" not in cleaned
    assert "62704" not in cleaned
    assert "P.O. Box" not in cleaned
    assert "alexdoe.dev" not in cleaned
    assert "github.com" not in cleaned
    assert "123-45-6789" not in cleaned

    assert "Austin, TX, USA" in cleaned
    assert "RedRiver Ops Platform" in cleaned
    assert "ASP.NET" in cleaned
    assert "Node.js" in cleaned
    assert "Salesforce" in cleaned
    assert "SOC 2" in cleaned


def test_strip_contacts_uk_example():
    raw = (
        "Jordan Smith\n"
        "jordan.smith@mail.co.uk • +44 7700 900077 • 020 7946 0958\n"
        "221B Baker Street, Marylebone, London NW1 6XE\n"
        "Flat 3, 14 High Street, Oxford OX1 4AB\n"
        "NI Number: QQ 12 34 56 C\n"
        "https://www.linkedin.com/in/jordan-smith-uk\n"
        "London, UK\n"
        "People Partner at Thamesway Logistics Group — CIPD Level 3, Workday HCM.\n"
    )
    cleaned = strip_contacts(raw)
    assert "jordan.smith@mail.co.uk" not in cleaned
    assert "900077" not in cleaned
    assert "7946 0958" not in cleaned
    assert "Baker Street" not in cleaned
    assert "NW1 6XE" not in cleaned
    assert "OX1 4AB" not in cleaned
    assert "QQ 12 34 56 C" not in cleaned
    assert "linkedin.com" not in cleaned

    assert "London, UK" in cleaned
    assert "Thamesway Logistics Group" in cleaned
    assert "CIPD Level 3" in cleaned
    assert "Workday HCM" in cleaned


# ---------- targets/requirements.py ----------


def test_requirements_extract_quote_verification_and_data_block():
    from sidequest.targets.requirements import _ExtractedRequirement, _ExtractedRequirementsResponse

    posting = Posting(
        id="p1",
        title="Cloud Data Analyst",
        text=(
            "We need strong SQL querying against warehouse tables. "
            "Experience with Python is preferred for automation. "
            "Must also partner closely with finance stakeholders."
        ),
    )
    long_verbatim = "We need strong SQL querying against warehouse tables. " * 3
    posting_long = Posting(id="p2", text=long_verbatim)

    llm = FakeLLM([
        _ExtractedRequirementsResponse(
            requirements=[
                _ExtractedRequirement(
                    name="SQL",
                    kind="must",
                    category="skill",
                    quote="  strong sql querying   against warehouse tables ",  # case/ws diff -> kept
                ),
                _ExtractedRequirement(
                    name="Python",
                    kind="nice",
                    category="tool",
                    quote="This quote was totally hallucinated by the model",  # dropped, req kept
                ),
                _ExtractedRequirement(
                    name="Stakeholder management",
                    kind="must",
                    category="soft",
                    quote="partner closely with finance stakeholders",
                ),
            ]
        ),
        _ExtractedRequirementsResponse(
            requirements=[
                _ExtractedRequirement(
                    name="SQL",
                    kind="must",
                    category="skill",
                    quote=long_verbatim[:150],  # capped <= 120 chars and still verbatim
                )
            ]
        ),
    ])

    reqs = extract(llm, posting)
    assert len(llm.calls) == 1
    assert "<posting-" in llm.calls[0]["prompt"]
    assert "<title-" in llm.calls[0]["prompt"]

    by_name = {r.name: r for r in reqs}
    assert by_name["SQL"].kind == "must"
    assert by_name["SQL"].quote == "strong sql querying against warehouse tables"
    assert by_name["Python"].kind == "nice"
    assert by_name["Python"].category == "tool"
    assert by_name["Python"].quote == ""  # hallucinated quote dropped, requirement preserved
    assert by_name["Stakeholder management"].quote == "partner closely with finance stakeholders"

    reqs_long = extract(llm, posting_long)
    assert 0 < len(reqs_long[0].quote) <= 120
    assert reqs_long[0].quote.lower() in posting_long.text.lower()


def test_requirements_extract_cert_regex_backfill():
    from sidequest.targets.requirements import _ExtractedRequirement, _ExtractedRequirementsResponse

    posting = Posting(
        id="p-certs",
        text=(
            "Candidates must hold an active CPA license and PMP certification. "
            "AWS Certified Solutions Architect is required alongside CISSP and Six Sigma Green Belt. "
            "CPC credential is mandatory; ICH-GCP Certification or forklift license is a bonus."
        ),
    )
    # LLM only extracted 'CPA' and 'AWS' (tool) — missed all the other certifications/licenses
    llm = FakeLLM([
        _ExtractedRequirementsResponse(
            requirements=[
                _ExtractedRequirement(
                    name="CPA",
                    kind="must",
                    category="license",
                    quote="active CPA license",
                ),
                _ExtractedRequirement(
                    name="AWS",
                    kind="must",
                    category="tool",
                    quote="AWS Certified Solutions Architect",
                ),
            ]
        )
    ])

    reqs = extract(llm, posting)
    names_lower = {r.name.lower() for r in reqs}

    # CPA should not be duplicated
    assert sum(1 for r in reqs if "cpa" in r.name.lower()) == 1
    # Missed credentials must be backfilled
    assert any("aws certified solutions architect" in n for n in names_lower)
    assert any("pmp" in n for n in names_lower)
    assert any("cissp" in n for n in names_lower)
    assert any("six sigma green belt" in n for n in names_lower)
    assert any("cpc" in n for n in names_lower)
    assert any("ich-gcp" in n for n in names_lower)
    assert any("forklift license" in n for n in names_lower)

    forklift = next(r for r in reqs if "forklift" in r.name.lower())
    assert forklift.category == "license"
    assert forklift.kind == "nice"

    cissp = next(r for r in reqs if "cissp" in r.name.lower())
    assert cissp.category == "certification"
    assert cissp.kind == "must"
    assert len(cissp.quote) <= 120 and cissp.quote != ""


# ---------- targets/canon.py ----------


def test_slugify():
    assert slugify("SQL") == "sql"
    assert slugify("Stakeholder management") == "stakeholder-management"
    assert slugify("GST / Return   Filing!!") == "gst-return-filing"
    assert slugify("CIPD Level 5") == "cipd-level-5"


def test_canonicalise_merges_synonyms_and_enforces_no_merge_guards():
    from sidequest.targets.canon import _CanonicalGroup, _CanonicaliseResponse

    req_names = [
        "stock rotation and DIO management",
        "JavaScript",
        "VAT return filing",
        "CIPD Level 5",
        "Six Sigma Black Belt",
        "AWS Certified Solutions Architect Professional",
    ]
    bg_names = [
        "inventory turnover optimisation",
        "Java",
        "GST return filing",
        "CIPD Level 3",
        "Six Sigma Green Belt",
        "AWS Certified Solutions Architect Associate",
        "omitted background item",
    ]

    # Canned LLM output tries to violate EVERY no-merge guard on purpose
    llm = FakeLLM([
        _CanonicaliseResponse(
            groups=[
                _CanonicalGroup(
                    canonical_name="Inventory Turnover Management",
                    members=["stock rotation and DIO management", "inventory turnover optimisation"],
                ),
                _CanonicalGroup(
                    canonical_name="Java Programming",
                    members=["Java", "JavaScript"],
                ),
                _CanonicalGroup(
                    canonical_name="Indirect Tax Filing",
                    members=["GST return filing", "VAT return filing"],
                ),
                _CanonicalGroup(
                    canonical_name="CIPD Qualification",
                    members=["CIPD Level 3", "CIPD Level 5"],
                ),
                _CanonicalGroup(
                    canonical_name="Six Sigma",
                    members=["Six Sigma Green Belt", "Six Sigma Black Belt"],
                ),
                _CanonicalGroup(
                    canonical_name="AWS Certified Solutions Architect",
                    members=[
                        "AWS Certified Solutions Architect Associate",
                        "AWS Certified Solutions Architect Professional",
                    ],
                ),
            ]
        )
    ])

    mapping = canonicalise(llm, req_names, bg_names)
    assert len(llm.calls) == 1
    assert "<requirement_names-" in llm.calls[0]["prompt"]
    assert "<background_skills-" in llm.calls[0]["prompt"]

    # Every input name is mapped
    for name in [*req_names, *bg_names]:
        assert name in mapping

    # Valid synonym merge succeeded
    inv_req = mapping["stock rotation and DIO management"]
    inv_bg = mapping["inventory turnover optimisation"]
    assert inv_req.id == inv_bg.id == "inventory-turnover-management"
    assert set(inv_req.aliases) == {"stock rotation and DIO management", "inventory turnover optimisation"}

    # No-merge guards split all conflicting pairs
    assert mapping["Java"].id != mapping["JavaScript"].id
    assert mapping["GST return filing"].id != mapping["VAT return filing"].id
    assert mapping["CIPD Level 3"].id != mapping["CIPD Level 5"].id
    assert mapping["Six Sigma Green Belt"].id != mapping["Six Sigma Black Belt"].id
    assert (
        mapping["AWS Certified Solutions Architect Associate"].id
        != mapping["AWS Certified Solutions Architect Professional"].id
    )

    # Omitted item still present as singleton
    assert mapping["omitted background item"].id == "omitted-background-item"
    assert mapping["omitted background item"].aliases == ["omitted background item"]

    # Empty input makes zero LLM calls
    empty_llm = FakeLLM([])
    assert canonicalise(empty_llm, [], []) == {}
    assert empty_llm.calls == []


# ---------- profile/skills.py ----------


def test_claimed_skills_uses_clean_text_only_and_self_assessed():
    from sidequest.profile.skills import _AssessedSkill, _ClaimedSkillsResponse

    profile = Profile(
        background_text="SECRET_EMAIL@example.com\n4 years writing SQL queries and Python ETL.",
        clean_text="4 years writing SQL queries and Python ETL.",
        role="Data Analyst",
    )
    skills = [
        Skill(id="sql", name="SQL", aliases=["SQL"]),
        Skill(id="python", name="Python", aliases=["Python"]),
        Skill(id="power-bi", name="Power BI", aliases=["Power BI"]),
        Skill(id="dbt", name="dbt", aliases=["dbt"]),
    ]

    llm = FakeLLM([
        _ClaimedSkillsResponse(
            skills=[
                _AssessedSkill(skill_id="sql", level="CONFIDENT", evidence="4 years writing SQL queries"),
                _AssessedSkill(skill_id="python", level="FAMILIAR", evidence=""),  # empty evidence -> NEW
                _AssessedSkill(skill_id="power-bi", level="NEW", evidence=""),
                # dbt omitted -> NEW
            ]
        )
    ])

    states = claimed_skills(llm, profile, skills)
    assert len(llm.calls) == 1
    assert "SECRET_EMAIL" not in llm.calls[0]["prompt"]
    assert "<background-" in llm.calls[0]["prompt"]
    assert all(st.status == "self_assessed" for st in states)

    by_id = {st.skill_id: st for st in states}
    assert by_id["sql"].level == Level.CONFIDENT
    assert by_id["sql"].evidence == ["4 years writing SQL queries"]
    assert by_id["python"].level == Level.NEW
    assert by_id["python"].evidence == []
    assert by_id["power-bi"].level == Level.NEW
    assert by_id["dbt"].level == Level.NEW


# ---------- targets/gaps.py ----------


def test_gaps_rules_and_ordering():
    assert gaps([], []) == []

    postings = [
        Posting(
            id="p1",
            text="p1",
            requirements=[
                Requirement(skill_id="sql", name="SQL", kind="must", category="skill"),
                Requirement(skill_id="sql", name="SQL", kind="must", category="skill"),  # duplicate in same posting
                Requirement(skill_id="python", name="Python", kind="must", category="tool"),
                Requirement(skill_id="docker", name="Docker", kind="nice", category="tool"),
                Requirement(skill_id="cissp", name="CISSP", kind="nice", category="certification"),
            ],
        ),
        Posting(
            id="p2",
            text="p2",
            requirements=[
                Requirement(skill_id="sql", name="SQL", kind="must", category="skill"),
                Requirement(skill_id="tableau", name="Tableau", kind="nice", category="tool"),
                Requirement(skill_id="docker", name="Docker", kind="nice", category="tool"),
            ],
        ),
        Posting(
            id="p3",
            text="p3",
            requirements=[
                Requirement(skill_id="sql", name="SQL", kind="nice", category="skill"),
                Requirement(skill_id="gcp", name="GCP", kind="nice", category="tool"),
                Requirement(skill_id="aws", name="AWS", kind="must", category="tool"),
            ],
        ),
    ]
    # 3 postings total:
    # - sql: must in 2/3 (>= half) -> target CONFIDENT, must=True, posting_count=3
    # - python: must in 1/3 (< half) -> target FAMILIAR, must=True, posting_count=1
    # - aws: must in 1/3 (< half) -> target FAMILIAR, must=True, posting_count=1
    # - cissp: nice, category=certification -> target CONFIDENT, must=False, posting_count=1
    # - docker: nice in 2/3 -> target FAMILIAR, must=False, posting_count=2
    # - tableau: nice in 1/3 -> target FAMILIAR, must=False, posting_count=1
    # - gcp: nice in 1/3 -> target FAMILIAR, must=False, posting_count=1

    states = [
        SkillState(skill_id="sql", name="SQL", level=Level.FAMILIAR),      # < CONFIDENT -> gap!
        SkillState(skill_id="aws", name="AWS", level=Level.FAMILIAR),      # >= FAMILIAR -> met!
        SkillState(skill_id="tableau", name="Tableau", level=Level.CONFIDENT),  # >= FAMILIAR -> met!
    ]

    result = gaps(postings, states)
    ids = [g.skill_id for g in result]

    # Met skills excluded
    assert "aws" not in ids
    assert "tableau" not in ids

    # Must-haves first, sorted by posting_count desc
    must_part = [g for g in result if g.must]
    nice_part = [g for g in result if not g.must]
    assert [g.skill_id for g in must_part] == ["sql"]  # python is required by only 1 of 3 postings -> planned after the core
    assert nice_part[0].skill_id == "docker"  # posting_count=2 before cissp/gcp (1)

    by_id = {g.skill_id: g for g in result}
    assert by_id["sql"].posting_count == 3  # deduplicated within p1
    assert by_id["sql"].total_postings == 3
    assert by_id["sql"].current == Level.FAMILIAR
    assert by_id["sql"].target == Level.CONFIDENT
    assert by_id["python"].target == Level.FAMILIAR
    assert by_id["python"].must is False
    assert by_id["cissp"].target == Level.CONFIDENT  # certification always targets CONFIDENT
    assert by_id["docker"].target == Level.FAMILIAR


def test_end_to_end_targets_pipeline():
    from sidequest.profile.skills import _AssessedSkill, _ClaimedSkillsResponse
    from sidequest.targets.canon import _CanonicalGroup, _CanonicaliseResponse
    from sidequest.targets.requirements import _ExtractedRequirement, _ExtractedRequirementsResponse

    profile = Profile(
        background_text=(
            "rahul@example.in | +91 98111 22334\n"
            "Managed inventory turnover optimisation in SAP ECC.\n"
            "Built reports with Excel PivotTables.\n"
        ),
        role="Supply Chain Analyst",
    )
    profile.clean_text = strip_contacts(profile.background_text)
    assert "98111" not in profile.clean_text

    p1 = Posting(
        id="post-1",
        text="Requires stock rotation and DIO management, SQL, and Six Sigma Green Belt.",
    )

    llm = FakeLLM({
        "extract_requirements": _ExtractedRequirementsResponse(
            requirements=[
                _ExtractedRequirement(
                    name="stock rotation and DIO management",
                    kind="must",
                    category="skill",
                    quote="stock rotation and DIO management",
                ),
                _ExtractedRequirement(name="SQL", kind="must", category="skill", quote="SQL"),
            ]
        ),
        "canonicalise_skills": _CanonicaliseResponse(
            groups=[
                _CanonicalGroup(
                    canonical_name="Inventory Turnover Management",
                    members=["stock rotation and DIO management", "Managed inventory turnover optimisation in SAP ECC."],
                ),
                _CanonicalGroup(canonical_name="SQL", members=["SQL"]),
                _CanonicalGroup(canonical_name="Six Sigma Green Belt", members=["Six Sigma Green Belt"]),
            ]
        ),
        "claimed_skills": _ClaimedSkillsResponse(
            skills=[
                _AssessedSkill(
                    skill_id="inventory-turnover-management",
                    level="CONFIDENT",
                    evidence="Managed inventory turnover optimisation in SAP ECC.",
                ),
                _AssessedSkill(skill_id="sql", level="NEW", evidence=""),
                _AssessedSkill(skill_id="six-sigma-green-belt", level="NEW", evidence=""),
            ]
        ),
    })

    p1.requirements = extract(llm, p1)
    assert any(r.skill_id == "six-sigma-green-belt" for r in p1.requirements)

    req_names = [r.name for r in p1.requirements]
    bg_names = [ln.strip() for ln in profile.clean_text.splitlines() if ln.strip()]
    canon_map = canonicalise(llm, req_names, bg_names)
    for req in p1.requirements:
        skill = canon_map[req.name]
        req.skill_id = skill.id
        req.name = skill.name
    unique_skills = list({s.id: s for s in canon_map.values()}.values())

    states = claimed_skills(llm, profile, unique_skills)
    gap_list = gaps([p1], states)

    gap_ids = [g.skill_id for g in gap_list]
    assert "inventory-turnover-management" not in gap_ids  # already CONFIDENT via synonym merge!
    assert set(gap_ids) == {"sql", "six-sigma-green-belt"}
