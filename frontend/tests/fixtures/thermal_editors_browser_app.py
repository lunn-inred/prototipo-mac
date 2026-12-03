"""Editores reais com imagem sintética; sem API, banco ou imagens de atletas."""
import ast
from pathlib import Path
import streamlit as st
from PIL import Image, ImageDraw
from frontend.streamlit.components.ui import apply_global_style
from frontend.streamlit.components.thermography.editor import edit_thermal_boxes
from frontend.streamlit.components.thermography import editor as thermal_editor
from frontend.streamlit.components.thermography.wizard import edit_parts

st.set_page_config(layout='wide')
apply_global_style()
page = Path(__file__).resolve().parents[2] / 'streamlit/pages/Termografia.py'
for node in ast.walk(ast.parse(page.read_text(encoding='utf-8'))):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'html':
        st.html(ast.literal_eval(node.args[0]))
image = Image.new('RGB', (640, 600), '#15283a')
draw = ImageDraw.Draw(image)
boxes = dict(left=dict(left=80, top=20, width=160, height=560), right=dict(left=330, top=20, width=160, height=560))
for box in boxes.values():
    draw.rectangle((box['left'], box['top'], box['left'] + box['width'], box['top'] + box['height']), fill='#d56831')
bar = dict(left=580, top=70, width=20, height=400)
def annotate_fixture(source, regions):
    preview = source.copy()
    pencil = ImageDraw.Draw(preview)
    for label, region in regions.items():
        x, y, w, h = (region[name] for name in ('left', 'top', 'width', 'height'))
        pencil.rectangle((x, y, x + w, y + h), outline='cyan', width=3)
    return preview
thermal_editor.annotate_boxes = annotate_fixture
item = st.session_state.setdefault('thermography_items', {}).setdefault('synthetic', {})
item.setdefault('part_settings_v4', {side: dict(cuts=[45, 57, 85], axis='vertical', foot_at_end=True) for side in boxes})
step = st.session_state.setdefault('fixture_step', 2)
st.title('Diagnóstico dos editores térmicos')
st.caption(f'Etapa {step}')
st.json(item.get('manual_boxes', {}))
if step == 2:
    if st.button('Ajustar regiões'):
        edit_thermal_boxes('synthetic', image, boxes, bar)
    if st.button('Continuar'):
        st.session_state['fixture_step'] = 3
        st.rerun()
else:
    if st.button('Redefinir regiões'):
        edit_parts('synthetic', image, dict(boxes={**boxes, **item.get('manual_boxes', {})}, overlay=image))
    if st.button('Voltar'):
        st.session_state['fixture_step'] = 2
        st.rerun()
