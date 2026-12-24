"""Local CLIP image/text inference and visual metadata."""
import logging
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps
from django.conf import settings

log = logging.getLogger(__name__)
TAGS = ['mountains','forest','ocean','beach','coast','city','architecture','night','street','rain','nature','flowers','wildlife','portrait','sunset','sunrise','desert','travel','snow','waterfall','lake','roads','buildings','plants','food','people','sky','clouds','abstract','minimalism','tropical','macro']
COLORS = {'black':(25,25,25),'white':(240,240,240),'gray':(130,130,130),'red':(190,40,40),'orange':(220,120,40),'yellow':(215,190,55),'green':(65,120,60),'blue':(45,95,160),'teal':(40,150,145),'purple':(110,70,150),'brown':(125,85,55)}

def available():
    return all((settings.AI_MODEL_DIR / name).is_file() for name in ['tokenizer.json','text_model_quantized.onnx','vision_model_quantized.onnx'])

@lru_cache(maxsize=2)
def session(kind):
    import onnxruntime as ort
    options=ort.SessionOptions()
    options.intra_op_num_threads=2
    options.inter_op_num_threads=1
    return ort.InferenceSession(str(settings.AI_MODEL_DIR/f'{kind}_model_quantized.onnx'),sess_options=options,providers=['CPUExecutionProvider'])

@lru_cache(maxsize=1)
def tokenizer():
    from tokenizers import Tokenizer
    t=Tokenizer.from_file(str(settings.AI_MODEL_DIR/'tokenizer.json'))
    t.enable_truncation(max_length=77)
    t.enable_padding(pad_id=49407,pad_token='<|endoftext|>',length=77)
    return t

def normalized(a):
    a=np.asarray(a,dtype=np.float32)
    return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1e-12)

def run_embedding(model,feed,output):
    names=[o.name for o in model.get_outputs()]
    if output not in names:
        raise RuntimeError(f'CLIP output {output} unavailable: {names}')
    return normalized(model.run([output],feed)[0])

def text_embeddings(texts):
    encoded=tokenizer().encode_batch(texts)
    ids=np.array([e.ids for e in encoded],dtype=np.int64)
    masks=np.array([e.attention_mask for e in encoded],dtype=np.int64)
    inputs={'input_ids':ids,'attention_mask':masks,'position_ids':np.broadcast_to(np.arange(ids.shape[1],dtype=np.int64),ids.shape).copy()}
    model=session('text')
    return run_embedding(model,{i.name:inputs[i.name] for i in model.get_inputs()},'text_embeds')

@lru_cache(maxsize=1)
def tag_vectors(): return text_embeddings([f'a photograph of {tag}' for tag in TAGS])

def image_embedding(image):
    img=ImageOps.fit(image.convert('RGB'),(224,224),method=Image.Resampling.BICUBIC)
    arr=np.array(img,dtype=np.float32)/255
    arr=(arr-np.array([.48145466,.4578275,.40821073],dtype=np.float32))/np.array([.26862954,.26130258,.27577711],dtype=np.float32)
    pixels=arr.transpose(2,0,1)[None,...]
    model=session('vision')
    return run_embedding(model,{'pixel_values':pixels},'image_embeds')[0]

def visual_metadata(photo):
    from .discovery import read_image,quality,dhash,matches_for
    from .models import Photo
    with photo.original.open('rb') as file:
        image,photo.file_hash=read_image(file)
        sample=image.resize((64,64)).quantize(colors=8).convert('RGB')
        counts=sample.getcolors(4096) or []
        rgb=max(counts,key=lambda x:x[0])[1] if counts else (130,130,130)
        photo.dominant_color=min(COLORS,key=lambda c:sum((a-b)**2 for a,b in zip(rgb,COLORS[c])))
        if available():
            try:
                vector=image_embedding(image)
                scores=tag_vectors()@vector
                photo.embedding=vector.tolist()
                photo.tags=[TAGS[i] for i in scores.argsort()[-5:][::-1]]
            except Exception:
                log.exception('Could not index image %s',photo.pk)
    photo.perceptual_hash=dhash(image)
    photo.quality_metrics=quality(image,photo.embedding or None)
    photo.duplicate_info=matches_for(photo.file_hash,photo.perceptual_hash,photo.embedding,Photo.objects.exclude(pk=photo.pk))
    photo.save(update_fields=['dominant_color','embedding','tags','file_hash','perceptual_hash','quality_metrics','duplicate_info'])

def ranked_photos(query,photos):
    from .discovery import translate_query
    query=translate_query(query)
    photos=list(photos)
    if not available() or not any(p.embedding for p in photos):
        words=set(query.lower().split())
        return sorted(photos,key=lambda p:len(words&set((p.title+' '+p.description+' '+p.category.name+' '+' '.join(p.tags)).lower().split())),reverse=True),False
    try:
        vector=text_embeddings([query[:500]])[0]
        return sorted(photos,key=lambda p:float(np.dot(p.embedding,vector)) if len(p.embedding)==len(vector) else -1.0,reverse=True),True
    except Exception:
        log.exception('AI search failed')
        return photos,False

def similar_photos(photo,photos):
    photos=list(photos)
    if photo.embedding:
        return sorted(photos,key=lambda p:float(np.dot(photo.embedding,p.embedding)) if len(p.embedding)==len(photo.embedding) else -1,reverse=True)
    return sorted(photos,key=lambda p:(p.category_id==photo.category_id,len(set(p.tags)&set(photo.tags))),reverse=True)
