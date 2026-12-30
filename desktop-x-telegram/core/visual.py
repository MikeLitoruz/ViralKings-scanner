"""CPU-only classification of Telegram and X thumbnails. No post text or source video."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit
from http.client import HTTPSConnection
from io import BytesIO
import json
import base64
import sys
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps
from tokenizers import Tokenizer, Padding

MODEL = Path(__file__).resolve().parents[2] / 'Viral-Scanner-Telegram' / 'visual-model'
LABELS = {
    'press': [
        'a politician or military officer giving a televised statement in front of a wall',
        'a close up of someone speaking to reporters outdoors surrounded by microphones',
        'a press conference, officials talking behind microphones with flags and a press backdrop',
        'a politician making a speech at a podium during a media briefing',
        'a press scrum with reporters holding microphones up to a speaker',
        'a panel of officials speaking at a press conference table'],
    'interview': [
        'close up of the face of a man giving a statement to the media outside',
        'a reporter talking into a microphone outdoors looking at the camera',
        'a television news interview showing a talking head against a room or office background with a name caption',
        'a live TV guest speaking into a webcam in a framed video call on a news channel',
        'a close up television interview with someone talking into a microphone',
        'two people in conversation in a studio interview or podcast',
        'a TV interview with a studio host and a guest talking in split screen windows',
        'a street interview with a reporter asking questions'],
    'studio': [
        'a woman standing alone presenting the television news in a virtual studio with a large colorful screen',
        'a TV host in front of a blue background reading from a tablet on a news channel',
        'a TV broadcast with multiple small video windows and a banner at the bottom',
        'a television talk show host standing beside a wall of political graphics',
        'a TV newscast, head and shoulders of a male or female newsreader facing the camera, with headlines across the bottom',
        'a TV anchor in a suit at a news desk in front of a blue or red digital newsroom background and a news ticker',
        'a television bulletin with a presenter on one side of the screen and breaking news footage on the other',
        'a portrait of a news presenter looking at the camera on a vertical social media news show with captions',
        'a television broadcast with a grid of talking heads and lower thirds',
        'a news host in a television studio in front of a large map presenting the news',
        'a journalist presenting a news bulletin to camera in a newsroom with monitors behind them',
        'a television news anchor seated behind a desk in a broadcast studio',
        'a close up of a presenter reading the news in a television studio',
        'a presenter standing in a studio in front of a wall of screens',
        'two presenters hosting a television show in a studio'],
    'bulletin': [
        'a television news graphic, headline, map or opening title without a presenter',
        'an image of a news headline or a live broadcast title card with no people visible',
        'a screenshot of text, a social media post, a document, or a quote card filling the screen',
        'a breaking news opening animation with large bold letters filling the screen',
        'a political news program thumbnail with cutout portraits and a large title',
        'a montage of headlines, portraits and large lettering advertising a news bulletin',
        'a TV news debate graphic with a grid of politicians, speakers and a headline',
        'a full screen graphic for the evening news with a clock and the word headlines',
        'a TV news channel promo with colorful text and pictures in several boxes'],
    'footage': [
        'a vertical social media video with white captions over a dark outdoor scene with black bars on the sides',
        'a dark smartphone video of city buildings at night with white writing in the middle',
        'a vertical mobile video with text over a view of rooftops and city lights',
        'a video of a real train arriving at a platform in a railway station',
        'footage of buses, cars or trucks moving along a road in a city',
        'a vertical phone recording of a street with people and buildings and subtitles',
        'handheld footage of an urban street at dusk or night with text over the scene',
        'a real video of a crowd outside in a public place seen from a distance',
        'a candid video of a pet, a dog, a cat, or wildlife in nature',
        'real life footage of injured people in a hospital, civilians or rescuers among debris',
        'a scene of everyday life, a street, buildings or people outdoors with a news ticker',
        'raw phone footage of an event on a street with people and vehicles',
        'drone footage of combat, explosions, fire, smoke or buildings',
        'real action footage from a surveillance camera or dashcam',
        'a video of people in a crowd, at a protest, or walking together',
        'a video showing an accident, nature, animals or sport',
        'documentary footage of a military vehicle, equipment or soldiers in action',
        'raw footage of people in a room at an event or ceremony',
        'news footage of an incident on location with subtitles and a TV channel logo',
        'outdoor event footage with a breaking news ticker and a lower third headline',
        'an outdoor incident recorded on a mobile phone with a news caption and no presenter',
        'a dark blurry video of the night sky, city lights, smoke and explosions',
        'a phone video shot through a window of a distant fire at night']
}

def session(kind):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(MODEL / (kind+'_model_quantized.onnx')),
                                sess_options=options, providers=['CPUExecutionProvider'])

def unit(rows):
    return rows / np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-8)

def prompts():
    tok = Tokenizer.from_file(str(MODEL / 'tokenizer.json'))
    tok.padding = Padding(pad_id=49407, pad_token='<|endoftext|>')
    labels = [label for label, texts in LABELS.items() for _ in texts]
    tokens = tok.compile().encode_batch([text for texts in LABELS.values() for text in texts])
    feed = {'input_ids': np.array([t.ids for t in tokens], dtype=np.int64),
            'attention_mask': np.array([t.attention_mask for t in tokens], dtype=np.int64)}
    encoder = session('text')
    encoded = encoder.run(['text_embeds'], {i.name:feed[i.name] for i in encoder.get_inputs()})[0]
    return np.array(labels), unit(encoded)

def fetch(url):
    conn = None
    try:
        if url.startswith('data:image/'):
            header, data = url.split(',', 1)
            if header not in ('data:image/jpeg;base64','data:image/png;base64','data:image/webp;base64') or len(data)>6666668:
                return None
            raw=base64.b64decode(data,validate=True)
        else:
            parts = urlsplit(url)
            if parts.scheme != 'https' or parts.netloc != 'pbs.twimg.com' or not parts.path.startswith('/'):
                return None
            conn = HTTPSConnection('pbs.twimg.com', timeout=9)
            conn.request('GET',parts.path+('?' + parts.query if parts.query else ''))
            res = conn.getresponse()
            if res.status != 200 or not res.getheader('Content-Type','').startswith('image/'):
                return None
            raw = res.read(5000001)
        if len(raw) > 5000000:
            return None
        with Image.open(BytesIO(raw),formats=('JPEG','PNG','WEBP')) as img:
            if img.width*img.height > 12000000 or min(img.size)<48:
                return None
            # Keep interview partners and microphones near the edges in the frame.
            rgb = ImageOps.exif_transpose(img).convert('RGB')
            square = ImageOps.pad(rgb,(224,224),method=Image.Resampling.BICUBIC,color=(123,117,104))
            # Use a second view of the centre to distinguish a ticker from a presenter.
            centre = ImageOps.fit(rgb,(224,224),method=Image.Resampling.BICUBIC,centering=(0.5,0.35))
            return np.stack([np.asarray(square),np.asarray(centre)])
    except Exception:
        return None
    finally:
        if conn:
            conn.close()

def main():
    urls = json.load(sys.stdin)
    labels, texts = prompts()
    model = session('vision')
    cfg = json.loads((MODEL/'preprocessor_config.json').read_text())
    mean, std = [np.array(cfg[k],dtype=np.float32) for k in ('image_mean','image_std')]
    with ThreadPoolExecutor(max_workers=8) as pool:
        # Bound queued images even when the network is faster than inference.
        pending = {i:pool.submit(fetch,url) for i,url in enumerate(urls[:24])}
        for i in range(len(urls)):
            image = pending.pop(i).result()
            if i+24 < len(urls):
                pending[i+24] = pool.submit(fetch,urls[i+24])
            label = 'unknown'
            if image is not None:
                pixels = ((image.astype(np.float32)/255-mean)/std).transpose(0,3,1,2)
                vector = model.run(['image_embeds'],{'pixel_values':pixels})[0]
                scores = unit(vector) @ texts.T
                # A banner alone is weak evidence. Give the complete scene more weight.
                contrast = scores - scores[:,labels=='footage'].max(axis=1,keepdims=True)
                evidence = 0.65*contrast[0] + 0.35*contrast[1]
                evidence[labels=='footage'] = -1
                winner = int(evidence.argmax())
                label = str(labels[winner]) if evidence[winner]>=0.0 else 'footage'
                # Keep borderline on-location mobile footage when text dominates the centre.
                if label == 'bulletin' and evidence[winner] < 0.008:
                    scene = LABELS['footage'][int(scores[0,labels=='footage'].argmax())]
                    if any(term in scene for term in ('mobile phone','street','smartphone','vertical','railway')):
                        label = 'uncertain'
            print(json.dumps([i,label]),flush=True)

if __name__ == '__main__':
    main()
