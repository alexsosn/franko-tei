# Franko-specific CNN–CTC pilot (#486)

## Research, scope and split

Adapted architecture from [Serto hybrid at af85f84](https://github.com/alexsosn/syriac-htr-icl-experiments/blob/af85f84b09ff20d2e4d43ed21f08b510d47f9a80/chatgpt-serto/hybrid/ctc.py). No upstream weights or normalization rules. The source code and held-out reports show hybrid LLM+CTC outperformed CTC alone, but no controlled estimate of its gain over atlas-only LLM.

The initial main snapshot adcb995c0278fcd8f4c525bb4ab192760e93228c already contains **five HITL rounds and 93 full-line human-submitted references**, distinct from the 27 accepted editorial ledger events. Use the existing merge_extensions validation, including frozen pre-update records and exact candidate blob binding. User submissions from #449, #453, #455, #457, #459 are reference inputs to the research experiment, not final corpus adjudications. No pending arbitrary issue content is fetched; only the committed validated HITL chain is consumed. The original 89 atlas items are not treated as full-line labels. R01–R06 and the incomplete II/134 and III/134 evaluation are reserved, not used.

Fixed retrospective volume/page split before training:
- III/195, III/196, III/197: 15+24+19 = 58 train lines, same work.
- IV/149: 17 development lines, epoch selection by full CER then WER.
- V/150: 18 test lines, scored only after model selection. First four title lines have display spacing; not all review references encode typography in exactly the same way.

All five pinned native JPEGs inspected at page level; bounding rectangles are plausible physical-line bands but estimated, not independently verified glyph geometry, and may clip diacritics on skewed lines. Use the exact stored rectangles, no automatic enlargement into adjacent lines. Source SHA256 and dimensions checked. No claim of independent layout evaluation or fresh blind LLM test: these pages were previously exposed in HITL, and V/150 is in the active atlas, so it must **not** be used as a blind atlas-assisted LLM target. Only CNN training is page-disjoint here. No corpus text modified or promoted.

## Reproduction (CPU, full trusted checkout)

    python -m pip install -e '.[page-assets]' numpy
    python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
    python -m unittest discover -s tests -p test_ctc_experiment.py -v
    python -m franko_tei.ctc_experiment --assets /path/to/images --output local/ctc-first --epochs 20

The image directory contains the five original files relative to images/ at e871f32537e81f81896f6ce9a6658aba667db9c5. The experimental PR workflow downloads only those pinned JPEGs. No third-party model or external language model. Two threads, seed 47, AdamW .001, full CTC plus .35 auxiliary CTC, target-length-normalized losses; single-line batches avoid width padding artefacts; height 48, native aspect ratio, LTR, grayscale contrast scaling with no binary threshold. The vocabulary is derived exclusively from train. Unseen reference symbols are retained and explicitly reported as OOV. Greedy is the primary head output. Top-five prefix beams (approximate search scores, not calibrated confidence) on the test split support later visual review; no automatic corrections. Report exact full NFC CER/WER with whitespace collapse and code-point counts; base diagnostic removes combining marks (including supralinear combining letters, preserving punctuation and spaces); letters diagnostic keeps Unicode L across scripts. No equivalence folding historical letters. Checkpoint remains local; CI publishes only text report, no scans, crops or weights.

## Local engineering evidence

Red: test module import fails before implementation (ModuleNotFoundError for franko_tei.ctc_experiment).
Green: seven targeted unittest tests passed with Python 3.13 + torch, Pillow, numpy. Local Git blob IDs verified against pushed bytes: c91b1554f2edc33deac43a9454b1318fa3815402 implementation and 4c37135ecd6af9fa9a5ba5c6962a4f7c93f630ed tests. Synthetic smoke: 3 train, 1 dev, 1 test sample with deliberately repeated tiny alphabet, 15 epochs, finite loss, epoch 9 selected, 159702 parameters for two-symbol vocab, dev zero errors and synthetic test 2/3 character errors. This is a pipeline sanity check, not historical recognition or independent accuracy (same font and repeated strings). Do not use that metric as Franko evidence.

Next gate: inspect real workflow report and source errors; only then compare independent image-only/approved-atlas/atlas+CNN recognition on a genuinely unseen page, with user reference revealed after freezing predictions. A poor initial CTC result is plausible with 58 lines and single-work training. The spatial mark classifier stays advisory; no marks automatically changed.


## Second experiment: 80 epochs, train-only augmentation and alignment (2026-12-02)

Freeze the previous 58/17/18 split. Compare plain vs augmented training at 80 epochs, seed 47, with identical architecture/optimizer. Select epoch by IV/149 dev CER and WER only. V/150's earlier score is already known, so repeated results are retrospective diagnostics, not a new held-out confirmatory experiment. No new sample or labels introduced. Mild augmentation: horizontal resampling to 94–100% width, zero padding with seeded left/right allocation, ink gain .85–1.15 and background offset 0–.06. No vertical cropping, wrapping, geometric flipping, or augmentation of dev/test. Resampling can still attenuate thin strokes; not a guarantee of preserved ink.

New candidate-only CTC Viterbi alignment reports exclusive frame spans and exact log likelihood for the normalized candidate string (not necessarily identical to the approximate beam prefix score). Native x intervals are proportional estimates within the stored line rectangle, full line height; they are not tight glyph or combining-mark boxes and must not enter the approved atlas without image review. Inference does not force-align held-out ground truth.

Test-first commit 601cb7705d9f39d41e4addd92acaf3d20c4de9ab adds tests for augmentation, alignment and bounds. Implementation f7c2070f862ebfd6f7cc81a60e127df097a52ae7; two-mode CI config 4d65ab5c830a381daa8894037401ed12ae4dcec6. Independent local algorithm check with copied functions (2621 characters, FNV-1a 335448427 matching repository snippet) enumerated all paths for 1–6 frames and two labels incl. combining titlo: 98 distinct feasible target/time pairs, exact summed likelihood and Viterbi maximum both agree with exhaustive enumeration to 1e-8. 100 seeded augmentation cases verified reproducibility, shape, no wrap of left-edge ink to right and retained visible left-edge ink; two native boundary checks passed. This is a focused synthetic test, not the integrated repository suite. Direct network access from local test environment to raw GitHub unavailable (DNS failure); no local original-image training. GitHub API listed only prior completed runs, no run for the new head or test-first commit at time of inspection. Consequently integrated red/green and both 80-epoch results are **not yet observed**. Do not mark the gate passed or merge.

Prior repeat 46741415805 and normal CI 46741416107 both completed successfully at dbd765f53bb7a6608886445aacf87fb14eb49c17; they cover only the earlier 20-epoch version. Next action: run the existing PR workflow matrix (or manually select branch in Actions > Franko-specific CNN CTC experiment > Run workflow), inspect the two text reports, choose by dev, and freeze a genuinely new evaluation page for the hybrid comparison. No source pixels, checkpoints or corpus changes in this patch.
