"""Previews usam somente o payload; dados persistidos continuam protegidos."""
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from PIL import Image
from backend.mac_api.main import create_app
from backend.mac_api.core import maintenance
from backend.mac_api.core.wire import encode, decode


class ProcessingMaintenanceTests(unittest.TestCase):
    def test_stateless_preview_remains_available_while_data_routes_are_locked(self):
        client = TestClient(create_app())
        with patch('backend.mac_api.main.api_key', return_value='test-key'), \
             patch('backend.mac_api.modules.google_auth.enabled', return_value=False), \
             patch('backend.mac_api.modules.backups.service.pending_recovery', return_value=False), \
             patch('backend.mac_api.repositories.data_repository.list_athletes') as read, \
             patch('backend.mac_api.modules.backups.auto_sync.mark_dirty') as dirty, \
             maintenance.exclusive_operation():
            headers = {'X-API-Key': 'test-key'}
            payload = {'args': encode([Image.new('RGB', (24, 48)),
                                      {'Perna': dict(left=2, top=2, width=18, height=40)}])}
            preview = client.post('/api/v1/thermography/operations/annotate_boxes', json=payload, headers=headers)
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertEqual(decode(preview.json()['result']).size, (24, 48))
            self.assertEqual(client.get('/api/v1/athletes', headers=headers).status_code, 423)
            self.assertEqual(client.post('/api/v1/athletes', headers=headers, json={'nome': 'Teste'}).status_code, 423)
            read.assert_not_called()
            dirty.assert_not_called()

    def test_preview_still_requires_authentication_during_maintenance(self):
        client = TestClient(create_app())
        with patch('backend.mac_api.main.api_key', return_value='test-key'), maintenance.exclusive_operation():
            response = client.post('/api/v1/thermography/operations/annotate_boxes', json={'args': []})
        self.assertEqual(response.status_code, 401)
