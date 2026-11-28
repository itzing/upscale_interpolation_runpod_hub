import json, unittest, tempfile
from pathlib import Path
from upscale_controls import resolve_controls, build_workflow, convert_image

ROOT=Path(__file__).parent

class ControlsTest(unittest.TestCase):
    def image(self, options=None, w=128,h=96):
        return resolve_controls({'version':1,**(options or {})},'image',w,h)
    def video(self, options=None,fps=24):
        return resolve_controls({'version':1,**(options or {})},'video',128,96,fps)

    def test_default_advanced_image_matches_legacy_model_settings(self):
        c=self.image();p=build_workflow(ROOT/'workflow',c,'input.png','image')
        original=json.loads((ROOT/'workflow/image_upscale.json').read_text())
        original['16']['inputs']['image']='input.png'
        original['10']['inputs'].update(resolution=192,max_resolution=8192)
        self.assertEqual(p,original)
        self.assertEqual(c['output'],dict(width=256,height=192,dimensionsEstimated=True,fps=None,format='png'))

    def test_real_node_mapping_and_no_shared_mutation(self):
        c=self.image({'resize':{'shortSide':256,'maxSide':512},'seedVR':{'seed':7,'colorCorrection':'none','inputNoise':0.01,'latentNoise':0.02},
            'performance':{'blocksToSwap':20,'encodeTileSize':512,'decodeTileSize':512}})
        p=build_workflow(ROOT/'workflow',c,'a.png','image')
        self.assertEqual(p['10']['inputs']['seed'],7)
        self.assertEqual(p['10']['inputs']['resolution'],256)
        self.assertEqual(p['10']['inputs']['input_noise_scale'],0.01)
        self.assertEqual(p['14']['inputs']['blocks_to_swap'],20)
        self.assertEqual(p['13']['inputs']['encode_tile_size'],512)
        self.assertEqual(json.loads((ROOT/'workflow/image_upscale.json').read_text())['10']['inputs']['seed'],42)

    def test_interpolation_only_removes_upscaler_and_keeps_audio(self):
        c=self.video({'mode':'interpolate','interpolation':{'multiplier':3,'fastMode':False}})
        p=build_workflow(ROOT/'workflow',c,'x.mp4','video')
        self.assertFalse(set(('10','13','14')) & set(p))
        self.assertEqual(p['26']['inputs']['frames'],['22',0])
        self.assertEqual(p['26']['inputs']['multiplier'],3)
        self.assertEqual(p['25']['inputs']['frame_rate'],72)
        self.assertEqual(p['25']['inputs']['audio'],['22',1])
        self.assertEqual((c['output']['width'],c['output']['height']),(128,96))

    def test_video_controls_build_only_no_video_inference(self):
        c=self.video({'mode':'upscale_and_interpolate','seedVR':{'batchSize':9,'temporalOverlap':2},
            'output':{'videoFormat':'vp9-webm','crf':28,'preserveAudio':False}})
        p=build_workflow(ROOT/'workflow',c,'x.mp4','video')
        self.assertEqual(p['10']['inputs']['batch_size'],9)
        self.assertEqual(p['25']['inputs']['format'],'video/engui-vp9-webm')
        self.assertNotIn('audio',p['25']['inputs'])

    def test_reject_invalid_options(self):
        cases=[
            {'version':2}, {'unknown':True},{'resize':{'scale':2,'shortSide':128}},
            {'resize':{'scale':True}},{'resize':{'shortSide':127}}, {'seedVR':{'seed':-1}},
            {'seedVR':{'colorCorrection':'invented'}},{'seedVR':{'batchSize':5}},
            {'output':{'imageQuality':90}}, {'output':{'videoFormat':'h264-mp4'}},
            {'performance':{'decodeTileSize':128,'decodeTileOverlap':128}},
            {'performance':{'encodeTiled':False,'encodeTileSize':512}},
            {'performance':{'blocksToSwap':2,'ditOffload':'cuda:0'}},
            {'seedVR':{'model':'other'}},{'interpolation':{}},{'mode':'interpolate'},
        ]
        for options in cases:
            with self.subTest(options=options), self.assertRaises((ValueError,TypeError)):self.image(options)
        for options in [{'mode':'interpolate','resize':{}},{'mode':'interpolate','performance':{}},
            {'seedVR':{'batchSize':8}}, {'seedVR':{'batchSize':1}}, {'output':{'imageFormat':'jpeg'}}]:
            with self.subTest(options=options), self.assertRaises(ValueError):self.video(options)
        with self.assertRaises(ValueError):self.video({'mode':'interpolate'},fps=0)
        with self.assertRaises(ValueError):self.video({'mode':'interpolate'},fps=200)
        with self.assertRaises(ValueError):self.image({'resize':{'shortSide':4096}},w=200,h=100)

    def test_proportional_cap(self):
        c=self.image({'resize':{'shortSide':512,'maxSide':512}})
        self.assertEqual(c['output']['width'],512)
        self.assertEqual(c['output']['height'],384)

    def test_export_on_tiny_image(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'image.png';Image.new('RGBA',(16,12),(255,0,0,0)).save(p)
            for fmt in ['jpeg','webp']:
                result=convert_image(str(p),self.image({'output':{'imageFormat':fmt,'imageQuality':90}}))
                with Image.open(result) as im:
                    self.assertEqual(im.size,(16,12));self.assertEqual(im.format,fmt.upper())
                    if fmt=='jpeg':self.assertEqual(im.getpixel((0,0)),(255,255,255))

if __name__=='__main__':unittest.main()
