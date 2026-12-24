from io import BytesIO
from PIL import Image, ImageDraw, ImageFont, ImageOps
from django.core.files.base import ContentFile
from rest_framework.exceptions import ValidationError

def build_preview(upload):
    if upload.size > 10*1024*1024:
        raise ValidationError({'image':'Maximum file size is 10 MB.'})
    try:
        with Image.open(upload) as image:
            if image.format not in {'JPEG','PNG','WEBP'} or image.width*image.height > 40_000_000:
                raise ValueError('Invalid format or dimensions')
            image = ImageOps.exif_transpose(image)
            image.load()
            width,height = image.size
            image = image.convert('RGB')
            image.thumbnail((1400,1000))
            layer = Image.new('RGBA',image.size)
            draw = ImageDraw.Draw(layer)
            font = ImageFont.load_default(size=max(12,min(image.size)//20))
            label='VIEW BY WORLD'
            label_width=int(draw.textlength(label,font=font))
            horizontal_step=label_width+max(45,image.width//5)
            vertical_step=max(65,image.height//3)
            for row,y in enumerate(range(vertical_step//2,image.height,vertical_step)):
                offset=horizontal_step//2 if row%2 else image.width//12
                for x in range(offset-horizontal_step,image.width,horizontal_step):
                    draw.text((x,y),label,font=font,fill=(255,255,255,105),stroke_width=1,stroke_fill=(0,0,0,75))
            image = Image.alpha_composite(image.convert('RGBA'),layer).convert('RGB')
            buffer = BytesIO()
            image.save(buffer,format='JPEG',quality=86)
            upload.seek(0)
            return ContentFile(buffer.getvalue(),name='preview.jpg'),width,height
    except (ValueError,OSError,Image.DecompressionBombError):
        raise ValidationError({'image':'Upload a valid JPEG, PNG or WebP image up to 40 megapixels.'})
