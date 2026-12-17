"""Fluxo guiado; imagens e rascunho permanecem somente na sessão."""
import hashlib
import io

import numpy as np
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
from PIL import Image, ImageDraw
from frontend.streamlit.components.image_fonts import image_font
from frontend.streamlit.components.body_muscles import body_muscles_map
from streamlit_drawable_konva import st_canvas

from frontend.streamlit.api_client.thermal_client import (
    annotate_boxes, image_regions, detect_colorbar_box, leg_part_metrics, DEFAULT_PART_CUTS,
    temperature_from_scale_percentage,
)
from frontend.streamlit.components.thermography.editor import (
    LEGS, VIEW_LABELS, DEFAULT_MIN_TEMPERATURE, DEFAULT_MAX_TEMPERATURE,
    load_thermography, image_signature, cached_temperature_scale,
    _display_image, _parts_preview,
    edit_thermal_boxes, edit_thermal_mask, segmented_analysis,
)
from frontend.streamlit.presentation.thermography_data import athlete_label
from frontend.streamlit.presentation.thermal_zones import ZONE_BUTTONS, normalize_zone_selection, zone_caption
from frontend.streamlit.components.thermography.dialog_layout import dialog_canvas_limits, editor_dialog, editor_widget_key
from frontend.streamlit.components.thermography.draft_state import clear_analysis_draft, reset_after_saved_analysis, set_metadata_widgets

STEPS = ('Dados da coleta', 'Imagens e rotação', 'Regiões das pernas e barra de cores',
         'Divisão anatômica', 'Segmentação', 'Cálculo da termografia', 'Resumo da coleta')


def centered_preview(image, caption=None, max_width=700, max_height=400):
    preview, _ = _display_image(image, max_width=max_width, max_height=max_height)
    with st.container(horizontal=True, horizontal_alignment='center'):
        st.image(preview, caption=caption, width='content')


def rotate_right(view):
    entry = st.session_state['thermal_uploads'][view]
    # O backend recebe graus anti-horários: -90 equivale a 270.
    entry['rotation'] = (entry['rotation'] - 90) % 360


def segmented_preview_image(image, masks):
    """Prévia visual sem fundo e sem alterar a matriz usada nos cálculos."""
    mask = np.logical_or.reduce(list(masks.values()))
    return Image.composite(image.convert('RGB'), Image.new('RGB', image.size, 'black'),
                           Image.fromarray(mask.astype(np.uint8) * 255))


def rotated_view(content, degrees):
    image = load_thermography(content).rotate(degrees, expand=True)
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    normalized = buffer.getvalue()
    return image, normalized, image_signature(normalized)


def select_thermal_zone(item_key, zone):
    st.session_state['thermography_items'][item_key]['thermal_zone'] = zone


def render_zone_control(item, item_key):
    zone_selected = normalize_zone_selection(item)
    with st.container(border=True):
        st.caption('Visualizar zonas de temperatura')
        for column, (zone, label) in zip(st.columns(3), ZONE_BUTTONS.items()):
            column.button(label, key=f'wizard_zone_{zone}_{item_key}', width='stretch',
                          type='primary' if zone_selected == zone else 'secondary',
                          on_click=select_thermal_zone, args=(item_key, zone))


def cuts_from_objects(objects, extent, foot_at_end, coordinate='x'):
    """Converte as três linhas arrastadas em percentuais da coxa ao pé."""
    if len(objects) != 3 or extent <= 0:
        raise ValueError('Mantenha as três divisões na imagem.')
    positions = [float(obj[coordinate]) for obj in objects]
    if not all(np.isfinite(position) for position in positions):
        raise ValueError('As posições devem ser finitas.')
    percentages = sorted(round(100 * (p / extent if foot_at_end else 1 - p / extent))
                         for p in positions)
    if not 0 < percentages[0] < percentages[1] < percentages[2] < 100:
        raise ValueError('Os limites devem ficar dentro da perna e separados entre si.')
    return percentages


@editor_dialog('Redefinir regiões', width='large')
def edit_parts(item_key, image, analysis):
    item = st.session_state['thermography_items'][item_key]
    side_label = st.radio('Perna', list(LEGS), horizontal=True,
                         key=f'parts_side_{item_key}')
    side = LEGS[side_label]
    setting = item['part_settings_v4'][side]
    setting.update(axis='vertical', foot_at_end=True)
    box = analysis['boxes'][side]
    bounds = (box['left'], box['top'], box['left']+box['width'], box['top']+box['height'])
    preview = analysis['overlay'].crop(bounds)
    limits = dialog_canvas_limits(f'parts_{item_key}', toolbar=False)
    if limits is None:
        return
    max_width, max_height = limits
    background, _ = _display_image(preview, max_width=max_width, max_height=max_height)
    extent = background.height
    draw = ImageDraw.Draw(background)
    draw.rectangle((0, 0, background.width - 1, background.height - 1),
                   outline='#00e5ff', width=5)
    font = image_font(25)
    limits = [0, *[extent * cut / 100 for cut in setting['cuts']], extent]
    for label, first, last in zip(('Coxa', 'Joelho', 'Canela', 'Pé'), limits, limits[1:]):
        draw.text((background.width / 2, (first + last) / 2), label,
                  fill='white', font=font, anchor='mm', stroke_width=1, stroke_fill='black')
    drawing = {'objects': [dict(type='rect', id=f'boundary_{index}',
                               x=0, y=extent * cut / 100,
                               width=background.width, height=12,
                               fill=color, stroke=color, strokeWidth=0,
                               scalable=False, rotatable=False, deletable=False,
                               dragConstraint={'type': 'axis', 'axis': {'x': 0, 'y': 1}})
                           for index, (cut, color) in enumerate(zip(setting['cuts'], ['#00e5ff', '#ffff00', '#ff9f1c']))]}
    scenes = item.setdefault('part_scenes', {})
    geometries = item.setdefault('part_scene_geometry', {})
    geometry = (bounds, background.size)
    if geometries.get(side) != geometry:
        scenes.pop(side, None)
        geometries[side] = geometry
    drawing = scenes.get(side, drawing)
    st.caption('Arraste e solte as linhas. As posições são salvas automaticamente, de cima para baixo.')
    with st.container(horizontal=True, horizontal_alignment='center'):
        with st.container(width=background.width):
            canvas = st_canvas(background_image=background, width=background.width,
                       height=background.height, drawing_mode='transform',
                       initial_drawing=drawing, display_toolbar=False,
                       transform_options={'allow_scale': False, 'allow_rotate': False, 'allow_delete': False},
                       key=editor_widget_key(f'parts_canvas_{item_key}_{side}_{bounds}_vertical_{background.size}'))
    if canvas.json_data:
        try:
            cuts = cuts_from_objects(canvas.json_data['objects'], extent, True, 'y')
        except (ValueError, KeyError, TypeError) as error:
            st.error(str(error))
        else:
            scenes[side] = canvas.json_data
            if cuts != setting['cuts']:
                setting['cuts'] = cuts
                # Atualizar rótulos sem fechar o diálogo. O primeiro desenho
                # ainda pode ocorrer num rerun completo, que não aceita este scope.
                context = get_script_run_ctx()
                if context is not None and context.fragment_ids_this_run:
                    st.rerun(scope='fragment')
    if st.button('Concluir', type='primary', width='stretch'):
        st.rerun()


@st.dialog('Iniciar outra análise')
def restart_analysis():
    st.warning('Os dados e imagens da análise atual serão descartados da sessão. '
               'Registros no banco e coletas já adicionadas à timeline não serão alterados.')
    if st.button('Confirmar nova análise', width='stretch'):
        clear_analysis_draft()
        st.rerun()

    if st.button('Concluir', type='primary', width='stretch', key='close_restart_analysis'):
        st.rerun()


def navigate(step, valid=True):
    if step in (1, 2, 3, 4, 6):
        st.html('<div style="height: 1.25rem" aria-hidden="true"></div>')
    left, right = st.columns(2, gap='large')
    if left.button('Voltar', disabled=step == 0, key='thermal_previous', width='stretch'):
        if step == 1:
            st.session_state['thermal_restore_metadata_widgets'] = True
        st.session_state['thermal_step'] = step - 1
        st.rerun()
    if step < len(STEPS)-1 and right.button('Continuar', type='primary',
                                           disabled=not valid, key='thermal_next', width='stretch'):
        st.session_state['thermal_step'] = step + 1
        st.rerun()
    if step == len(STEPS)-1 and right.button('Iniciar outra análise', width='stretch'):
        restart_analysis()
    from .history import render_history_button
    history_column, save_column = st.columns(2, gap='large')
    with history_column:
        render_history_button(st.session_state.get('thermal_available_players', {}))
    with save_column:
        from .save_flow import render_save_button
        render_save_button(step)


def render_wizard(athletes_by_id):
    reset_after_saved_analysis()
    st.session_state['thermal_available_players'] = athletes_by_id
    step = st.session_state.setdefault('thermal_step', 0)
    draft = st.session_state.setdefault('thermal_draft', {})
    from frontend.streamlit.api_client.contracts import current_sao_paulo_date
    draft.setdefault('collected_at', current_sao_paulo_date())
    st.progress((step+1)/len(STEPS), text=f'Etapa {step+1} de {len(STEPS)} — {STEPS[step]}')
    if step == 6:
        calculation = st.session_state.get('thermal_calculation')
        if calculation is None:
            st.warning('Volte à etapa de cálculo para preparar os dados da coleta.')
            navigate(step)
        return calculation
    if step == 0:
        from .extra_photos import render_extra_photos
        set_metadata_widgets(draft, overwrite=st.session_state.pop('thermal_restore_metadata_widgets', False))
        columns = st.columns(2)
        ids = list(athletes_by_id)
        with columns[0]:
            selected = st.session_state['thermography_player']
            if selected not in ids:
                st.session_state['thermography_player'] = None
            player = st.selectbox('Jogador *', ids,
                                  index=None,
                                  format_func=lambda value: athlete_label(athletes_by_id[value]),
                                  key='thermography_player')
        with columns[1]:
            mass = st.number_input('Massa (kg) *', min_value=0.1, value=None,
                                   step=0.1, key='thermography_mass')
        st.markdown('<h3 style="font-size:16px;line-height:1.4;margin:0;padding:0">EVA por região</h3>',
                    unsafe_allow_html=True,
                    help='Selecione uma região para informar a intensidade de 0 a 10.')
        if 'thermal_eva_map_state' not in st.session_state:
            values = draft.get('regional_eva') or {}
            st.session_state['thermal_eva_map_state'] = dict(active=None, bodyState={
                identifier: dict(intensity=value, selected=False) for identifier, value in values.items()})
        eva_state = body_muscles_map(
            key=f'thermal_eva_map_{st.session_state.get("thermal_upload_generation", 0)}',
            state_key='thermal_eva_map_state', view='BOTH',
            custom_grouping=True, legs_only=True, compact=True,
        )
        values = {identifier: value['intensity'] for identifier, value in eva_state['bodyState'].items()}
        if values or 'regional_eva' not in draft:
            draft['regional_eva'] = values
        pain = None
        # Não reutilizar o antigo campo geral ao reabrir sessões anteriores.
        st.session_state['thermography_pain_score'] = pain
        notes = st.text_area('Observações', value='', key='thermography_observations')
        draft.update(player=player, mass=mass, pain=pain, notes=notes)
        render_extra_photos()
        navigate(step, player is not None and mass is not None)
        return None
    uploads = st.session_state.setdefault('thermal_uploads', {})
    if step == 1:
        for column, view in zip(st.columns(2, gap='large'), VIEW_LABELS):
            with column:
                uploaded = st.file_uploader(f'Imagem de {VIEW_LABELS[view].lower()}',
                                            type=['png', 'jpg', 'jpeg'], key=f'thermography_{view}_upload_{st.session_state.get("thermal_upload_generation", 0)}')
                if uploaded is not None:
                    content = uploaded.getvalue()
                    if uploads.get(view, {}).get('content') != content:
                        uploads[view] = dict(name=uploaded.name, content=content, rotation=0)
                if view in uploads:
                    entry = uploads[view]
                    try:
                        image, _, _ = rotated_view(entry['content'], entry['rotation'])
                        centered_preview(image, caption=entry['name'])
                        entry.pop('error', None)
                    except ValueError as error:
                        entry['error'] = str(error)
                        st.error(str(error))
        for button_column, view in zip(st.columns(2, gap='large'), VIEW_LABELS):
            if view in uploads:
                button_column.button('Girar 90° para a direita', width='stretch',
                                     key=f'thermal_rotation_{view}_{image_signature(uploads[view]["content"])}',
                                     on_click=rotate_right, args=(view,))
        navigate(step, all(view in uploads and not uploads[view].get('error') for view in VIEW_LABELS))
        return None
    views, metrics = {}, {}
    items = st.session_state.setdefault('thermography_items', {})
    valid = True
    for view in VIEW_LABELS:
        entry = uploads[view]
        image, content, signature = rotated_view(entry['content'], entry['rotation'])
        views[view] = dict(name=entry['name'], image=image, content=content, signature=signature)
        key = f'{view}:{signature}'
        if key not in items:
            try:
                scale = cached_temperature_scale(entry['content'])
            except ValueError:
                scale = dict(minimum_temperature=DEFAULT_MIN_TEMPERATURE,
                             maximum_temperature=DEFAULT_MAX_TEMPERATURE)
            items[key] = {**scale, 'threshold_percentage': 90.0, 'image_rotation': entry['rotation']}
    box_actions = {}
    for column, view in zip(st.columns(2, gap='large'), VIEW_LABELS):
        with column:
            st.markdown(f'#### {VIEW_LABELS[view]}')
            source = views[view]
            image = source['image']
            key = f'{view}:{source["signature"]}'
            item = items[key]
            zone = normalize_zone_selection(item)
            settings = item.setdefault('part_settings_v4', {side: dict(cuts=list(DEFAULT_PART_CUTS), axis='vertical', foot_at_end=True) for side in LEGS.values()})
            for setting in settings.values():
                setting.update(axis='vertical', foot_at_end=True)
            if step == 5:
                columns = st.columns(2)
                item['minimum_temperature'] = columns[0].number_input('Tmin (°C)', value=float(item['minimum_temperature']), step=0.1, key=f'wizard_tmin_{key}')
                item['maximum_temperature'] = columns[1].number_input('Tmax (°C)', value=float(item['maximum_temperature']), step=0.1, key=f'wizard_tmax_{key}')
                if item['maximum_temperature'] > item['minimum_temperature']:
                    render_zone_control(item, key)
                else:
                    st.error('Tmax deve ser maior que Tmin.')
                    valid = False
                    continue
            if step in (2, 3):
                try:
                    saved = item.get('saved_analysis')
                    if saved and set(saved.get('boxes', {})) == {'right', 'left'}:
                        bar = saved.get('colorbar_box') or detect_colorbar_box(image)[0]
                        regions = dict(boxes=saved['boxes'], colorbar_box=bar, segmentation_warning=None)
                    else:
                        regions = image_regions(image, view, item['image_rotation'])
                    automatic, colorbar = regions['boxes'], regions['colorbar_box']
                    if regions.get('segmentation_warning'):
                        st.warning(regions['segmentation_warning'])
                        if set(item.get('manual_boxes', {})) != {'right', 'left'}:
                            valid = False
                    boxes = {**automatic, **item.get('manual_boxes', {})}
                    preview = annotate_boxes(image, {'Perna direita': boxes['right'], 'Perna esquerda': boxes['left'], 'Barra térmica': item.get('manual_colorbar_box', colorbar)})
                except ValueError as error:
                    st.error(str(error))
                    valid = False
                    continue
                if step == 2:
                    centered_preview(preview, caption='Área das pernas', max_width=700, max_height=400)
                    box_actions[view] = (key, image, automatic, colorbar)
                else:
                    geometry = dict(boxes=boxes, overlay=image)
                    centered_preview(_parts_preview(image, geometry, settings),
                                     caption='Divisão anatômica')
                    if st.button('Redefinir regiões', key=f'wizard_parts_{key}', width='stretch'):
                        edit_parts(key, image, geometry)
                continue
            minimum, maximum = item['minimum_temperature'], item['maximum_temperature']
            if step != 5 and maximum <= minimum:
                # A geometria pode ser ajustada mesmo com escala ainda inválida;
                # o envio só é liberado após a correção na etapa de cálculo.
                minimum, maximum = DEFAULT_MIN_TEMPERATURE, DEFAULT_MAX_TEMPERATURE
            threshold = temperature_from_scale_percentage(minimum, maximum, item['threshold_percentage'])
            item['threshold_temperature'] = threshold
            try:
                analysis = segmented_analysis(image, view, minimum, maximum, threshold, item)
            except ValueError as error:
                st.error(str(error))
                valid = False
                continue
            metrics[view] = analysis['metrics']
            if step == 5:
                anatomical = _parts_preview(image, dict(boxes=analysis['boxes'], overlay=image), settings)
                previews = (anatomical, segmented_preview_image(image, analysis['masks']), analysis['hot_overlay'])
                captions = ('Divisão anatômica', 'Pernas segmentadas',
                            zone_caption(analysis, zone))
                for preview_column, preview, caption in zip(st.columns(3), previews, captions):
                    with preview_column:
                        centered_preview(preview, caption=caption)
            else:
                columns = st.columns(2)
                with columns[0]:
                    centered_preview(analysis['overlay'], caption='Área segmentada')
                with columns[1]:
                    centered_preview(segmented_preview_image(image, analysis['masks']),
                                     caption='Pernas segmentadas')
            if step == 4 and st.button('Ajustar área perna', key=f'wizard_mask_{key}', width='stretch'):
                edit_thermal_mask(key, image, analysis)
            if step == 5:
                for column, (label, side) in zip(st.columns(2), LEGS.items()):
                    metric = analysis['metrics'][side]
                    lines = [f'**{label}:**']
                    setting = settings[side]
                    parts, _ = leg_part_metrics(analysis['temperatures'], analysis['masks'][side], analysis['threshold'], tuple(setting['cuts']), axis=setting['axis'], foot_at_end=setting['foot_at_end'], region_box=analysis['boxes'][side], thermal_zone=item['thermal_zone'])
                    for name, part in parts.items():
                        part_label = 'Pé' if name == 'pe' else name.capitalize()
                        lines.append(f'{part_label}: **{part["hot_percentage"]:.1f}%** (de {part["total_pixels"]}px)')
                    lines.append(f'Total: **{metric["hot_percentage"]:.1f}%** (de {metric["total_pixels"]}px)')
                    column.markdown('  \n'.join(lines))
    if step == 2:
        # Uma única linha de ações, independente da altura de cada prévia.
        # A grade usa o mesmo espaçamento dos botões Voltar/Continuar.
        for button_column, view in zip(st.columns(2, gap='large'), VIEW_LABELS):
            if view in box_actions:
                key, image, automatic, colorbar = box_actions[view]
                if button_column.button('Ajustar regiões', key=f'wizard_boxes_{key}', width='stretch'):
                    edit_thermal_boxes(key, image, automatic, colorbar)
    if step == 5:
        if valid:
            signature = hashlib.sha256((views['front']['signature']+views['back']['signature']).encode()).hexdigest()
            st.session_state['thermal_calculation'] = (draft, views, items, metrics, signature)
        else:
            st.session_state.pop('thermal_calculation', None)
    navigate(step, valid)
    return None
