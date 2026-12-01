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
