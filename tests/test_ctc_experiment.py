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

    def test_metrics(self):
        d=metrics(['ѡ҆.','аа'],['о.','а'])
        self.assertEqual((d['full']['errors'],d['full']['chars']),(3,5))
        self.assertEqual((d['base']['errors'],d['base']['chars']),(2,4))
        self.assertEqual(d['letters']['chars'],3)


if __name__ == '__main__': unittest.main()
