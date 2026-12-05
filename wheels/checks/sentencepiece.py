import io

import sentencepiece as spm

assert spm.__version__ == "0.2.3", spm.__version__
words = [f"{stem}{suffix}" for stem in ("token", "piece", "model", "trainer", "corpus") for suffix in ("", "s", "ed", "ing")]
sentences = [" ".join(words[i:] + words[:i]) for i in range(len(words))] * 20
model = io.BytesIO()
spm.SentencePieceTrainer.train(
    sentence_iterator=iter(sentences), model_writer=model, vocab_size=32, model_type="unigram", num_threads=2
)
processor = spm.SentencePieceProcessor(model_proto=model.getvalue())
assert processor.get_piece_size() == 32, processor.get_piece_size()
text = "tokens pieced modeling trainers"
ids = processor.encode(text)
assert ids and processor.decode(ids) == text, (ids, processor.decode(ids))
assert processor.encode(text, out_type=str)[0].startswith("▁"), processor.encode(text, out_type=str)
print("sentencepiece", spm.__version__, "ok")
