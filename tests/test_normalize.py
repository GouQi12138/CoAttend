from neurips_network_matcher.normalize import (
    compare_affiliations,
    compare_names,
    extract_company_from_headline,
    normalize_name,
)


def test_normalize_name_strips_diacritics_titles_credentials_and_pronouns():
    assert normalize_name("Félix Moreau") == "felix moreau"
    assert normalize_name("Dr. Patrick Müller, Ph.D. (he/him)") == "patrick muller"
    assert normalize_name("Prof. Rémi Laurent, MBA 🚀") == "remi laurent"
    assert normalize_name("Jean-Luc Picard, Jr.") == "jean luc picard"


def test_compare_names_variants_and_short_name_guard():
    assert compare_names("Félix Moreau", "Felix Moreau") == (100.0, "exact")

    score_rev, kind_rev = compare_names("Zhang Wei", "Wei Zhang")
    assert kind_rev == "reordered" and score_rev >= 95.0

    score_mid, kind_mid = compare_names("John M. Doe", "John Michael Doe")
    assert kind_mid == "middle_initial" and score_mid >= 95.0

    score_mid2, kind_mid2 = compare_names("John Michael Doe", "John Doe")
    assert kind_mid2 == "middle_name" and score_mid2 >= 95.0

    # Space-split Romanized names (e.g. "Weijia Chen" vs "Wei Jia Chen")
    score_sp, kind_sp = compare_names("Weijia Chen", "Wei Jia Chen")
    assert kind_sp == "spacing_variant" and score_sp >= 95.0

    score_sp_rev, kind_sp_rev = compare_names("Chen Weijia", "Wei Jia Chen")
    assert kind_sp_rev == "reordered_spacing" and score_sp_rev >= 95.0

    # Short similar names must NOT false-positive match
    assert compare_names("Wei Li", "Wei Lu")[0] == 0.0
    assert compare_names("Jun Chen", "Jun Cheng")[0] == 0.0


def test_compare_affiliations_aliases_parent_brands_and_generic_guard():
    assert compare_affiliations("MIT", "Massachusetts Institute of Technology")[1] is True
    assert compare_affiliations("MSR", "Microsoft")[1] is True
    assert compare_affiliations("Google", "Google DeepMind")[1] is True
    assert compare_affiliations("Meta", "Meta (FAIR)")[1] is True
    assert compare_affiliations("UC Berkeley", "University of California, Berkeley")[1] is True
    assert compare_affiliations("UC Berkeley", "UC Berkeley &amp; Amazon")[1] is True
    assert compare_affiliations("MIT", "MIT &amp; University of Haifa")[1] is True
    assert compare_affiliations("Inria", "Inria, Ecole Normale Superieure")[1] is True

    # Generic tokens like "University" or "Research" must NEVER cause false positives
    assert compare_affiliations("Stanford University", "Harvard University")[1] is False
    assert compare_affiliations("Google Research", "Microsoft Research")[1] is False
    assert compare_affiliations("OpenAI", "Anthropic")[1] is False


def test_extract_company_from_headline():
    assert (
        extract_company_from_headline("Senior Researcher at Microsoft Research | NeurIPS")
        == "Microsoft Research"
    )
    assert (
        extract_company_from_headline("PhD Student @ Stanford University (ex-Google)")
        == "Stanford University"
    )
    assert (
        extract_company_from_headline("Staff Research Scientist | Google DeepMind")
        == "Google DeepMind"
    )
    assert extract_company_from_headline("Research Scientist | OpenAI | ex-Meta") == "OpenAI"
    assert extract_company_from_headline("PhD Student | Machine Learning Researcher") == ""
