"""Small synthetic image inputs for tests; never used to populate the catalog."""
from io import BytesIO

from PIL import Image, ImageDraw


def jpeg_fixture(theme='forest'):
    image = Image.new('RGB', (400, 300), '#243d32' if theme == 'forest' else '#35556b')
    draw = ImageDraw.Draw(image)
    if theme == 'forest':
        for x in range(25, 400, 45):
            draw.ellipse((x - 18, 35, x + 18, 175), fill='#78a55a')
        draw.rectangle((0, 205, 400, 300), fill='#526c3e')
    else:
        draw.rectangle((0, 185, 400, 300), fill='#d18b52')
        draw.polygon([(0, 190), (80, 85), (145, 190)], fill='#b9c5c8')
        draw.polygon([(120, 190), (255, 45), (400, 190)], fill='#e3e8df')
    data = BytesIO()
    image.save(data, format='JPEG', quality=90)
    return data.getvalue()
