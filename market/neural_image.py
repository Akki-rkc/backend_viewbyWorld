"""Neural foreground segmentation and subpixel super resolution."""
from functools import lru_cache
import numpy as np
from PIL import Image
from django.conf import settings
from rest_framework.exceptions import APIException

@lru_cache(maxsize=2)
def model(filename):
    import onnxruntime as ort
    path=settings.AI_MODEL_DIR/filename
    if not path.is_file():raise APIException(f'Model {filename} is not installed.')
    opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1;opts.log_severity_level=3
    return ort.InferenceSession(str(path),sess_options=opts,providers=['CPUExecutionProvider'])


def neural_background(image):
    session=model('u2netp.onnx')
    data=np.asarray(image.convert('RGB').resize((320,320)),dtype=np.float32)/255
    data=(data-np.array([.485,.456,.406],dtype=np.float32))/np.array([.229,.224,.225],dtype=np.float32)
    mask=session.run(None,{session.get_inputs()[0].name:data.transpose(2,0,1)[None]})[0].squeeze()
    minimum=float(mask.min());maximum=float(mask.max())
    if maximum>minimum:mask=(mask-minimum)/(maximum-minimum)
    alpha=Image.fromarray(np.uint8(np.clip(mask,0,1)*255)).resize(image.size,Image.Resampling.LANCZOS)
    result=image.convert('RGBA');result.putalpha(alpha)
    return result


def neural_upscale(image):
    session=model('super-resolution-10.onnx')
    y,cb,cr=image.convert('YCbCr').split()
    source=np.asarray(y,dtype=np.float32)/255
    h,w=source.shape;tile=192;pad=16
    padded=np.pad(source,((pad,(-h)%tile+pad),(pad,(-w)%tile+pad)),mode='edge')
    target=np.empty((h*3,w*3),dtype=np.float32)
    for y0 in range(0,h,tile):
        for x0 in range(0,w,tile):
            patch=padded[y0:y0+224,x0:x0+224][None,None]
            output=session.run(None,{session.get_inputs()[0].name:patch})[0].squeeze()
            hh=min(tile,h-y0)*3;ww=min(tile,w-x0)*3
            target[y0*3:y0*3+hh,x0*3:x0*3+ww]=output[pad*3:pad*3+hh,pad*3:pad*3+ww]
    lum=Image.fromarray(np.uint8(np.clip(target,0,1)*255))
    return Image.merge('YCbCr',(lum,cb.resize(lum.size,Image.Resampling.BICUBIC),cr.resize(lum.size,Image.Resampling.BICUBIC))).convert('RGB')

