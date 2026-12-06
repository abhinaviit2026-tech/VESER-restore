from vesper_os.communications import instagram_browser as worker


def test_instagram_browser_requires_explicit_activation_and_profile(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(worker, 'STATE', tmp_path / 'jobs.sqlite')
    monkeypatch.setattr(worker, 'PROFILE', tmp_path / 'profile')
    monkeypatch.setattr(worker, 'LOGIN_MARKER', tmp_path / 'profile' / '.login_completed')
    monkeypatch.setattr(worker, 'PYTHON', tmp_path / 'python.exe')
    with pytest.raises(PermissionError):
        worker.activate('test_account', 'Collect requirements')
    with pytest.raises(RuntimeError, match='worker environment'):
        worker.activate('test_account', 'Collect requirements', authorized=True)
    assert worker.status() == []


def test_instagram_browser_job_is_persistent_and_cancelable(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, 'STATE', tmp_path / 'jobs.sqlite')
    monkeypatch.setattr(worker, 'PROFILE', tmp_path / 'profile')
    monkeypatch.setattr(worker, 'LOGIN_MARKER', tmp_path / 'profile' / '.login_completed')
    monkeypatch.setattr(worker, 'PYTHON', tmp_path / 'python.exe')
    worker.PROFILE.mkdir()
    worker.LOGIN_MARKER.touch()
    worker.PYTHON.touch()
    monkeypatch.setattr(worker, '_spawn', lambda job_id: None)
    job = worker.activate('@test_account', 'Collect requirements', authorized=True, continuous=True)
    assert job['status'] == 'queued'
    assert job['continuous'] == 1
    assert worker.status(job['id'])[0]['recipient'] == 'test_account'
    assert worker.cancel(job['id'])['status'] == 'cancelled'


def test_saved_contact_and_requested_send_use_one_running_job(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(worker, 'STATE', tmp_path / 'jobs.sqlite')
    monkeypatch.setattr(worker, 'PROFILE', tmp_path / 'profile')
    monkeypatch.setattr(worker, 'LOGIN_MARKER', tmp_path / 'profile' / '.login_completed')
    monkeypatch.setattr(worker, 'PYTHON', tmp_path / 'python.exe')
    worker.PROFILE.mkdir()
    worker.LOGIN_MARKER.touch()
    worker.PYTHON.touch()
    monkeypatch.setattr(worker, '_spawn', lambda job_id: worker._update(job_id, 'running', 'Ready'))
    assert worker.add_contact('@just_adii01_') == ['just_adii01_']
    job = worker.activate('just_adii01_', 'Chat', authorized=True, continuous=True)
    assert worker.activate('just_adii01_', 'Chat', authorized=True, continuous=True)['id'] == job['id']
    command = worker.queue_message('kya hal h', '@just_adii01_')
    assert command['job_id'] == job['id']
    assert worker.command_status(command['id'])['status'] == 'queued'
    with worker._db() as db:
        db.execute("UPDATE jobs SET last_seen='already-replied',important_note='Project deadline is Friday',important_announced=0 WHERE id=?", (job['id'],))
    assert worker.take_important_update() == 'Project deadline is Friday'
    assert worker.take_important_update() == ''
    worker.cancel(job['id'])
    next_job = worker.activate('just_adii01_', 'Continue chat', authorized=True, continuous=True)
    with worker._db() as db:
        assert db.execute('SELECT last_seen FROM jobs WHERE id=?', (next_job['id'],)).fetchone()[0] == 'already-replied'
    with pytest.raises(RuntimeError):
        worker.queue_message('hello', 'somebody_else')
    with pytest.raises(ValueError):
        worker.add_contact('bad username')
