from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import tarfile
import urllib.error
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "verify_published_readme.py"
VERSION = "1.2.3"
SOURCE_SHA = "e3e82dca03ac831da6aa4825e4c1bf087f8ea0b7"


def _load_module():
    spec = importlib.util.spec_from_file_location("verify_published_readme", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _artifacts(tmp_path: Path, description: str) -> tuple[Path, Path, Path]:
    dist = tmp_path / "dist"
    dist.mkdir()
    metadata = (
        "Metadata-Version: 2.4\n"
        "Name: sdr-grader\n"
        f"Version: {VERSION}\n"
        "Description-Content-Type: text/markdown\n\n"
        f"{description}"
    ).encode()
    wheel = dist / f"sdr_grader-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(f"sdr_grader-{VERSION}.dist-info/METADATA", metadata)
    sdist = dist / f"sdr_grader-{VERSION}.tar.gz"
    with tarfile.open(sdist, "w:gz") as archive:
        info = tarfile.TarInfo(f"sdr_grader-{VERSION}/PKG-INFO")
        info.size = len(metadata)
        archive.addfile(info, io.BytesIO(metadata))
    evidence = tmp_path / "release-artifacts.json"
    evidence.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source_sha": SOURCE_SHA,
                "version": VERSION,
                "artifacts": [
                    {
                        "filename": path.name,
                        "size": path.stat().st_size,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                    for path in (wheel, sdist)
                ],
            }
        ),
        encoding="utf-8",
    )
    return dist, wheel, evidence


class _Response(io.BytesIO):
    def __init__(self, payload: bytes, *, status: int = 200, headers=None):
        super().__init__(payload)
        self.status = status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


class _Opener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request, *, timeout):
        self.requests.append((request, timeout))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_prepublication_checks_candidate_digests_and_exact_tag_links(tmp_path):
    module = _load_module()
    description = (
        "[docs](https://github.com/brian-a-au/sdr-grader/blob/v1.2.3/README.md)\n"
        "[install](https://github.com/brian-a-au/cja_auto_sdr#install-from-pypi-recommended)\n"
    )
    dist, _wheel, evidence = _artifacts(tmp_path, description)
    seen = []

    module.verify_prepublication(
        dist,
        evidence,
        version=VERSION,
        fetch=lambda url, **_kwargs: seen.append(url) or b"ok",
    )

    assert "https://github.com/brian-a-au/sdr-grader/tree/v1.2.3" in seen
    # A file page is proved through the raw file at the same ref, which
    # answers reliably where the github.com file page answers 503 now and then.
    assert "https://raw.githubusercontent.com/brian-a-au/sdr-grader/v1.2.3/README.md" in seen
    assert not any("/blob/" in url for url in seen)
    assert "https://github.com/brian-a-au/cja_auto_sdr#install-from-pypi-recommended" in seen


def test_prepublication_rejects_non_tagged_release_link(tmp_path):
    module = _load_module()
    dist, _wheel, evidence = _artifacts(
        tmp_path,
        "[docs](https://github.com/brian-a-au/sdr-grader/blob/v9.9.9/docs/JSON_OUTPUT.md)\n",
    )

    with pytest.raises(module.PolicyError, match="release ref"):
        module.verify_prepublication(
            dist,
            evidence,
            version=VERSION,
            fetch=lambda *_args, **_kwargs: b"ok",
        )


def test_postpublication_requires_pypi_description_and_byte_digest_equality(tmp_path):
    module = _load_module()
    description = "[docs](https://github.com/brian-a-au/sdr-grader/blob/v1.2.3/README.md)\n"
    dist, wheel, evidence = _artifacts(tmp_path, description)
    wheel_url = f"https://files.pythonhosted.org/packages/{wheel.name}"
    sdist = next(dist.glob("*.tar.gz"))
    sdist_url = f"https://files.pythonhosted.org/packages/{sdist.name}"
    pypi = {
        "info": {
            "description": description,
            "description_content_type": "text/markdown",
        },
        "urls": [
            {
                "filename": path.name,
                "size": path.stat().st_size,
                "digests": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
                "url": url,
            }
            for path, url in ((wheel, wheel_url), (sdist, sdist_url))
        ],
    }
    payloads = {
        f"https://pypi.org/pypi/sdr-grader/{VERSION}/json": json.dumps(pypi).encode(),
        wheel_url: wheel.read_bytes(),
        sdist_url: sdist.read_bytes(),
        "https://github.com/brian-a-au/sdr-grader/tree/v1.2.3": b"tag",
        "https://raw.githubusercontent.com/brian-a-au/sdr-grader/v1.2.3/README.md": b"readme",
    }
    fetches = []

    def fetch(url, **kwargs):
        fetches.append((url, kwargs))
        return payloads[url]

    module.verify_postpublication(
        dist,
        evidence,
        version=VERSION,
        fetch=fetch,
    )
    metadata_url = f"https://pypi.org/pypi/sdr-grader/{VERSION}/json"
    assert [
        kwargs.get("retry_not_found", False)
        for url, kwargs in fetches
        if url == metadata_url
    ] == [True]
    assert all(
        not kwargs.get("retry_not_found", False)
        for url, kwargs in fetches
        if url != metadata_url
    )

    pypi["info"]["description"] += "drift"
    payloads[f"https://pypi.org/pypi/sdr-grader/{VERSION}/json"] = json.dumps(pypi).encode()
    with pytest.raises(module.ContentError, match="description"):
        module.verify_postpublication(
            dist,
            evidence,
            version=VERSION,
            fetch=lambda url, **_kwargs: payloads[url],
        )


def test_bounded_client_disables_auth_cookies_and_validates_redirects():
    module = _load_module()
    opener = _Opener(
        [
            _Response(b"", status=302, headers={"Location": "/brian-a-au/sdr-grader/tree/v1.2.3"}),
            _Response(b"ok"),
        ]
    )
    client = module.BoundedClient(opener=opener, sleep=lambda _delay: None)

    assert client.fetch("https://github.com/brian-a-au/sdr-grader") == b"ok"
    assert len(opener.requests) == 2
    for request, timeout in opener.requests:
        headers = {key.lower(): value for key, value in request.header_items()}
        assert "authorization" not in headers
        assert "cookie" not in headers
        assert timeout <= module.REQUEST_TIMEOUT_SECONDS

    unsafe = _Opener(
        [_Response(b"", status=302, headers={"Location": "https://evil.example/file"})]
    )
    with pytest.raises(module.PolicyError, match="host"):
        module.BoundedClient(opener=unsafe, sleep=lambda _delay: None).fetch(
            "https://github.com/brian-a-au/sdr-grader"
        )


def test_bounded_client_retries_not_found_only_when_explicitly_allowed():
    module = _load_module()
    url = f"https://pypi.org/pypi/sdr-grader/{VERSION}/json"
    sleeps = []
    client = module.BoundedClient(
        opener=_Opener(
            [urllib.error.HTTPError(url, 404, "Not Found", {}, None) for _ in range(5)]
            + [_Response(b"published")]
        ),
        sleep=sleeps.append,
    )

    assert client.fetch(url, retry_not_found=True) == b"published"
    assert sleeps == [1, 2, 4, 8, 16]

    persistent = module.BoundedClient(
        opener=_Opener([urllib.error.HTTPError(url, 404, "Not Found", {}, None)]),
        sleep=lambda _delay: pytest.fail("ordinary 404 responses must not be retried"),
    )
    with pytest.raises(module.ContentError, match="persistent HTTP 404"):
        persistent.fetch(url)


def test_candidate_evidence_can_be_bound_to_the_release_commit(tmp_path):
    module = _load_module()
    dist, _wheel, evidence = _artifacts(tmp_path, "release")

    module.verify_candidate(
        dist,
        evidence,
        version=VERSION,
        source_sha=SOURCE_SHA,
    )

    payload = json.loads(evidence.read_text(encoding="utf-8"))
    payload["source_sha"] = "0" * 40
    evidence.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(module.ContentError, match="source commit"):
        module.verify_candidate(
            dist,
            evidence,
            version=VERSION,
            source_sha=SOURCE_SHA,
        )


def test_bounded_client_rejects_hops_oversize_and_classifies_transient_exhaustion():
    module = _load_module()
    looping = _Opener(
        [
            _Response(b"", status=302, headers={"Location": "/brian-a-au/sdr-grader"})
            for _ in range(module.MAX_REDIRECTS + 1)
        ]
    )
    with pytest.raises(module.PolicyError, match="redirect"):
        module.BoundedClient(opener=looping, sleep=lambda _delay: None).fetch(
            "https://github.com/brian-a-au/sdr-grader"
        )

    oversized = _Opener([_Response(b"12345")])
    with pytest.raises(module.PolicyError, match="response byte"):
        module.BoundedClient(opener=oversized, sleep=lambda _delay: None).fetch(
            "https://github.com/brian-a-au/sdr-grader", max_bytes=4
        )

    transient = _Opener([OSError("temporary") for _ in range(module.MAX_ATTEMPTS)])
    with pytest.raises(module.TransientExhaustedError, match="transient"):
        module.BoundedClient(opener=transient, sleep=lambda _delay: None).fetch(
            "https://github.com/brian-a-au/sdr-grader"
        )


def test_pypi_metadata_can_propagate_after_two_minutes(monkeypatch):
    module = _load_module()
    now = [0.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    url = f"https://pypi.org/pypi/sdr-grader/{VERSION}/json"

    class Propagating:
        def open(self, request, timeout):
            if now[0] < 120:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return _Response(b"published")

    def sleep(delay):
        now[0] += delay

    client = module.BoundedClient(opener=Propagating(), sleep=sleep)
    assert client.fetch(url, retry_not_found=True) == b"published"
    assert 120 <= now[0] <= 300


def test_pypi_metadata_still_stops_at_its_deadline(monkeypatch):
    module = _load_module()
    now = [0.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    url = f"https://pypi.org/pypi/sdr-grader/{VERSION}/json"
    requests = []

    class Missing:
        def open(self, request, timeout):
            requests.append(now[0])
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    def sleep(delay):
        assert 0 < delay <= 30
        now[0] += delay

    client = module.BoundedClient(opener=Missing(), sleep=sleep)
    with pytest.raises(module.TransientExhaustedError):
        client.fetch(url, retry_not_found=True)
    assert now[0] == 300
    assert max(requests) < 300


# ---------------------------------------------------------------------------
# Rate limits on the README link check
# ---------------------------------------------------------------------------

LINK = "https://github.com/brian-a-au/sdr-grader/tree/v1.2.3"


def _http_error(status: int, headers=None):
    return urllib.error.HTTPError(LINK, status, "error", headers or {}, None)


def _fake_clock(monkeypatch, module):
    now = [0.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    sleeps: list[float] = []

    def sleep(delay):
        assert delay > 0
        sleeps.append(delay)
        now[0] += delay

    return now, sleeps, sleep


def test_link_check_rides_out_a_rate_limit_with_longer_waits(monkeypatch):
    module = _load_module()
    _now, sleeps, sleep = _fake_clock(monkeypatch, module)
    opener = _Opener([_http_error(503), _http_error(503), _http_error(429), _Response(b"ok")])

    assert module.BoundedClient(opener=opener, sleep=sleep).fetch(LINK) == b"ok"
    assert sleeps == [2, 4, 8]


def test_link_check_waits_as_retry_after_asks_within_the_cap(monkeypatch):
    module = _load_module()
    _now, sleeps, sleep = _fake_clock(monkeypatch, module)
    opener = _Opener(
        [
            _http_error(429, {"Retry-After": "7"}),
            _http_error(503, {"Retry-After": "120"}),
            _http_error(503, {"Retry-After": "Wed, 21 Oct 2099 07:28:00 GMT"}),
            _http_error(503, {"Retry-After": "soon"}),
            _Response(b"ok"),
        ]
    )

    assert module.BoundedClient(opener=opener, sleep=sleep).fetch(LINK) == b"ok"
    # Retry-After raises a wait above the backoff, never above the cap, and an
    # unreadable value falls back to the backoff of 16 seconds.
    assert sleeps == [7, module.MAX_RETRY_DELAY_SECONDS, module.MAX_RETRY_DELAY_SECONDS, 16]


def test_link_check_retry_after_on_a_plain_response_is_respected(monkeypatch):
    module = _load_module()
    _now, sleeps, sleep = _fake_clock(monkeypatch, module)
    opener = _Opener([_Response(b"", status=503, headers={"Retry-After": "5"}), _Response(b"ok")])

    assert module.BoundedClient(opener=opener, sleep=sleep).fetch(LINK) == b"ok"
    assert sleeps == [5]


@pytest.mark.parametrize("status", [403, 404, 410])
def test_link_check_fails_at_once_on_a_persistent_error(status):
    module = _load_module()
    client = module.BoundedClient(
        opener=_Opener([_http_error(status, {"Retry-After": "5"})]),
        sleep=lambda _delay: pytest.fail("a persistent error must not be retried"),
    )

    with pytest.raises(module.ContentError, match=f"persistent HTTP {status}"):
        client.fetch(LINK)


def test_link_check_gives_up_after_its_attempts_within_its_time(monkeypatch):
    module = _load_module()
    now, sleeps, sleep = _fake_clock(monkeypatch, module)
    opener = _Opener([_http_error(503) for _ in range(module.MAX_ATTEMPTS)])

    with pytest.raises(module.TransientExhaustedError, match="exhausted 6 attempts: HTTP 503"):
        module.BoundedClient(opener=opener, sleep=sleep).fetch(LINK)
    assert len(opener.requests) == module.MAX_ATTEMPTS == 6
    assert sleeps == [2, 4, 8, 16, 30]
    assert now[0] <= module.TOTAL_TIMEOUT_SECONDS


def test_link_check_pauses_between_links_but_not_between_redirect_hops(monkeypatch):
    module = _load_module()
    _now, sleeps, sleep = _fake_clock(monkeypatch, module)
    opener = _Opener(
        [
            _Response(b"", status=302, headers={"Location": "/brian-a-au/sdr-grader/tree/v1.2.3"}),
            _Response(b"one"),
            _Response(b"two"),
            _Response(b"three"),
        ]
    )
    client = module.BoundedClient(opener=opener, sleep=sleep, budget_seconds=60, pause_seconds=1)

    assert [client.fetch(url) for url in (LINK, LINK, LINK)] == [b"one", b"two", b"three"]
    assert sleeps == [1, 1]


def test_link_check_stops_at_its_total_budget(monkeypatch):
    module = _load_module()
    now, _sleeps, sleep = _fake_clock(monkeypatch, module)

    class AlwaysLimited:
        def __init__(self):
            self.requests = 0

        def open(self, request, timeout):
            self.requests += 1
            raise _http_error(503)

    opener = AlwaysLimited()
    client = module.BoundedClient(opener=opener, sleep=sleep, budget_seconds=100, pause_seconds=1)

    with pytest.raises(module.TransientExhaustedError):
        client.fetch(LINK)
    assert now[0] == 60
    with pytest.raises(module.TransientExhaustedError):
        client.fetch(LINK)
    assert now[0] == 100
    with pytest.raises(module.TransientExhaustedError, match="budget of 100 seconds exhausted"):
        client.fetch(LINK)
    assert now[0] == 100


def test_readme_link_checks_use_the_paced_client_within_the_job_timeouts():
    module = _load_module()
    client = module._link_client()
    assert client._budget_seconds == module.LINK_CHECK_BUDGET_SECONDS == 240
    assert client._pause_seconds == module.LINK_PAUSE_SECONDS == 1

    import yaml

    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    )
    jobs = workflow["jobs"]
    # Leave at least three minutes of each job for setup and the candidate fetch.
    margin = 180
    assert jobs["verify-prepublication"]["timeout-minutes"] * 60 >= (
        module.LINK_CHECK_BUDGET_SECONDS + margin
    )
    for name in ("verify-pypi-publication", "verify-public"):
        assert jobs[name]["timeout-minutes"] * 60 >= (
            module.PYPI_PROPAGATION_TIMEOUT_SECONDS + module.LINK_CHECK_BUDGET_SECONDS + margin
        )


def test_file_links_are_proved_through_the_raw_file_at_the_same_ref():
    module = _load_module()
    raw = "https://raw.githubusercontent.com/brian-a-au/sdr-grader"
    assert module._check_url(
        "https://github.com/brian-a-au/sdr-grader/blob/v1.2.3/docs/JSON_OUTPUT.md#schema"
    ) == f"{raw}/v1.2.3/docs/JSON_OUTPUT.md"
    assert module._check_url(
        "https://github.com/brian-a-au/sdr-grader/blob/main/SECURITY.md"
    ) == f"{raw}/main/SECURITY.md"
    assert module._check_url(
        "https://github.com/brian-a-au/sdr-grader/blob/v1.2.3/docs/a%20b.md"
    ) == f"{raw}/v1.2.3/docs/a%20b.md"
    # Tree pages, the tag page and the generator pages are fetched as written.
    for link in (
        "https://github.com/brian-a-au/sdr-grader/tree/v1.2.3/skills/sdr-grader",
        "https://github.com/brian-a-au/sdr-grader/issues",
        "https://github.com/brian-a-au/cja_auto_sdr#install-from-pypi-recommended",
    ):
        assert module._check_url(link) == link


def test_a_file_link_to_a_missing_path_still_fails_at_once(tmp_path):
    module = _load_module()
    dist, _wheel, evidence = _artifacts(
        tmp_path,
        "[gone](https://github.com/brian-a-au/sdr-grader/blob/v1.2.3/docs/GONE.md)\n",
    )
    raw = "https://raw.githubusercontent.com/brian-a-au/sdr-grader/v1.2.3/docs/GONE.md"
    client = module.BoundedClient(
        opener=_Opener([_Response(b"tag"), urllib.error.HTTPError(raw, 404, "Not Found", {}, None)]),
        sleep=lambda _delay: pytest.fail("a missing file must not be retried"),
    )

    with pytest.raises(module.ContentError, match="persistent HTTP 404"):
        module.verify_prepublication(dist, evidence, version=VERSION, fetch=client.fetch)
    assert [request.full_url for request, _timeout in client._opener.requests] == [
        "https://github.com/brian-a-au/sdr-grader/tree/v1.2.3",
        raw,
    ]


def test_the_tag_page_is_fetched_once_when_the_readme_also_links_it(tmp_path):
    module = _load_module()
    dist, _wheel, evidence = _artifacts(
        tmp_path, "[source](https://github.com/brian-a-au/sdr-grader/tree/v1.2.3)\n"
    )
    seen = []

    result = module.verify_prepublication(
        dist, evidence, version=VERSION, fetch=lambda url, **_kwargs: seen.append(url) or b"ok"
    )

    assert seen == ["https://github.com/brian-a-au/sdr-grader/tree/v1.2.3"]
    assert result["links_checked"] == 1
