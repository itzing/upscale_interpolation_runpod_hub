"""Strict optional MCP controls. No controls => legacy handler path, byte-for-byte workflows."""
import copy
import json
import math
from pathlib import Path

CONTRACT = json.loads(Path(__file__).with_name('upscale_contract.json').read_text())
GROUPS = CONTRACT['groups']

def resolve_controls(raw, media_type, width, height, fps=None):
    def bad(message): raise ValueError('Invalid upscale_options: ' + message)
    if not isinstance(raw, dict) or raw.get('version') != 1 or isinstance(raw.get('version'), bool):
        bad('version must be 1')
    if set(raw) - set(GROUPS) - {'version', 'mode'}: bad('unknown top-level fields')
    mode = raw.get('mode', 'upscale')
    if mode not in ('upscale', 'interpolate', 'upscale_and_interpolate'): bad('unknown mode')
    video = media_type == 'video'; interpolate = mode != 'upscale'; upscale = mode != 'interpolate'
    if not video and interpolate: bad('interpolation is video-only')
    if not upscale and any(k in raw for k in ('resize','seedVR','performance')): bad('interpolation-only rejects resize, seedVR, performance')
    if not interpolate and 'interpolation' in raw: bad('interpolation parameters require interpolation mode')
    if 'scale' in raw.get('resize', {}) and 'shortSide' in raw.get('resize', {}): bad('select scale OR shortSide')
    effective = {'version':1, 'mode':mode}
    for group, fields in GROUPS.items():
        provided = raw.get(group, {})
        if not isinstance(provided, dict) or set(provided)-set(fields): bad('unknown fields or invalid object: '+group)
        # Validate every explicitly supplied value before considering applicability.
        for key, value in provided.items():
            f = fields[key]
            if f['type'] == 'boolean':
                valid = type(value) is bool
            elif f['type'] == 'enum':
                valid = type(value) is not bool and value in f['values']
            else:
                valid = type(value) in (int,float) and math.isfinite(value) and f['min'] <= value <= f['max']
                if valid and f['type'] == 'integer': valid = value == int(value)
                if valid and f.get('multipleOf'): valid = value % f['multipleOf'] == 0
            if not valid: bad('out of range/type: '+group+'.'+key)
            if (f.get('videoOnly') and not video) or (f.get('imageOnly') and video): bad('field does not apply: '+group+'.'+key)
        if (not upscale and group in ('resize','seedVR','performance')) or (not interpolate and group == 'interpolation'): continue
        effective[group] = {key:provided.get(key, f.get('videoDefault',f['default']) if video else f['default'])
            for key,f in fields.items() if not (f.get('videoOnly') and not video) and not (f.get('imageOnly') and video)}
        effective[group] = {k:v for k,v in effective[group].items() if v is not None}
    if upscale:
        s=effective['seedVR'];p=effective['performance']
        if video and ((s['batchSize']-1)%4 or s['temporalOverlap']>=s['batchSize']): bad('batchSize must be 4n+1 and exceed temporalOverlap')
        for prefix in ('encode','decode'):
            if p[prefix+'TileOverlap'] >= p[prefix+'TileSize']: bad('overlap must be smaller than tile')
            if not p[prefix+'Tiled'] and any(prefix+k in raw.get('performance',{}) for k in ('TileSize','TileOverlap')): bad('explicit tiles require tiling')
        if (p['blocksToSwap']>0 or p['swapIoComponents']) and p['ditOffload']!='cpu': bad('swapping requires cpu')
    if not video and 'imageQuality' in raw.get('output',{}) and effective['output']['imageFormat']=='png': bad('PNG does not accept imageQuality')
    out_width,out_height=width,height
    if upscale:
        shortest=min(width,height)
        short_side=raw.get('resize',{}).get('shortSide', max(64, math.floor(shortest*effective['resize']['scale']/2)*2))
        if short_side>4096: bad('target short side exceeds 4096')
        factor=min(short_side/shortest,effective['resize']['maxSide']/max(width,height))
        out_width=max(2, math.floor(width*factor/2)*2);out_height=max(2,math.floor(height*factor/2)*2)
        effective['resize']={'shortSide':short_side,'maxSide':effective['resize']['maxSide']}
    if out_width*out_height>CONTRACT['limits']['maxOutputPixels'] or max(out_width,out_height)>CONTRACT['limits']['maxOutputSide']: bad('output exceeds pixel/edge limits')
    out_fps=(fps or 0)*effective['interpolation']['multiplier'] if interpolate else fps
    if interpolate and (not out_fps or not math.isfinite(out_fps) or out_fps>240): bad('invalid output FPS; maximum 240')
    return {'effective':effective,'output':{'width':out_width,'height':out_height,'dimensionsEstimated':upscale,'fps':out_fps,
        'format':effective['output']['videoFormat' if video else 'imageFormat']}}

def build_workflow(workflow_dir, controls, input_name, media_type):
    e=controls['effective'];mode=e['mode'];video=media_type=='video'
    filename='image_upscale.json' if not video else ('video_upscale_api.json' if mode=='upscale' else 'video_upscale_interpolation_api.json')
    prompt=json.loads((Path(workflow_dir)/filename).read_text())
    prompt['21' if video else '16']['inputs']['file' if video else 'image']=input_name
    if mode=='interpolate':
        # Bypass/remove the complete SeedVR branch: no upscaler weights or VAE execution.
        for node in ('10','13','14'): prompt.pop(node,None)
        prompt['26']['inputs']['frames']=['22',0]
    else:
        main=prompt['10']['inputs'];main.update(resolution=e['resize']['shortSide'],max_resolution=e['resize']['maxSide'])
        mapping={'seed':'seed','colorCorrection':'color_correction','inputNoise':'input_noise_scale','latentNoise':'latent_noise_scale',
            'batchSize':'batch_size','uniformBatchSize':'uniform_batch_size','temporalOverlap':'temporal_overlap','prependFrames':'prepend_frames'}
        main.update({dest:e['seedVR'][src] for src,dest in mapping.items() if src in e['seedVR']})
        p=e['performance']
        main['offload_device']=p['tensorOffload']
        prompt['13']['inputs'].update({dest:p[src] for src,dest in {
            'encodeTiled':'encode_tiled','encodeTileSize':'encode_tile_size','encodeTileOverlap':'encode_tile_overlap',
            'decodeTiled':'decode_tiled','decodeTileSize':'decode_tile_size','decodeTileOverlap':'decode_tile_overlap','vaeOffload':'offload_device'}.items()})
        prompt['14']['inputs'].update({dest:p[src] for src,dest in {
            'blocksToSwap':'blocks_to_swap','swapIoComponents':'swap_io_components','ditOffload':'offload_device'}.items()})
    if mode!='upscale':
        p=e['interpolation'];prompt['26']['inputs'].update({dest:p[src] for src,dest in {
            'multiplier':'multiplier','fastMode':'fast_mode','ensemble':'ensemble','scaleFactor':'scale_factor'}.items()})
        prompt['25']['inputs']['frame_rate']=controls['output']['fps']
    if video:
        p=e['output'];fmt='engui-vp9-webm' if p['videoFormat']=='vp9-webm' else p['videoFormat']
        prompt['25']['inputs'].update(format='video/'+fmt,crf=p['crf'])
        if not p['preserveAudio']:prompt['25']['inputs'].pop('audio',None)
    return prompt

def validate_runtime(prompt, object_info):
    """Fail before GPU inference if the baked node runtime cannot honor a scalar control."""
    for node_id in ('10','13','14','26'):
        if node_id not in prompt: continue
        node=prompt[node_id];info=object_info.get(node['class_type'])
        if not info: raise ValueError('Required node is unavailable: '+node['class_type'])
        inputs={**info.get('input',{}).get('required',{}),**info.get('input',{}).get('optional',{})}
        for key,value in node['inputs'].items():
            if isinstance(value,list):continue
            if key not in inputs: raise ValueError('Baked runtime cannot honor '+node['class_type']+'.'+key)
            spec=inputs[key];kind=spec[0];limits=spec[1] if len(spec)>1 and isinstance(spec[1],dict) else {}
            if isinstance(kind,list) and value not in kind: raise ValueError('Unsupported runtime choice for '+key)
            if type(value) in (int,float):
                if 'min' in limits and value<limits['min']:raise ValueError('Below runtime minimum: '+key)
                if 'max' in limits and value>limits['max']:raise ValueError('Above runtime maximum: '+key)
    if '25' in prompt:
        info=object_info.get(prompt['25']['class_type'],{}).get('input',{})
        formats={**info.get('required',{}),**info.get('optional',{})}.get('format',[[]])[0]
        if isinstance(formats,list) and prompt['25']['inputs']['format'] not in formats:
            raise ValueError('Requested video encoder format is unavailable in baked runtime')

def convert_image(result_path, controls):
    """SaveImage remains PNG internally; explicit export never changes legacy results."""
    from PIL import Image
    p=controls['effective']['output'];fmt=p['imageFormat']
    if fmt=='png':return result_path
    target=str(Path(result_path).with_suffix('.jpg' if fmt=='jpeg' else '.webp'))
    with Image.open(result_path) as image:
        if fmt=='jpeg':
            rgba=image.convert('RGBA');out=Image.new('RGB',rgba.size,'white');out.paste(rgba,mask=rgba.getchannel('A'))
            out.save(target,'JPEG',quality=p['imageQuality'],subsampling=0)
        else:image.save(target,'WEBP',quality=p['imageQuality'])
    return target
