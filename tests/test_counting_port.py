import copy
import json
from pathlib import Path

import pytest

from counting import (merge_works, rollup_institutions, assign_homes,
                             fractional_counts, merge_funders, is_notable)


def work(wid, year, institutions, author="A1", title=None):
    return {"id": wid, "display_name": title or wid, "publication_year": year,
            "type": "article", "cited_by_count": 1,
            "authorships": [{"author": {"id": author, "display_name": author},
                            "institutions": [{"id": i} for i in institutions]}]}



def test_shared_doi_merges_even_with_different_title_and_no_author():
    a, b = work("W1", 2020, []), work("W2", 2021, [], "A2")
    b["authorships"] = []  # No author evidence conflicts with the DOI.
    a["doi"], b["doi"] = "https://doi.org/10.1/ABC", "doi:10.1/abc"
    assert len(merge_works([a, b])[0]) == 1


def test_title_alone_does_not_merge_unrelated_people_or_empty_titles():
    a, b = work("W1", 2020, []), work("W2", 2021, [], "A2")
    a["display_name"] = b["display_name"] = "The reefs of work"
    assert len(merge_works([a, b])[0]) == 2
    a["display_name"] = b["display_name"] = ""
    b["authorships"] = a["authorships"]
    assert len(merge_works([a, b])[0]) == 2


def test_stopwords_and_punctuation_merge_with_author_overlap():
    a, b = work("W1", 2020, []), work("W2", 2021, [])
    a["display_name"], b["display_name"] = "The Corals: and Growth", "Corals & growth"
    assert len(merge_works([a, b])[0]) == 1


def test_rollup_child_but_never_university_system_or_ministry():
    institutions = {
        "Ic": {"id": "Ic", "display_name": "Reef Centre", "type": "facility", "lineage": ["Ic", "Iu", "Is"]},
        "Iu": {"id": "Iu", "display_name": "University of California Berkeley", "type": "education", "lineage": ["Iu", "Is"]},
        "Is": {"id": "Is", "display_name": "University of California System", "type": "education", "lineage": ["Is"]},
        "Il": {"id": "Il", "display_name": "National Lab", "type": "facility", "lineage": ["Il", "Im"]},
        "Im": {"id": "Im", "display_name": "Ministry of Education", "type": "government", "lineage": ["Im"]}}
    mapping, report = rollup_institutions(institutions, {})
    assert mapping["Ic"] == "Iu"
    assert mapping["Iu"] == "Iu"
    assert mapping["Il"] == "Il"
    assert report["institutions_rolled_up"] == 1


def test_missing_parent_stays_separate_and_is_reported():
    mapping, report = rollup_institutions({"Ic": {"id": "Ic", "type": "facility", "lineage": ["Ic", "Ix"]}}, {})
    assert mapping["Ic"] == "Ic"
    assert report["missing_parents"] == ["Ix"]


def test_one_home_for_hhmi_mgh_harvard_elsi_author():
    papers = [work("W1", 2020, ["HHMI", "MGH"]), work("W2", 2023, ["Harvard"]), work("W3", 2026, ["ELSI"])]
    homes, report = assign_homes(papers, {"HHMI": "HHMI", "MGH": "Harvard", "Harvard": "Harvard", "ELSI": "Tokyo"})
    assert homes == {"A1": "Tokyo"}
    assert report["authors_multiple_affiliations"] == 1


def test_home_ties_use_frequency_then_stable_id():
    papers = [work("W1", 2020, ["Ib"]), work("W2", 2026, ["Ia", "Ib"])]
    assert assign_homes(papers, {})[0] == {"A1": "Ib"}
    assert assign_homes([papers[1]], {})[0] == {"A1": "Ia"}


def test_fractional_counts_collapse_children_and_sum_to_one():
    paper = work("W1", 2020, ["Ic", "Ia", "Ib", "Ib"])
    counts = fractional_counts([paper, work("W2", 2021, [])], {"Ic": "Ia"})
    assert counts["Ia"] == {"fractional": .5, "raw": 1, "citations": .5}
    assert counts["Ib"] == {"fractional": .5, "raw": 1, "citations": .5}
    assert sum(x["fractional"] for x in counts.values()) == pytest.approx(1)


def test_funders_merge_id_then_normalised_name_and_keep_audit():
    records = [{"id": "F1", "display_name": "Example Foundation"},
               {"id": "F1", "display_name": "Example Foundation, Inc."},
               {"id": "F2", "display_name": "EXAMPLE FOUNDATION"},
               {"id": "F3", "display_name": "Other Funder"}]
    funders, mapping, report = merge_funders(records)
    assert len(funders) == 2
    assert mapping["F1"] == mapping["F2"]
    assert report["funders_merged"] == 1
    assert report["funder_merges"]


def test_fwci_alternative_does_not_require_top_one_percent():
    assert is_notable({'cited_by_count':20, 'fwci':10}, 10)
    assert not is_notable({'cited_by_count':19, 'fwci':10}, 10)
    assert not is_notable({}, 10)


def test_unordered_lineage_uses_ancestry_and_retains_joint_units():
    institutions = {
        'Ichild': {'id': 'Ichild', 'display_name': 'Centre', 'type': 'facility', 'lineage': ['Iroot', 'Ichild', 'Imid']},
        'Imid': {'id': 'Imid', 'display_name': 'School', 'type': 'education', 'lineage': ['Imid', 'Iroot']},
        'Iroot': {'id': 'Iroot', 'display_name': 'University', 'type': 'education', 'lineage': ['Iroot']},
        'Iother': {'id': 'Iother', 'display_name': 'Another University', 'type': 'education', 'lineage': ['Iother']},
        'Ijoint': {'id': 'Ijoint', 'display_name': 'Joint Centre', 'type': 'facility', 'lineage': ['Iother', 'Ijoint', 'Iroot']}}
    mapping, report = rollup_institutions(institutions, {})
    assert mapping['Ichild'] == 'Iroot'
    assert mapping['Imid'] == 'Iroot'
    assert mapping['Ijoint'] == 'Ijoint'
    assert report['ambiguous_parents'][0]['child_id'] == 'Ijoint'


def test_rollup_respects_campus_location_and_known_umbrella_ids():
    institutions = {
        'Ic': {'id': 'Ic', 'type': 'education', 'display_name': 'University Malaysia', 'country_code': 'MY', 'geo': {'city': 'Subang Jaya'}, 'lineage': ['Ic', 'Ip']},
        'Ip': {'id': 'Ip', 'type': 'education', 'display_name': 'University Australia', 'country_code': 'AU', 'geo': {'city': 'Melbourne'}, 'lineage': ['Ip']},
        'Il': {'id': 'Il', 'type': 'facility', 'display_name': 'Lab', 'country_code': 'FR', 'lineage': ['Il', 'Iu', 'Is']},
        'Iu': {'id': 'Iu', 'type': 'education', 'display_name': 'University', 'country_code': 'FR', 'lineage': ['Iu', 'Is']},
        'Is': {'id': 'Is', 'type': 'education', 'display_name': 'University Federation', 'country_code': 'FR', 'lineage': ['Is']}}
    mapping, _ = rollup_institutions(institutions, {'rollup': {'blocked_parent_ids': ['Is']}})
    assert mapping['Ic'] == 'Ic'
    assert mapping['Il'] == 'Iu'
    assert mapping['Iu'] == 'Iu'


def test_multiple_raw_affiliations_are_reported_even_after_rollup():
    _, report = assign_homes([work('W1', 2026, ['Ic', 'Ip'])], {'Ic': 'Ip'})
    assert report['authors_multiple_affiliations'] == 1
    assert report['authors_multiple_rolled_affiliations'] == 0


def test_notable_requires_explicit_flag_or_fwci_and_citation_floor():
    assert is_notable({'cited_by_count':50, 'citation_normalized_percentile':{'value':.985,'is_in_top_1_percent':True}},10)
    assert not is_notable({'cited_by_count':50, 'citation_normalized_percentile':{'value':.99,'is_in_top_1_percent':False}},10)


def test_lab_stays_with_its_overseas_campus():
    institutions = {
        'L': {'id': 'L', 'display_name': 'Lab', 'type': 'facility', 'country_code': 'MY', 'lineage': ['L', 'C', 'U']},
        'C': {'id': 'C', 'display_name': 'Campus', 'type': 'education', 'country_code': 'MY', 'lineage': ['C', 'U']},
        'U': {'id': 'U', 'display_name': 'University', 'type': 'education', 'country_code': 'AU', 'lineage': ['U']}}
    mapping, _ = rollup_institutions(institutions, {})
    assert mapping['C'] == 'C'
    assert mapping['L'] == 'C'


def test_internal_periods_and_apostrophes_do_not_split_words():
    a, b = work('W1', 2020, []), work('W2', 2021, [])
    a['display_name'] = "Reefs and U.S. Workers’ Wages"
    b['display_name'] = "Reefs and US Workers Wages"
    assert len(merge_works([a, b])[0]) == 1


def test_national_government_is_not_a_research_parent():
    institutions = {'L': {'id': 'L', 'type': 'facility', 'display_name': 'National Research Agency', 'lineage': ['L','G']},
                    'G': {'id': 'G', 'type': 'government', 'display_name': 'Australian Government', 'lineage': ['G']}}
    config = None
    assert rollup_institutions(institutions, config)[0]['L'] == 'L'


def test_latest_paper_without_affiliation_uses_latest_eligible_year():
    papers = [work('W1', 2020, ['Iold']), work('W2', 2026, [])]
    homes, report = assign_homes(papers, {})
    assert homes['A1'] == 'Iold'
    assert report['authors_without_home'] == 0
