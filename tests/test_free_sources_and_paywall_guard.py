"""110+ regression tests for Free-Only Sources, Paid-Job-Board URL Blocker, new JSON APIs, and fault tolerance."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from modules.job_radar.filters import evaluate_job, is_free_to_apply_url
from modules.job_radar.models import JobPosting
from modules.job_radar.pipeline import fetch_from_sources
from modules.job_radar.sources.arbeitnow import fetch_arbeitnow_jobs
from modules.job_radar.sources.ats_boards import (
    fetch_all_ats_boards,
    fetch_ashby_board,
    fetch_greenhouse_board,
    fetch_lever_board,
    load_company_boards,
)
from modules.job_radar.sources.base import SourceFetchError
from modules.job_radar.sources.himalayas import fetch_himalayas_jobs
from modules.job_radar.sources.jobicy import fetch_jobicy_jobs
from modules.job_radar.sources.remotive import fetch_remotive_jobs
from modules.job_radar.sources.workingnomads import fetch_workingnomads_jobs

REPO_ROOT = Path(__file__).resolve().parent.parent


def _mock_resp(payload: object, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.raise_for_status.return_value = None
    resp.json.return_value = payload
    return resp


def _job(url: str, title: str = "Junior AI & Python Engineer") -> JobPosting:
    return JobPosting(
        job_id="job_free_test",
        title=title,
        company="TestCorp",
        source="himalayas",
        apply_url=url,
        canonical_url=url,
        location="Worldwide",
        remote_scope="Worldwide",
        description="Build Python LLM workflows.",
    )


# ---------------------------------------------------------------------------
# 1. Paid / paywalled URL & subdomain rejection matrix (40 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "blocked_url",
    [
        "https://weworkremotely.com/remote-jobs/1",
        "https://www.weworkremotely.com/remote-jobs/acme-ai",
        "http://weworkremotely.com/categories/remote-programming-jobs",
        "https://jobs.weworkremotely.com/apply/123",
        "https://remoteok.com/remote-jobs/123",
        "https://remoteOK.com/remote-jobs/remote-dev-999",
        "https://www.remoteok.com/remote-jobs/456",
        "https://api.remoteok.com/jobs/7",
        "https://remoteok.io/remote-jobs/1",
        "https://www.remoteok.io/l/python",
        "https://flexjobs.com/publicjobs/123",
        "https://www.flexjobs.com/jobs/ai-dev",
        "https://m.flexjobs.com/job/45",
        "https://virtualvocations.com/job/123",
        "https://www.virtualvocations.com/jobs/remote-python",
        "https://remote.co/job/developer",
        "https://www.remote.co/remote-jobs/dev/",
        "https://theladders.com/job/123",
        "https://www.theladders.com/jobs/ai",
        "https://jobleads.com/en/job/123",
        "https://www.jobleads.com/job/ai-engineer",
        "https://dynamitejobs.com/company/acme/remote-job/ai",
        "https://www.dynamitejobs.com/job/99",
        "https://nodesk.co/remote-jobs/acme-python",
        "https://www.nodesk.co/remote-jobs/ml",
        "https://justremote.co/remote-developer-jobs/123",
        "https://www.justremote.co/jobs/456",
        "https://workingnotworking.com/jobs/123",
        "https://www.workingnotworking.com/projects/45",
        "https://sub.flexjobs.com/apply/1",
        "https://sub.dynamitejobs.com/job/2",
        "https://WEWORKREMOTELY.COM/remote-jobs/UPPER",
        "https://WWW.REMOTEOK.COM/job/UPPER",
        "https://www.theladders.com/job/abc?utm_source=test",
        "https://remote.co/job/xyz?ref=feed#apply",
        "https://virtualvocations.com/job/789?src=email",
        "https://jobleads.com/de/job/1",
        "https://nodesk.co/remote-jobs/dev/?trk=1",
        "https://justremote.co/remote-jobs/dev/?utm_medium=rss",
        "https://workingnotworking.com/jobs/999?source=feed",
    ],
)
def test_paid_or_paywalled_urls_hard_rejected(blocked_url: str) -> None:
    assert is_free_to_apply_url(blocked_url) is False
    fd = evaluate_job(_job(blocked_url))
    assert fd.passed is False
    assert "Paid / Paywalled Job Board" in fd.kill_reasons


# ---------------------------------------------------------------------------
# 2. Free direct-ATS & verified free public board allow matrix (30 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "free_url",
    [
        "https://boards.greenhouse.io/gitlab/jobs/12345",
        "https://job-boards.greenhouse.io/vercel/jobs/98765",
        "https://boards.greenhouse.io/huggingface/jobs/111",
        "https://boards.greenhouse.io/supabase/jobs/222",
        "https://boards.greenhouse.io/airbnb/jobs/333",
        "https://jobs.lever.co/cohere/abc-123",
        "https://jobs.lever.co/modal/def-456",
        "https://jobs.lever.co/mistral/ghi-789",
        "https://jobs.ashbyhq.com/posthog/job-1",
        "https://jobs.ashbyhq.com/linear/job-2",
        "https://jobs.ashbyhq.com/elevenlabs/job-3",
        "https://jobs.ashbyhq.com/langchain/job-4",
        "https://jobs.ashbyhq.com/ritual/job-5",
        "https://apply.workable.com/acme/j/ABCDEF/",
        "https://wellfound.com/jobs/12345-ai-engineer",
        "https://acme.breezy.hr/p/12345-python-dev",
        "https://jobs.smartrecruiters.com/Acme/12345",
        "https://acme.bamboohr.com/careers/42",
        "https://acme.recruitee.com/o/python-engineer",
        "https://acme.wd1.myworkdayjobs.com/careers/job/123",
        "https://www.ycombinator.com/companies/acme/jobs/xyz",
        "https://internshala.com/job/detail/python-dev",
        "https://remotive.com/remote-jobs/software-dev/ai-1",
        "https://jobicy.com/jobs/12345-python-engineer",
        "https://himalayas.app/companies/acme/jobs/ai-dev",
        "https://www.workingnomads.com/jobs/python-engineer",
        "https://www.arbeitnow.com/jobs/companies/acme/dev",
        "https://careers.company.com/jobs/123?ref=remoteok.com",
        "https://notflexjobs.com/careers/python",
        "https://jobs.myremote.company/openings/1",
    ],
)
def test_free_direct_ats_and_verified_boards_allowed(free_url: str) -> None:
    assert is_free_to_apply_url(free_url) is True
    fd = evaluate_job(_job(free_url))
    assert fd.passed is True, f"False rejection for {free_url}: {fd.kill_reasons}"


# ---------------------------------------------------------------------------
# 3. New free JSON API normalization & direct applicationLink tests (22 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "app_link,guid_link,expected_url",
    [
        ("https://boards.greenhouse.io/acme/jobs/1", "https://himalayas.app/jobs/wrap-1", "https://boards.greenhouse.io/acme/jobs/1"),
        ("https://jobs.ashbyhq.com/linear/2", "https://himalayas.app/jobs/wrap-2", "https://jobs.ashbyhq.com/linear/2"),
        ("https://jobs.lever.co/modal/3", "https://himalayas.app/jobs/wrap-3", "https://jobs.lever.co/modal/3"),
        ("", "https://himalayas.app/companies/acme/jobs/4", "https://himalayas.app/companies/acme/jobs/4"),
        ("not-a-url", "https://himalayas.app/companies/acme/jobs/5", "https://himalayas.app/companies/acme/jobs/5"),
    ],
)
def test_himalayas_prefers_direct_application_link(
    monkeypatch: pytest.MonkeyPatch, app_link: str, guid_link: str, expected_url: str
) -> None:
    payload = {
        "jobs": [
            {
                "title": "AI Automation Engineer",
                "companyName": "AcmeAI",
                "applicationLink": app_link,
                "guid": guid_link,
                "locationRestrictions": ["Worldwide"],
                "minSalary": 60000,
                "maxSalary": 90000,
                "currency": "USD",
                "description": "<p>Python &amp; LLM</p>",
                "categories": ["AI", "Engineering"],
                "pubDate": "2026-12-20T00:00:00Z",
            }
        ]
    }
    monkeypatch.setattr("modules.job_radar.sources.himalayas.requests.get", lambda *a, **kw: _mock_resp(payload))
    jobs = fetch_himalayas_jobs(queries=("ai",))
    assert len(jobs) == 1
    assert jobs[0].source == "himalayas"
    assert jobs[0].apply_url == expected_url
    assert jobs[0].description == "Python & LLM"
    assert jobs[0].salary_raw == "USD 60000-90000"


@pytest.mark.parametrize("tags_val", ["python, ai, llm", ["python", "rag"], ""])
def test_workingnomads_parses_exposed_jobs_json(
    monkeypatch: pytest.MonkeyPatch, tags_val: object
) -> None:
    payload = [
        {
            "title": "Python AI Dev",
            "company_name": "NomadLabs",
            "url": "https://www.workingnomads.com/jobs/python-ai-dev",
            "location": "Worldwide",
            "description": "<p>Build <b>RAG</b> agents</p>",
            "tags": tags_val,
            "category_name": "Development",
            "pub_date": "2026-12-20T12:00:00Z",
        }
    ]
    monkeypatch.setattr("modules.job_radar.sources.workingnomads.requests.get", lambda *a, **kw: _mock_resp(payload))
    jobs = fetch_workingnomads_jobs()
    assert len(jobs) == 1
    assert jobs[0].source == "workingnomads"
    assert jobs[0].description == "Build RAG agents"


@pytest.mark.parametrize("remote_flag,expected_count", [(True, 1), (False, 0), (None, 0)])
def test_arbeitnow_filters_strictly_to_remote_true(
    monkeypatch: pytest.MonkeyPatch, remote_flag: object, expected_count: int
) -> None:
    payload = {
        "data": [
            {
                "title": "Python Developer",
                "company_name": "EuroAI",
                "url": "https://www.arbeitnow.com/jobs/euroai/python",
                "location": "Remote",
                "remote": remote_flag,
                "description": "<p>FastAPI &amp; Python</p>",
                "tags": ["Python"],
                "created_at": 1700000000,
            }
        ]
    }
    monkeypatch.setattr("modules.job_radar.sources.arbeitnow.requests.get", lambda *a, **kw: _mock_resp(payload))
    jobs = fetch_arbeitnow_jobs()
    assert len(jobs) == expected_count


def test_remotive_fetches_software_dev_and_data_categories_and_dedups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_cats: list[str] = []

    def fake_get(url: str, params=None, **kw):
        seen_cats.append(params["category"])
        return _mock_resp(
            {
                "jobs": [
                    {
                        "title": "AI Data Engineer",
                        "company_name": "DataAI",
                        "url": "https://remotive.com/remote-jobs/shared-1",
                        "candidate_required_location": "Worldwide",
                        "description": "<p>Python SQL</p>",
                    },
                    {
                        "title": f"Role for {params['category']}",
                        "company_name": "CatCo",
                        "url": f"https://remotive.com/remote-jobs/{params['category']}-2",
                        "candidate_required_location": "Worldwide",
                        "description": "<p>LLM</p>",
                    },
                ]
            }
        )

    monkeypatch.setattr("modules.job_radar.sources.remotive.requests.get", fake_get)
    jobs = fetch_remotive_jobs()
    assert seen_cats == ["software-dev", "data"]
    assert len(jobs) == 3  # shared-1 deduped!


@pytest.mark.parametrize(
    "slug,provider,expected_source",
    [
        ("gitlab", "greenhouse", "greenhouse:gitlab"),
        ("zapier", "greenhouse", "greenhouse:zapier"),
        ("posthog", "ashby", "ashby:posthog"),
        ("langchain", "ashby", "ashby:langchain"),
        ("cohere", "lever", "lever:cohere"),
        ("modal", "lever", "lever:modal"),
    ],
)
def test_expanded_ats_slugs_normalize_cleanly(
    monkeypatch: pytest.MonkeyPatch, slug: str, provider: str, expected_source: str
) -> None:
    if provider == "greenhouse":
        payload = {"jobs": [{"title": "AI Eng", "absolute_url": f"https://boards.greenhouse.io/{slug}/jobs/1", "location": {"name": "Worldwide"}, "content": "Python"}]}
        monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", lambda *a, **kw: _mock_resp(payload))
        jobs = fetch_greenhouse_board(slug)
    elif provider == "lever":
        payload = [{"text": "AI Eng", "hostedUrl": f"https://jobs.lever.co/{slug}/1", "categories": {"location": "Worldwide"}, "descriptionPlain": "Python"}]
        monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", lambda *a, **kw: _mock_resp(payload))
        jobs = fetch_lever_board(slug)
    else:
        payload = {"jobs": [{"title": "AI Eng", "jobUrl": f"https://jobs.ashbyhq.com/{slug}/1", "location": "Worldwide", "isRemote": True, "descriptionPlain": "Python"}]}
        monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", lambda *a, **kw: _mock_resp(payload))
        jobs = fetch_ashby_board(slug)
    assert len(jobs) == 1
    assert jobs[0].source == expected_source


def test_company_boards_config_has_18_plus_free_ats_slugs() -> None:
    boards = load_company_boards(REPO_ROOT / "data" / "company_boards.json")
    all_slugs = set(boards["greenhouse"]) | set(boards["lever"]) | set(boards["ashby"])
    assert len(all_slugs) >= 18
    for expected in ("gitlab", "zapier", "posthog", "supabase", "linear", "elevenlabs", "cohere", "huggingface", "modal", "langchain", "cloudflare", "airbnb", "ritual"):
        assert expected in all_slugs


def test_pipeline_fetch_from_sources_excludes_wwr_and_remoteok(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("modules.job_radar.pipeline.fetch_himalayas_jobs", lambda: [])
    monkeypatch.setattr("modules.job_radar.pipeline.fetch_remotive_jobs", lambda: [])
    monkeypatch.setattr("modules.job_radar.pipeline.fetch_jobicy_jobs", lambda: [])
    monkeypatch.setattr("modules.job_radar.pipeline.fetch_workingnomads_jobs", lambda: [])
    monkeypatch.setattr("modules.job_radar.pipeline.fetch_arbeitnow_jobs", lambda: [])
    _, counts, _ = fetch_from_sources({"feeds"})
    assert "weworkremotely" not in counts
    assert "remoteok" not in counts
    for free_src in ("himalayas", "remotive", "jobicy", "workingnomads", "arbeitnow"):
        assert free_src in counts


# ---------------------------------------------------------------------------
# 4. Graceful 404 / timeout / malformed-JSON fault-tolerance tests (16 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "module_target,fn",
    [
        ("modules.job_radar.sources.himalayas.requests.get", fetch_himalayas_jobs),
        ("modules.job_radar.sources.workingnomads.requests.get", fetch_workingnomads_jobs),
        ("modules.job_radar.sources.arbeitnow.requests.get", fetch_arbeitnow_jobs),
        ("modules.job_radar.sources.jobicy.requests.get", fetch_jobicy_jobs),
    ],
)
@pytest.mark.parametrize(
    "exc",
    [
        requests.HTTPError("404 Not Found"),
        requests.Timeout("timed out"),
        requests.ConnectionError("dns failure"),
        ValueError("malformed json"),
    ],
)
def test_free_sources_raise_clean_source_fetch_error_on_faults(
    monkeypatch: pytest.MonkeyPatch, module_target: str, fn, exc: Exception
) -> None:
    def boom(*a, **kw):
        raise exc

    monkeypatch.setattr(module_target, boom)
    with pytest.raises(SourceFetchError):
        fn()


def test_ats_boards_skips_404_and_timeout_without_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    boards = tmp_path / "boards.json"
    boards.write_text(
        json.dumps(
            {
                "greenhouse": ["ok1", "dead404"],
                "lever": ["timeout1"],
                "ashby": ["ok2"],
            }
        ),
        encoding="utf-8",
    )

    def fake_get(url: str, *a, **kw):
        if "dead404" in url:
            raise requests.HTTPError("404 Not Found")
        if "timeout1" in url:
            raise requests.Timeout("read timed out")
        if "ashbyhq" in url:
            return _mock_resp({"jobs": [{"title": "ML Eng", "jobUrl": "https://jobs.ashbyhq.com/ok2/1", "location": "Worldwide", "isRemote": True, "descriptionPlain": "Python"}]})
        return _mock_resp({"jobs": [{"title": "AI Dev", "absolute_url": "https://boards.greenhouse.io/ok1/jobs/1", "location": {"name": "Worldwide"}, "content": "Python"}]})

    monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", fake_get)
    jobs, errors = fetch_all_ats_boards(boards, timeout=10.0)
    assert len(jobs) == 2
    assert "greenhouse:dead404" in errors
    assert "lever:timeout1" in errors
