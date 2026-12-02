import unittest
import importlib.util
import math

if importlib.util.find_spec('torch') and importlib.util.find_spec('PIL') and importlib.util.find_spec('numpy'):
    import torch
    from PIL import Image, ImageDraw
    from franko_tei.ctc_experiment import (Model, prep, base, normalize, minimum_frames,
                                           loss_for, greedy, beam, split_rows, metrics)
else:
    raise unittest.SkipTest('optional CPU OCR dependencies absent')


class CTCExperiment(unittest.TestCase):
    def test_unicode(self):
        s = 'ѡ о ꙗ ѧ ꙋ ѹ оу ъ ь Ψ Ѱ ї й і ґ цр҃ⷭ.'
        self.assertEqual(base(s), 'ѡ о ꙗ ѧ ꙋ ѹ оу ъ ь Ψ Ѱ ї й і ґ цр.')
        self.assertEqual(normalize('і\u0308  й'), 'ї й')

    def test_ltr_aspect_ratio(self):
        im = Image.new('L', (100, 20), 255)
        ImageDraw.Draw(im).rectangle((3, 5, 15, 15), fill=0)
        x = prep(im)
        self.assertEqual(tuple(x.shape), (1, 1, 48, 240))
        self.assertGreater(float(x[..., :60].sum()), 10)
        self.assertEqual(float(x[..., -60:].sum()), 0)
        with self.assertRaises(ValueError):
            prep(Image.new('L', (100, 20), 255))

    def test_frames_unknown(self):
        self.assertEqual(minimum_frames('аа бб'), 7)
        z = torch.zeros(2, 1, 3).log_softmax(-1)
        with self.assertRaises(ValueError): loss_for(z, 'аа', 'аб')
        with self.assertRaises(ValueError): loss_for(z, 'ѳ', 'аб')
        self.assertTrue(math.isfinite(float(loss_for(z, '', 'аб'))))

    def test_decoding(self):
        z = torch.full((5, 3), -20.)
        for i, c in enumerate([1, 1, 0, 1, 2]): z[i, c] = 0
        z = z.log_softmax(-1)
        self.assertEqual(greedy(z, 'аб'), 'ааб')
        self.assertEqual(beam(z, 'аб')[0]['text'], 'ааб')

    def test_short_beam_excludes_impossible_paths(self):
        z = torch.zeros(2, 3).log_softmax(-1)
        candidates = beam(z, 'аб', width=100, k=100)
        self.assertEqual({x['text'] for x in candidates}, {'', 'а', 'б', 'аб', 'ба'})
        self.assertTrue(all(math.isfinite(x['log_score']) for x in candidates))

    def test_model_variable_width(self):
        m = Model(4, 3).eval()
        with torch.no_grad():
            for w in (48, 123, 240):
                a,b = m(torch.rand(1,1,48,w))
                self.assertEqual(tuple(a.shape), (w//2, 1, 5))
                self.assertEqual(tuple(b.shape), (w//2, 1, 4))

    def test_split_rejects_leakage_and_focal(self):
        r = {'id':'a','source':'III/195','scope':'human_reviewed_full_line',
             'approval':'user_review_submitted','reading':'ѡ'}
        self.assertEqual(split_rows([r], {'III/195':'train'})['train'], [r])
        with self.assertRaises(ValueError): split_rows([r, r], {'III/195':'train'})
        with self.assertRaises(ValueError): split_rows([dict(r,scope='line_context_focus_only')], {'III/195':'train'})
        with self.assertRaises(ValueError): split_rows([dict(r,approval='pending')], {'III/195':'train'})
        with self.assertRaises(ValueError): split_rows([r], {'III/195':'test','III/196':'train'})
        with self.assertRaises(ValueError): split_rows([dict(r,source='III/134')], {'III/134':'train'})

    def test_augmentation_is_seeded_and_does_not_wrap(self):
        from franko_tei.ctc_experiment import augment
        import random
        x=torch.zeros(1,1,48,100)
        x[..., :5]=1
        a=augment(x,random.Random(42))
        b=augment(x,random.Random(42))
        self.assertTrue(torch.equal(a,b))
        self.assertEqual(a.shape,x.shape)
        self.assertTrue(torch.equal(x[..., :5],torch.ones_like(x[..., :5])))
        self.assertLess(float(a[..., -10:].max()), .15)
        self.assertGreater(float(a[..., :12].max()), .65)

    def test_alignment_repeats_and_combining(self):
        from franko_tei.ctc_experiment import align
        z=torch.full((6,4),-30.)
        for i,c in enumerate([1,0,1,2,0,3]): z[i,c]=0.
        z=z.log_softmax(-1)
        a=align(z,'аа҃б','а҃б')
        self.assertEqual([(x['symbol'],x['start'],x['end']) for x in a['spans']],
                         [('а',0,1),('а',2,3),('҃',3,4),('б',5,6)])
        self.assertTrue(math.isfinite(a['log_likelihood']))
        self.assertLessEqual(a['viterbi_log_score'],a['log_likelihood']+1e-5)
        with self.assertRaises(ValueError): align(z,'ѳ','а҃б')
        with self.assertRaises(ValueError): align(z[:2],'аа','а҃б')
        self.assertEqual(align(z,'','а҃б')['spans'],[])

    def test_native_anchor_bounds(self):
        from franko_tei.ctc_experiment import native_anchor
        self.assertEqual(native_anchor(0,1,50,[100,200,101,35]),[100,200,3,35])
        self.assertEqual(native_anchor(49,50,50,[100,200,101,35]),[198,200,3,35])
        with self.assertRaises(ValueError): native_anchor(1,51,50,[100,200,101,35])

    def test_image_only_target_rejects_labels_and_leakage(self):
        from franko_tei.ctc_experiment import validate_target
        t={'schema':'franko-ctc-image-only-target-v1','source':'II/191',
           'asset_commit':'a'*40,'image_path':'vol2/page-00191.jpg',
           'image_sha256':'b'*64,'width':1190,'height':1828,
           'lines':[{'id':'body-line-02','bbox_xywh':[72,502,968,36]}]}
        validate_target(t)
        for bad in (dict(t,reference='а'),dict(t,source='III/195'),
                    dict(t,image_path='../test.jpg'),dict(t,width=100),
                    dict(t,lines=t['lines']*2),
                    dict(t,lines=[dict(t['lines'][0],text='а')])):
            with self.assertRaises(ValueError): validate_target(bad)

    def test_image_only_prediction(self):
        from franko_tei.ctc_experiment import image_only_prediction
        model=Model(2,2).eval()
        x=torch.zeros(1,1,48,100)
        row=image_only_prediction(model,x,'аб','аб',{'id':'body-line-02',
                                  'bbox_xywh':[72,502,100,36]})
        self.assertEqual(row['id'],'body-line-02')
        self.assertNotIn('reference',row)
        self.assertNotIn('oov',row)
        self.assertEqual(row['status'],'ocr_unchecked')
        self.assertTrue(row['full_candidates'])
        for c in row['full_candidates']:
            self.assertTrue(math.isfinite(c['log_score']))

    def test_metrics(self):
        d=metrics(['ѡ҆.','аа'],['о.','а'])
        self.assertEqual((d['full']['errors'],d['full']['chars']),(3,5))
        self.assertEqual((d['base']['errors'],d['base']['chars']),(2,4))
        self.assertEqual(d['letters']['chars'],3)


if __name__ == '__main__': unittest.main()
