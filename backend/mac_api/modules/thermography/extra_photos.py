"""Validação de fotos anexadas, preservando os bytes originais."""
import base64
import binascii
import io

from PIL import Image

MAX_PHOTOS = 10
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024


def validate_photos(photos):
    if not isinstance(photos, list) or len(photos) > MAX_PHOTOS:
        raise ValueError('Anexe até 10 fotos extras.')
    validated = []
    total = 0
    for photo in photos:
        if not isinstance(photo, dict):
            raise ValueError('Foto extra inválida.')
        name, content = photo.get('name'), photo.get('content')
        if not isinstance(name, str) or not 1 <= len(name) <= 255 or not isinstance(content, str):
            raise ValueError('Foto extra inválida.')
        if len(content) > 4 * ((MAX_PHOTO_BYTES + 2) // 3):
            raise ValueError('Cada foto extra pode ter até 5 MB.')
        try:
            raw = base64.b64decode(content, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ValueError('Foto extra inválida.') from error
        if len(raw) > MAX_PHOTO_BYTES:
            raise ValueError('Cada foto extra pode ter até 5 MB.')
        total += len(raw)
        if total > MAX_TOTAL_BYTES:
            raise ValueError('As fotos extras podem ter até 20 MB no total.')
        try:
            with Image.open(io.BytesIO(raw), formats=['JPEG', 'PNG']) as image:
                if image.width * image.height > 16 * 1024 * 1024:
                    raise ValueError('Resolução da foto extra excede o limite.')
                image.load()
                extension = 'jpg' if image.format == 'JPEG' else 'png'
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError('Envie uma foto extra válida em JPG ou PNG.') from error
        validated.append((name, raw, extension))
    return validated
