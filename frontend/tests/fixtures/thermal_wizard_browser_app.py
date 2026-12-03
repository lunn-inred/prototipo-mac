"""Assistente real com duas imagens sintéticas e API simulada, sem banco."""
from pathlib import Path
import io
import os
import runpy
import time
import streamlit as st
from PIL import Image, ImageDraw
from frontend.streamlit.components.thermography import wizard, editor, dialog_layout
from frontend.streamlit.presentation import thermography_data

boxes = dict(left=dict(left=80, top=20, width=160, height=560),
             right=dict(left=330, top=20, width=160, height=560))
bar = dict(left=580, top=70, width=20, height=400)
def regions(image, view, rotation=0):
    if view == 'back':
        time.sleep(float(st.query_params.get('delay', '2')))
    return dict(boxes=boxes, colorbar_box=bar, segmentation_warning=None)
def annotate(image, regions):
    return image.copy()
wizard.image_regions = regions
wizard.annotate_boxes = editor.annotate_boxes = annotate
wizard.cached_temperature_scale = lambda content: dict(minimum_temperature=20., maximum_temperature=40.)
thermography_data.load_thermography_athletes = lambda: [dict(id_atleta=1, nome='Atleta fictício')]
if not hasattr(dialog_layout, '_diagnostic_original_components'):
    dialog_layout._diagnostic_original_components = (dialog_layout._measure_component, dialog_layout._viewport_component)
if st.query_params.get('no_measurement') == '1':
    dialog_layout._measure_component = lambda: lambda **kwargs: {'size': None}
    dialog_layout._viewport_component = lambda: lambda **kwargs: {'viewport': None}
else:
    dialog_layout._measure_component, dialog_layout._viewport_component = dialog_layout._diagnostic_original_components
st.session_state.setdefault('thermal_step', 3)
st.session_state.setdefault('thermal_draft', dict(player=1, mass=75., pain=0, notes=''))
uploads = st.session_state.setdefault('thermal_uploads', {})
for view, color in [('front', '#d56831'), ('back', '#cb8139')]:
    image = Image.new('RGB', (640, 600), '#15283a')
    draw = ImageDraw.Draw(image)
    for box in boxes.values():
        draw.rectangle((box['left'], box['top'], box['left'] + box['width'], box['top'] + box['height']), fill=color)
    content = io.BytesIO()
    image.save(content, format='PNG')
    uploads.setdefault(view, dict(name=view + '.png', content=content.getvalue(), rotation=0))
page = os.environ.get('MAC_DIAGNOSTIC_THERMAL_PAGE') or str(Path(__file__).resolve().parents[2] / 'streamlit/pages/Termografia.py')
runpy.run_path(page)
