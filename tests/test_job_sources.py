"""Tests for Stage 2 job_radar source connectors (mocked HTTP, error isolation, HTML stripping)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from modules.job_radar.sources.ats_boards import (
    fetch_all_ats_boards,
    fetch_ashby_board,
    fetch_greenhouse_board,
    fetch_lever_board,
    load_company_boards,
)
from modules.job_radar.sources.base import SourceFetchError, strip_html
from modules.job_radar.sources.jobicy import fetch_jobicy_jobs
from modules.job_radar.sources.jobspy_adapter import fetch_jobspy_jobs, is_jobspy_available
from modules.job_radar.sources.remoteok import fetch_remoteok_jobs
from modules.job_radar.sources.remotive import fetch_remotive_jobs
from modules.job_radar.sources.weworkremotely import fetch_weworkremotely_jobs

REPO_ROOT = Path(__file__).resolve().parent.parent


def _mock_json_resp(payload: object, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.raise_for_status.return_value = None
    resp.json.return_value = payload
    return resp


def _mock_bytes_resp(content: bytes) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.raise_for_status.return_value = None
    resp.content = content
    return resp


@pytest.mark.parametrize(
    "raw_html,expected_sub",
    [
        ("<p>Hello &amp; <b>World</b></p>", "Hello & World"),
        ("<div>Python<br/>LLM &lt;RAG&gt;</div>", "Python LLM <RAG>"),
        ("<ul><li>Item 1</li><li>Item 2</li></ul>", "Item 1 Item 2"),
        ("&nbsp;&quot;Remote&quot;&nbsp;", '"Remote"'),
        ("", ""),
    ],
)
def test_strip_html_and_entities(raw_html: str, expected_sub: str) -> None:
    assert strip_html(raw_html) == expected_sub


def test_company_boards_seeded_with_12_plus_slugs() -> None:
    boards = load_company_boards(REPO_ROOT / "data" / "company_boards.json")
    total = len(boards["greenhouse"]) + len(boards["lever"]) + len(boards["ashby"])
    assert total >= 12
    assert len(boards["greenhouse"]) >= 4
    assert len(boards["lever"]) >= 3
    assert len(boards["ashby"]) >= 4


def test_remotive_parses_valid_json(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "jobs": [
            {
                "title": "Python AI Engineer",
                "company_name": "Acme AI",
                "url": "https://remotive.com/remote-jobs/123?utm_source=feed",
                "candidate_required_location": "Worldwide",
                "salary": "$60k - $80k",
                "description": "<p>Build <b>RAG</b> pipelines</p>",
                "tags": ["python", "ai"],
                "category": "Software Dev",
                "publication_date": "2026-12-10T10:00:00",
            }
        ]
    }
    monkeypatch.setattr("modules.job_radar.sources.remotive.requests.get", lambda *a, **kw: _mock_json_resp(payload))
    jobs = fetch_remotive_jobs()
    assert len(jobs) == 1
    assert jobs[0].source == "remotive"
    assert jobs[0].description == "Build RAG pipelines"
    assert "utm_source" not in jobs[0].canonical_url


@pytest.mark.parametrize(
    "exc",
    [
        requests.HTTPError("429 Too Many Requests"),
        requests.HTTPError("500 Server Error"),
        requests.Timeout("timed out"),
        requests.ConnectionError("offline"),
    ],
)
def test_remotive_http_errors_raise_source_fetch_error(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    def boom(*a, **kw):
        raise exc

    monkeypatch.setattr("modules.job_radar.sources.remotive.requests.get", boom)
    with pytest.raises(SourceFetchError):
        fetch_remotive_jobs()


def test_remotive_malformed_json_raises_source_fetch_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.side_effect = ValueError("bad json")
    monkeypatch.setattr("modules.job_radar.sources.remotive.requests.get", lambda *a, **kw: resp)
    with pytest.raises(SourceFetchError):
        fetch_remotive_jobs()


def test_remoteok_skips_legal_header_and_parses_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = [
        {"legal": "RemoteOK API notice"},
        {
            "position": "LLM Automation Dev",
            "company": "BotWorks",
            "url": "/remote-jobs/999",
            "location": "Worldwide",
            "salary_min": 50000,
            "salary_max": 70000,
            "description": "<p>Python &amp; Gemini</p>",
            "tags": ["python", "llm"],
            "date": "2026-12-11T00:00:00Z",
        },
    ]
    monkeypatch.setattr("modules.job_radar.sources.remoteok.requests.get", lambda *a, **kw: _mock_json_resp(payload))
    jobs = fetch_remoteok_jobs()
    assert len(jobs) == 1
    assert jobs[0].apply_url.startswith("https://remoteok.com/")
    assert jobs[0].salary_raw == "$50000-$70000"


def test_remoteok_non_list_raises_source_fetch_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("modules.job_radar.sources.remoteok.requests.get", lambda *a, **kw: _mock_json_resp({"err": 1}))
    with pytest.raises(SourceFetchError):
        fetch_remoteok_jobs()


def test_jobicy_parses_jobs_and_unescapes_entities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "jobs": [
            {
                "jobTitle": "AI &amp; Data Analyst",
                "companyName": "DataPulse &amp; Co",
                "url": "https://jobicy.com/jobs/42",
                "jobGeo": "Anywhere",
                "annualSalaryMin": 45000,
                "annualSalaryMax": 60000,
                "salaryCurrency": "USD",
                "jobDescription": "<p>SQL &amp; Python</p>",
                "jobIndustry": ["Data Science"],
                "pubDate": "2026-12-12 08:00:00",
            }
        ]
    }
    monkeypatch.setattr("modules.job_radar.sources.jobicy.requests.get", lambda *a, **kw: _mock_json_resp(payload))
    jobs = fetch_jobicy_jobs()
    assert len(jobs) == 1
    assert jobs[0].title == "AI & Data Analyst"
    assert jobs[0].company == "DataPulse & Co"


def test_jobicy_error_isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "modules.job_radar.sources.jobicy.requests.get",
        MagicMock(side_effect=requests.Timeout("timeout")),
    )
    with pytest.raises(SourceFetchError):
        fetch_jobicy_jobs()


def test_weworkremotely_parses_rss_xml(monkeypatch: pytest.MonkeyPatch) -> None:
    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>WWR</title>
      <item>
        <title>OpenTools: Junior Python AI Engineer</title>
        <link>https://weworkremotely.com/remote-jobs/101</link>
        <description>&lt;p&gt;FastAPI and &lt;b&gt;RAG&lt;/b&gt;&lt;/p&gt;</description>
        <pubDate>Fri, 11 Dec 2026 12:00:00 +0000</pubDate>
      </item>
    </channel></rss>"""
    monkeypatch.setattr(
        "modules.job_radar.sources.weworkremotely.requests.get",
        lambda *a, **kw: _mock_bytes_resp(rss_xml),
    )
    jobs = fetch_weworkremotely_jobs(feed_urls=("https://example.com/rss",))
    assert len(jobs) == 1
    assert jobs[0].company == "OpenTools"
    assert jobs[0].title == "Junior Python AI Engineer"
    assert "RAG" in jobs[0].description


def test_weworkremotely_malformed_xml_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "modules.job_radar.sources.weworkremotely.requests.get",
        lambda *a, **kw: _mock_bytes_resp(b"<not><valid><xml"),
    )
    with pytest.raises(SourceFetchError):
        fetch_weworkremotely_jobs(feed_urls=("https://example.com/rss",))


def test_greenhouse_board_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "jobs": [
            {
                "title": "AI Automation Engineer",
                "absolute_url": "https://boards.greenhouse.io/vercel/jobs/123",
                "location": {"name": "Remote - Global"},
                "content": "<p>Python &amp; TypeScript</p>",
                "updated_at": "2026-12-10T12:00:00Z",
            }
        ]
    }
    monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", lambda *a, **kw: _mock_json_resp(payload))
    jobs = fetch_greenhouse_board("vercel")
    assert len(jobs) == 1
    assert jobs[0].source == "greenhouse:vercel"


def test_lever_board_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = [
        {
            "text": "LLM Evaluation Specialist",
            "hostedUrl": "https://jobs.lever.co/cohere/abc",
            "categories": {"location": "Remote"},
            "descriptionPlain": "Evaluate RAG abstention.",
            "createdAt": 1700000000,
        }
    ]
    monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", lambda *a, **kw: _mock_json_resp(payload))
    jobs = fetch_lever_board("cohere")
    assert len(jobs) == 1
    assert jobs[0].source == "lever:cohere"


def test_ashby_board_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "jobs": [
            {
                "title": "AI Video Pipeline Engineer",
                "jobUrl": "https://jobs.ashbyhq.com/perplexity/xyz",
                "location": "Worldwide",
                "isRemote": True,
                "descriptionPlain": "faster-whisper and Remotion.",
                "publishedAt": "2026-12-11T00:00:00Z",
            }
        ]
    }
    monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", lambda *a, **kw: _mock_json_resp(payload))
    jobs = fetch_ashby_board("perplexity")
    assert len(jobs) == 1
    assert jobs[0].source == "ashby:perplexity"
    assert "Remote" in jobs[0].remote_scope


def test_ats_boards_isolates_single_404_slug(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    boards_file = tmp_path / "boards.json"
    boards_file.write_text(
        json.dumps({"greenhouse": ["goodslug", "badslug"], "lever": [], "ashby": []}),
        encoding="utf-8",
    )

    def fake_get(url: str, *a, **kw):
        if "badslug" in url:
            raise requests.HTTPError("404 Not Found")
        return _mock_json_resp(
            {
                "jobs": [
                    {
                        "title": "Python Engineer",
                        "absolute_url": "https://boards.greenhouse.io/goodslug/jobs/1",
                        "location": {"name": "Remote"},
                        "content": "Python",
                    }
                ]
            }
        )

    monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", fake_get)
    jobs, errors = fetch_all_ats_boards(boards_file)
    assert len(jobs) == 1
    assert "greenhouse:badslug" in errors


def test_jobspy_adapter_availability_check_boolean() -> None:
    assert isinstance(is_jobspy_available(), bool)


def test_jobspy_adapter_caps_at_10_and_isolates_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeDF:
        empty = False

        def to_dict(self, orient: str = "records"):
            return [
                {
                    "title": f"AI Role {i}",
                    "company": "Startup",
                    "job_url": f"https://indeed.com/job/{i}",
                    "location": "Remote",
                    "site": "indeed",
                    "description": "Python",
                }
                for i in range(25)
            ]

    import sys
    fake_mod = MagicMock()
    fake_mod.scrape_jobs.return_value = FakeDF()
    monkeypatch.setitem(sys.modules, "jobspy", fake_mod)

    jobs = fetch_jobspy_jobs(results_wanted=50)
    assert len(jobs) == 10
    assert fake_mod.scrape_jobs.call_args.kwargs["results_wanted"] == 10

    fake_mod.scrape_jobs.side_effect = RuntimeError("blocked")
    with pytest.raises(SourceFetchError):
        fetch_jobspy_jobs(results_wanted=5)


@pytest.mark.parametrize(
    "provider,fn,url_part",
    [
        ("greenhouse", fetch_greenhouse_board, "greenhouse"),
        ("lever", fetch_lever_board, "lever"),
        ("ashby", fetch_ashby_board, "ashbyhq"),
    ],
)
@pytest.mark.parametrize(
    "exc",
    [
        requests.HTTPError("404 Not Found"),
        requests.HTTPError("429 Too Many Requests"),
        requests.Timeout("timeout"),
        ValueError("invalid json"),
    ],
)
def test_ats_board_fetchers_propagate_errors_for_isolation(
    monkeypatch: pytest.MonkeyPatch, provider: str, fn, url_part: str, exc: Exception
) -> None:
    def boom(*a, **kw):
        raise exc

    monkeypatch.setattr("modules.job_radar.sources.ats_boards.requests.get", boom)
    with pytest.raises((requests.RequestException, ValueError)):
        fn("some-slug")
