"""Mural por status, exercitando a interface e a API sem banco real."""
from pathlib import Path
from datetime import date
import re
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import streamlit as st
from streamlit.testing.v1 import AppTest

from backend.mac_api.main import create_app


class PlayersWallTests(unittest.TestCase):
    def setUp(self):
        st.cache_data.clear()
        self.addCleanup(st.cache_data.clear)
        self.athletes = [
            dict(id_atleta=1, nome='ATIVO A', posicao='Meia', status='ativo'),
            dict(id_atleta=2, nome='INATIVO B', posicao='Goleiro', status='inativo'),
            dict(id_atleta=3, nome='LEGADO C', posicao='Meia'),
        ]
        self.client = TestClient(create_app())
        for mock in (
            patch('backend.mac_api.main.data_repository.player_dashboard_data',
                  return_value=dict(athletes=self.athletes, measurements=[])),
            patch('frontend.streamlit.api_client.service_gateway._http_request', side_effect=self.http),
            patch('psycopg2.connect', side_effect=AssertionError('Teste não acessa banco')),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        path = Path(__file__).resolve().parents[1] / 'streamlit/pages/Jogadores.py'
        self.app = AppTest.from_file(str(path), default_timeout=30).run()

    def http(self, method, url, **kwargs):
        kwargs.pop('timeout', None)
        return self.client.request(method, urlsplit(url).path, **kwargs)

    def names(self):
        return [match.group(1) for text in self.app.markdown
                for match in re.finditer(r'class="player-name">([^<]+)', text.value)]

    def test_active_cards_precede_inactive_cards(self):
        self.assertEqual(len(self.app.exception), 0, list(self.app.exception))
        self.assertEqual([header.value for header in self.app.subheader], ['Ativos', 'Inativos'])
        self.assertEqual(self.names(), ['ATIVO A', 'LEGADO C', 'INATIVO B'])

    def test_player_card_opens_thermal_actions_and_starts_new_analysis_for_player(self):
        page = Path(__file__).resolve().parents[1] / 'streamlit/app.py'
        with patch('frontend.streamlit.google_login.enabled', return_value=False), \
             patch('frontend.streamlit.presentation.thermography_data.load_thermography_athletes',
                   return_value=self.athletes), \
             patch('frontend.streamlit.components.thermography.wizard.body_muscles_map',
                   return_value={'active': None, 'bodyState': {}}):
            app = AppTest.from_file(str(page), default_timeout=30).run()
            app.session_state['thermal_draft'] = {'player': 1, 'notes': 'Em andamento'}
            app.button(key='wall_player_open_3').click().run()
            self.assertEqual(app.button(key='wall_thermal_history').label, 'Ver análises anteriores')
            app.button(key='wall_thermal_new').click().run()
            self.assertEqual(app.session_state['thermal_draft']['notes'], 'Em andamento')
            app.button(key='wall_thermal_confirm').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.selectbox(key='thermography_player').value, 3)
        self.assertEqual(app.session_state['thermal_step'], 0)
        self.assertEqual(app.session_state['thermal_draft']['notes'], '')

    def test_player_card_opens_history_filtered_to_the_selected_player(self):
        page = Path(__file__).resolve().parents[1] / 'streamlit/app.py'
        with patch('frontend.streamlit.google_login.enabled', return_value=False), \
             patch('frontend.streamlit.presentation.thermography_data.load_thermography_athletes',
                   return_value=self.athletes), \
             patch('frontend.streamlit.components.thermography.wizard.body_muscles_map',
                   return_value={'active': None, 'bodyState': {}}), \
             patch('frontend.streamlit.components.thermography.history.list_local_analyses',
                   return_value=[]) as list_analyses:
            app = AppTest.from_file(str(page), default_timeout=30).run()
            app.session_state['thermal_draft'] = {'player': 1, 'notes': 'Em andamento'}
            app.button(key='wall_player_open_2').click().run()
            app.button(key='wall_thermal_history').click().run()
        self.assertFalse(app.exception)
        list_analyses.assert_called_once_with(2, include_drafts=True)
        self.assertEqual(app.session_state['thermal_draft']['notes'], 'Em andamento')

    def test_empty_database_keeps_registration_visible(self):
        self.athletes.clear()
        st.cache_data.clear()
        self.app.run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.expander[0].label, 'Gerenciar jogadores')
        self.assertTrue(self.app.expander[0].proto.expanded)
        self.assertEqual(self.app.text_input(key='create_athlete_name').value, '')
        self.assertTrue(any(b.label == 'Cadastrar jogador' for b in self.app.button))
        self.assertFalse(self.app.selectbox)

    def test_birth_date_calendar_accepts_older_dates_and_has_no_future_years(self):
        for key in ('create_athlete_birth_date', 'edit_athlete_birth_date_1'):
            widget = self.app.date_input(key=key)
            self.assertEqual(date.fromisoformat(widget.proto.min.replace('/', '-')), date(1900, 1, 1))
            self.assertEqual(date.fromisoformat(widget.proto.max.replace('/', '-')), date.today())
        self.app.text_input(key='create_athlete_name').set_value('Teste')
        self.app.date_input(key='create_athlete_birth_date').set_value(date(1980, 2, 29))
        with patch('backend.mac_api.main.create_athlete', return_value=4) as create:
            next(b for b in self.app.button if b.label == 'Cadastrar jogador').click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(create.call_args.kwargs['birth_date'], date(1980, 2, 29))

    def test_edit_keeps_an_existing_older_birth_date(self):
        self.athletes[0]['data_nascimento'] = date(1940, 5, 20)
        st.cache_data.clear()
        path = Path(__file__).resolve().parents[1] / 'streamlit/pages/Jogadores.py'
        self.app = AppTest.from_file(str(path), default_timeout=30).run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.date_input(key='edit_athlete_birth_date_1').value, date(1940, 5, 20))

    def test_first_registration_from_empty_database_refreshes_wall(self):
        self.athletes.clear()
        st.cache_data.clear()
        self.app.run()
        def create(**values):
            self.athletes.append(dict(id_atleta=1, nome=values['name'], status='ativo'))
            return 1
        with patch('backend.mac_api.main.create_athlete', side_effect=create) as registered:
            self.app.text_input(key='create_athlete_name').set_value('PRIMEIRO JOGADOR')
            next(b for b in self.app.button if b.label == 'Cadastrar jogador').click().run()
        self.assertFalse(self.app.exception)
        registered.assert_called_once()
        self.assertEqual(self.names(), ['PRIMEIRO JOGADOR'])

    def test_default_order_uses_display_name_in_each_status_group(self):
        self.athletes[:] = [
            dict(id_atleta=1, nome='A nome completo', apelido='Caio', status='ativo'),
            dict(id_atleta=2, nome='B nome completo', apelido='Zeca', status='inativo'),
            dict(id_atleta=3, nome='Z nome completo', apelido='Álvaro', status='ativo'),
            dict(id_atleta=4, nome='bruno', status='ativo'),
            dict(id_atleta=5, nome='C nome completo', apelido='Álvaro inativo', status='inativo'),
        ]
        st.cache_data.clear()
        self.app.run()
        self.assertEqual(len(self.app.exception), 0, list(self.app.exception))
        order = next(widget for widget in self.app.selectbox if widget.label == 'Ordenar por')
        self.assertEqual(order.value, 'Nome')
        self.assertEqual(self.names(), ['Álvaro', 'bruno', 'Caio', 'Álvaro inativo', 'Zeca'])

    def test_card_html_does_not_start_indented_markdown_code_blocks(self):
        cards = [item.value for item in self.app.markdown if 'class="player-card"' in item.value]
        self.assertEqual(len(cards), 3)
        for card in cards:
            # Uma linha em branco seguida por HTML recuado vira código Markdown,
            # mesmo quando unsafe_allow_html está habilitado.
            self.assertNotRegex(card, r'\n[ \t]*\n[ \t]{4,}\S')
            self.assertIn('class="player-card-header"', card)
            self.assertIn('class="player-metrics"', card)

    def test_filters_apply_to_both_sections_and_empty_group_stays_visible(self):
        next(widget for widget in self.app.selectbox if widget.label == 'Posição').set_value('Goleiro').run()
        self.assertEqual(len(self.app.exception), 0, list(self.app.exception))
        self.assertEqual(self.names(), ['INATIVO B'])
        self.assertEqual([header.value for header in self.app.subheader], ['Ativos', 'Inativos'])
        self.assertTrue(any('Nenhum jogador ativo' in info.value for info in self.app.info))

    def test_deactivation_and_reactivation_move_card_between_sections(self):
        def status(value):
            def change(athlete_id):
                next(athlete for athlete in self.athletes if athlete['id_atleta'] == athlete_id)['status'] = value
            return change
        with patch('backend.mac_api.main.deactivate_athlete', side_effect=status('inativo')), \
             patch('backend.mac_api.main.reactivate_athlete', side_effect=status('ativo')):
            self.app.selectbox(key='deactivate_athlete_id').set_value(1).run()
            self.app.button(key='athlete_status_action').click().run()
            self.assertEqual(len(self.app.exception), 0, list(self.app.exception))
            self.assertEqual(self.names(), ['LEGADO C', 'ATIVO A', 'INATIVO B'])
            self.app.button(key='athlete_status_action').click().run()
            self.assertEqual(len(self.app.exception), 0, list(self.app.exception))
            self.assertEqual(self.names(), ['ATIVO A', 'LEGADO C', 'INATIVO B'])
