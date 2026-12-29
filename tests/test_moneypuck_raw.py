import io
import json
import zipfile

import httpx
import pytest

from backend.moneypuck_raw import file_for, validate


def goalie_zip(year=2022, games=2):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        raw = 'season,gameId,playerId,situation,goals,xGoals,icetime,ongoal\n'
        raw += ''.join(f'{year},{year}02{i:04},100,all,2,2.3,3600,28\n' for i in range(1, games + 1))
        z.writestr(f'{year}.csv', raw)
    return out.getvalue()


def test_reuse_verify_and_atomic_rejection(tmp_path):
    requests = []
    body = goalie_zip()

    def serve(r):
        requests.append(r.url)
        return httpx.Response(200, content=body)

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:

        def get(**opts):
            return file_for('goalies', 2022, root=tmp_path, client=client, **opts)

        target = get()
        assert get(verify=True) == target and len(requests) == 1
        manifest = tmp_path / 'manifest.json'
        original = manifest.read_text()
        assert json.loads(original)['goalies/2022.zip']['games'] == 2
        old = body
        for body in (goalie_zip(2021), goalie_zip(games=1)):
            with pytest.raises(ValueError):
                get(force=True)
            assert target.read_bytes() == old and manifest.read_text() == original
        target.write_bytes(b'X' * len(old))
        body = old
        assert get(verify=True).read_bytes() == old
        assert len(requests) == 4


def test_reject_license_pages_and_wrong_columns(tmp_path):
    p = tmp_path / 'test.csv'
    p.write_text('<html>license required</html>')
    with pytest.raises(ValueError):
        validate(p, 'teams', None)
    p.write_bytes(goalie_zip())
    with pytest.raises(ValueError):
        validate(p, 'lines', 2022)


def test_daily_refresh_only_replaces_active_archive(tmp_path, monkeypatch):
    import backend.moneypuck_raw as raw

    monkeypatch.setattr(raw, 'season_for_date', lambda _: 20222023)
    calls = []

    def respond(r):
        calls.append(r.url)
        return httpx.Response(200, content=goalie_zip())

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        for _ in range(2):
            file_for('goalies', 2022, root=tmp_path, client=client)
        assert len(calls) == 1
        manifest = tmp_path / 'manifest.json'
        records = json.loads(manifest.read_text())
        records['goalies/2022.zip']['downloaded'] = 0
        manifest.write_text(json.dumps(records))
        file_for('goalies', 2022, root=tmp_path, client=client)
        assert len(calls) == 2
