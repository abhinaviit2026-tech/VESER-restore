import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import jarvis_server
from vesper_os.communications import instagram_browser as ig, mobile_contacts as directory, mobile_social_controls as social


def test_weekly_authorization_expires_but_stop_still_works(tmp_path, monkeypatch):
    monkeypatch.setattr(directory, 'DB', tmp_path / 'contacts.sqlite')
    wa = SimpleNamespace(stop_auto_reply=Mock(return_value='Stopped'))
    core = SimpleNamespace(wa=wa)
    with patch.object(social.time, 'time', return_value=1000):
        social._renew('whatsapp')
        assert social.authorized_until('whatsapp') == 1000 + social.WEEK
    with patch.object(social.time, 'time', return_value=1000 + social.WEEK):
        with pytest.raises(RuntimeError, match='Confirm Whatsapp login'):
            social.handle('whatsapp', 'message', 'Alex', 'Hello', {}, core)
        assert social.handle('whatsapp', 'end', '', '', {}, core) == 'Stopped'
        wa.stop_auto_reply.assert_called_once_with('')


def test_alias_duration_and_history_offsets(tmp_path, monkeypatch):
    monkeypatch.setattr(directory, 'DB', tmp_path / 'contacts.sqlite')
    directory.save('instagram', ['exact.user'])
    directory.save_nickname('instagram', 'exact.user', 'Best Friend')
    utc = 500000
    with patch.object(social.time, 'time', return_value=utc):
        social._renew('instagram')
        with patch.object(ig, 'resolve_contact', side_effect=lambda name: name.lower()), patch.object(
                ig, 'activate', return_value={'status': 'queued'}) as activate:
            assert 'queued' in social.handle('instagram', 'begin', 'best friend', '', {'duration_minutes': 2}, None)
            assert activate.call_args.args[0] == 'exact.user'
            assert activate.call_args.kwargs['expires_at'] == utc + 120
        with patch.object(ig, 'resolve_contact', side_effect=lambda name: name.lower()), patch.object(
                ig, 'read_inbox', return_value=[{'sender': 'exact.user', 'text': 'Earlier'}]) as read:
            assert social.handle('instagram', 'history', 'Best Friend', '', {'older': 40}, None) == 'exact.user: Earlier'
            read.assert_called_once_with('exact.user', mode='history', snapshot={'limit': 20, 'older': 40})


def test_instagram_expiry_cancels_queued_send(tmp_path, monkeypatch):
    monkeypatch.setattr(ig, 'STATE', tmp_path / 'jobs.sqlite')
    with ig._db() as db:
        db.execute("INSERT INTO jobs (id,recipient,objective,status,progress,result,created,updated) VALUES ('job','exact.user','coverage','running','','',0,0)")
        db.execute("INSERT INTO coverage_deadlines VALUES ('job',60)")
        db.execute("INSERT INTO commands (id,job_id,message,status,created,updated) VALUES ('message','job','hello','queued',0,0)")
    with patch.object(ig.time, 'time', return_value=59):
        assert ig.coverage_active('job')
    with patch.object(ig.time, 'time', return_value=60):
        assert not ig.coverage_active('job')
        assert ig._complete_expired_coverage('job')
        assert ig.status('job')[0]['status'] == 'completed'
        assert ig.command_status('message')['status'] == 'cancelled'


def test_gateway_authenticates_and_preserves_options():
    client = jarvis_server.app.test_client()
    payload = {'platform': 'whatsapp', 'action': 'begin', 'contact': 'Alex', 'duration_minutes': 2}
    assert client.post('/mobile/social', json=payload).status_code == 401
    with patch.object(jarvis_server, 'dispatch_mobile_social', return_value={'ok': True, 'text': 'Started'}) as dispatch:
        response = client.post('/mobile/social', json=payload, headers={'X-Jarvis-Token': jarvis_server.AUTH_TOKEN})
    assert response.json == {'reply': 'Started'}
    dispatch.assert_called_once_with('whatsapp', 'begin', 'Alex', '', duration_minutes=2)


def test_three_second_delay_and_cancel_before_composing(monkeypatch):
    events = []
    composer = Mock()
    composer.is_displayed.return_value = composer.is_enabled.return_value = True
    composer.get_attribute.return_value = ''
    driver = Mock()
    driver.find_elements.return_value = [composer]
    agent = SimpleNamespace(_driver_lock=__import__('threading').RLock(), open_chat=lambda contact: True, driver=driver)
    monkeypatch.setattr(directory.time, 'sleep', lambda value: events.append(value))
    assert directory.send_once('whatsapp', agent, 'Alex', 'Hello', still_authorized=lambda: False) is False
    assert events == [3]
    composer.click.assert_not_called()
    driver.execute_cdp_cmd.assert_not_called()
